"""Reproduce each macro PEX comparison from its submitted fixtures and worker samples."""

import gzip
import hashlib
import json
from pathlib import Path
import re

import access
import margins
import probes

word = access.word
lvs = probes.lvs
PDK_PIN = lvs.ROOT / "sim/pdk.json"
BENCHES = {
    "access": list(access.ROWS),
    "read": ["read_snm_v"],
    "hold": ["hold_snm_v"],
    "write": ["write0_margin_v", "write1_margin_v", "write_margin_v"],
}


def staged_bench_sha256(bench):
    """Digest of the deck a worker runs: KLT staging quotes each flat include name."""
    text = re.sub(r"(?m)^\.include (\S+)$", r'.include "\1"', bench.read_text())
    return hashlib.sha256(text.encode()).hexdigest()


def waveform_name(cid):
    return "waveforms/" + re.sub(r"[^A-Za-z0-9.-]", "_", cid) + ".json.gz"


def source_samples(report, kind, *, archive=None):
    """Raw samples by corner. With an archive directory, preserve each returned butterfly waveform."""
    by_id = {}
    for corner in report["corners"]:
        cid = corner["corner_id"]
        if cid in by_id:
            raise ValueError(f"duplicate batch corner {cid}")
        row = {k: corner.get(k) for k in ("status", "measurements", "supply_v", "engine_exit_code",
                                           "engine_killed_by_signal", "diagnostics")}
        wave = (corner.get("artifacts") or {}).get("waveform")
        if kind in ("read", "hold"):
            # The report's own reference ties the archived bytes to this corner.
            row["waveform_source"] = wave
        if archive and kind in ("read", "hold") and wave and Path(wave).is_file():
            path = archive / waveform_name(cid)
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(gzip.compress(Path(wave).read_bytes(), mtime=0))
            row["waveform_sha256"] = lvs.sha(path)
        by_id[cid] = row
    return by_id


def load_vectors(directory, cid, row):
    """Rederive one corner's vectors from its archived waveform, or None when it has no source."""
    digest = row.get("waveform_sha256")
    if not digest:
        return None
    path = directory / waveform_name(cid)
    if not row.get("waveform_source") or not path.is_file() or lvs.sha(path) != digest:
        raise ValueError(f"{directory}: waveform for {cid} is missing or differs from its digest")
    wave = json.loads(gzip.decompress(path.read_bytes()))
    names = [v["name"] for v in wave["variables"]]
    return {name: [point[i] for point in wave["points"]] for i, name in enumerate(names)}


def reduce_bench(req, kind, samples, verified, directory=None):
    """Grade the corners named in verified; vectors come only from archived waveforms."""
    supplies = word.requested_supplies(req["corners"])
    if samples.keys() - supplies.keys():
        raise ValueError("unexpected corner in batch report")
    rows = {}
    for cid, vdd in sorted(supplies.items()):
        c = samples.get(cid) or {}
        detail = {}
        if (cid in verified and c.get("status") in ("pass", "fail", "error") and c.get("engine_exit_code") == 0
                and not c.get("engine_killed_by_signal") and (c.get("supply_v") or {}).get("vdd") == vdd):
            if kind == "access":
                measured = [access.timing(c, name, vdd) for name in BENCHES[kind]]
            else:
                vectors = load_vectors(directory, cid, c) if kind in ("read", "hold") else None
                measured, detail = margins.reduce(kind, {**c, "vectors": vectors}, vdd)
        else:
            reason = c.get("status") or "no batch result for corner"
            if c and cid not in verified:
                reason = "unverified worker evidence"
            measured = [{"name": n, "value": None, "unit": "ns" if kind == "access" else "V",
                         "status": "error", "message": reason}
                        for n in BENCHES[kind]]
        rows[cid] = {"measurements": measured, "detail": detail}
    return rows


def checked_submission(directory):
    receipt = lvs.load(directory / "submission.json")
    if lvs.sha(directory / "request.json") != receipt["request_sha256"]:
        raise ValueError(f"{directory}: request digest mismatch")
    return receipt


def staged_model_hashes(files):
    sources = lvs.load(PDK_PIN)["ngspice_model_sources"]["sha256"]
    if word.ws._file_digests(files, "source_sha256") != sources:
        raise ValueError("staged model sources differ from the PDK pin")
    hashes = word.ws._file_digests(files, "sha256")
    if hashes.keys() != sources.keys():
        raise ValueError("missing staged model digests")
    return hashes


def launch_receipts(directory):
    """KLT's own record of what each job was launched with."""
    receipts = {}
    for path in sorted((directory / "receipts").glob("*.json")):
        receipt = lvs.load(path)
        first = receipts.setdefault(receipt.get("job_id"), receipt)
        if any(first.get(k) != receipt.get(k) for k in ("request_sha256", "netlist_sha256", "netlist_closure")):
            raise ValueError(f"{directory}: launch receipts disagree for job {receipt.get('job_id')}")
    return receipts


def client_models_verified(provenance, models):
    staged = word.ws._file_digests(provenance["staged_model_files"], "sha256")
    osdi = word.ws._file_digests(provenance["osdi_preload_runner_resolved"], "sha256")
    return (provenance["model_sources_match_pin"]
            and staged == models.get("staged_model_sha256") and osdi == models["submitter_osdi_sha256"])


def job_verified(block, shard, launch, receipt, request, provenance):
    """One worker job ran this request, this circuit and these models."""
    includes = sorted(receipt["includes"].values())
    closure = [entry.get("sha256") for entry in block.get("runner_netlist_closure") or []]
    libraries = [f["sha256"] for f in provenance["staged_model_files"]
                 if f.get("kind") == "library" and f.get("field") == "models.lib"]
    return bool(
        launch
        and launch.get("request_sha256") == word.receipt_request_sha256(request)
        and launch.get("netlist_sha256") == receipt["bench_sha256"]
        and sorted(e.get("sha256") or "" for e in launch.get("netlist_closure") or []) == includes
        and closure[:1] == [receipt.get("staged_bench_sha256")]
        and sorted(d or "" for d in closure[1:]) == includes
        and libraries == [block.get("runner_models_lib_sha256")]
        and shard["staged_models_match"] and shard["osdi_preload_matches"])


def verify_worker(directory, kind, receipt, samples, models, request):
    """Return the corner IDs whose own job matches everything that was submitted."""
    report_path = directory / "batch.json.gz"
    if receipt["exit_code"] not in (0, 3, 4) or not report_path.exists():
        if (directory / "provenance.json").exists():
            raise ValueError(f"{directory}: no completed batch report for archived provenance")
        return set()
    report = word.load_report(str(report_path))
    env = report["environment"]
    hashes = [entry["sha256"] for entry in env["netlist_closure"]]
    if (env["backend"]["resolved"] != "batch" or not hashes or hashes[0] != receipt["bench_sha256"]
            or sorted(hashes[1:]) != sorted(receipt["includes"].values())):
        raise ValueError(f"{directory}: batch circuit differs from the submitted circuit")
    provenance = word.ws.extract_provenance(report, lvs.load(PDK_PIN))
    if provenance != lvs.load(directory / "provenance.json"):
        raise ValueError(f"{directory}: archived model provenance differs from the batch report")

    # Scalars, execution status and waveform references all come from the original report.
    scalars = {cid: {k: v for k, v in row.items() if k != "waveform_sha256"} for cid, row in samples.items()}
    if scalars != source_samples(report, kind):
        raise ValueError(f"{directory}: source samples differ from the batch report")
    if not client_models_verified(provenance, models):
        return set()

    remote = env.get("remote") or {}
    blocks = remote.get("fleet", [remote])
    launches = launch_receipts(directory)
    claims, verified = {}, set()
    jobs = [block.get("job_id") for block in blocks if block]
    for block, shard in zip(blocks, provenance["shards"]):
        if not block:
            continue
        job, ids = block.get("job_id"), block.get("corner_ids") or []
        for cid in ids:
            claims[cid] = claims.get(cid, 0) + 1
        if (job and jobs.count(job) == 1 and len(ids) <= request["batch"]["max_units_per_job"]
                and job_verified(block, shard, launches.get(job), receipt, request, provenance)):
            verified.update(ids)
    return {cid for cid in verified if claims[cid] == 1}


def read_leg(directory, dut_sha, typical, dry, models):
    """Grade the input to KLT and its archived copy through the same reducer."""
    results, checks = {}, {}
    for kind in BENCHES:
        bench = directory / kind
        receipt = checked_submission(bench)
        req = lvs.load(bench / "request.json")
        if req["corners"] != word.ap._corners(typical) or receipt["dry_run"] != dry:
            raise ValueError(f"{bench}: unexpected request grid or submission mode")
        if kind == "access" and receipt["includes"] != {"dut.spice": dut_sha}:
            raise ValueError(f"{bench}: submitted port bench DUT differs from the PEX input")
        if dry:
            staged = staged_model_hashes(receipt["staged_model_inputs"])
            if (receipt["exit_code"] != 0 or receipt["unit_count"] != len(word.requested_supplies(req["corners"]))
                    or staged != models.get("staged_model_sha256", staged)):
                raise ValueError(f"{bench}: dry-run receipt differs from the campaign inputs")
            continue
        samples = word.load_report(str(bench / "samples.json.gz"))
        verified = verify_worker(bench, kind, receipt, samples, models, req)
        executed = {cid for cid, row in samples.items() if row["engine_exit_code"] == 0}
        checks[f"{directory.name}/{kind}"] = bool(executed) and executed <= verified
        for cid, row in reduce_bench(req, kind, samples, verified, bench).items():
            corner = results.setdefault(cid, {"corner_id": cid, "measurements": [], "details": {}})
            corner["measurements"].extend(row["measurements"])
            if row["detail"]:
                corner["details"][kind] = row["detail"]
    return {"corners": list(results.values()), "source_dut_sha256": dut_sha}, checks


def paired_rows(reported, sides):
    deltas = []
    for d in reported:
        key = d["corner_id"], d["spec_row"]
        if any(key not in entries for entries in sides.values()):
            raise ValueError(f"unexpected or duplicate PEX delta: {key}")
        s, e = [sides[side].pop(key) for side in ("schematic", "extracted")]
        if (s["value"], e["value"], s["status"], e["status"]) != (
                d["schematic_value"], d["extracted_value"], d["schematic_status"], d["extracted_status"]):
            raise ValueError(f"PEX delta disagrees with source measurements: {key}")
        delta = None if s["value"] is None or e["value"] is None else e["value"] - s["value"]
        percent = None if delta is None or s["value"] == 0 else round(100 * delta / abs(s["value"]), 3)
        if d["delta_pct"] != percent:
            raise ValueError(f"PEX delta percentage disagrees with the source measurements: {key}")
        deltas.append({"corner_id": key[0], "name": key[1], "unit": s["unit"], "schematic": s["value"],
                       "extracted": e["value"], "delta": delta, "schematic_status": s["status"],
                       "extracted_status": e["status"]})
    if any(sides.values()):
        raise ValueError("PEX omitted measurements from a source document")
    return deltas


def comparison(envelope, rec, mode, grid, models):
    dry = mode == "prepare"
    if mode not in ("pilot", "grid", "prepare") or grid not in ("pilot", "grid") or (not dry and mode != grid):
        raise ValueError("unexpected campaign mode or grid")
    if envelope["measurement"]["mode"] != ("extract-only" if dry else "command"):
        raise ValueError("record mode differs from the PEX envelope")
    duts = {"schematic": envelope["reference_netlist_sha256"].removeprefix("sha256:"),
            "extracted": envelope["extraction"]["netlist_sha256"]}
    sides, checks = {}, {}
    for side, digest in duts.items():
        directory = rec / side
        doc, worker = read_leg(directory, digest, grid == "pilot", dry, models)
        if not dry and doc != lvs.load(directory / "measurements.json"):
            raise ValueError(f"{side}: archived measurements or DUT identity disagree with their sources")
        checks.update(worker)
        sides[side] = {(corner["corner_id"], m["name"]): m
                       for corner in doc["corners"] for m in corner["measurements"]}

    deltas = paired_rows(envelope["delta"], sides)
    grid_ids = word.ws.requested_corner_ids(word.ap._corners(False))
    paired = {name: set() for names in BENCHES.values() for name in names}
    worst = {}
    for row in deltas:
        if row["delta"] is None:
            continue
        name = row["name"]
        paired[name].add(row["corner_id"])
        if name not in worst or abs(row["delta"]) > abs(worst[name]["delta"]):
            group = name.split("_")[0] if name.startswith(("read0_", "read1_")) else "margin_and_write_completion"
            worst[name] = {**row, "probe_group": group}
    observed = set().union(*paired.values())
    return {
        "measurements_by_bench": BENCHES, "delta_rows": deltas, "largest_absolute_delta_by_row": worst,
        "spec_corners": len(grid_ids), "corners_with_a_paired_value": len(observed),
        "missing_corners": sorted(grid_ids - observed),
        "coverage_by_row": {name: {"paired": len(ids), "missing": sorted(grid_ids - ids)}
                            for name, ids in paired.items()},
        "worker_model_hashes_verified": checks,
    }
