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
        errors = [d for d in c.get("diagnostics") or [] if d.get("severity") == "error"]
        if (cid in verified and c.get("status") in ("pass", "fail") and not errors
                and c.get("engine_exit_code") == 0 and not c.get("engine_killed_by_signal")
                and (c.get("supply_v") or {}).get("vdd") == vdd):
            if kind == "access":
                measured = [access.timing(c, name, vdd) for name in BENCHES[kind]]
            else:
                vectors = load_vectors(directory, cid, c) if kind in ("read", "hold") else None
                measured, detail = margins.reduce(kind, {**c, "vectors": vectors}, vdd)
        else:
            reason = c.get("status") or "no batch result for corner"
            if c and cid not in verified:
                reason = "unverified worker evidence"
            elif errors:
                reason = ", ".join(d.get("code") or "engine error" for d in errors)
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
    # The current output directory retains KLT's original receipt filenames
    # and shard subdirectories. Earlier archives copied receipts to NNN.json.
    folder = directory / "receipts"
    paths = [*folder.rglob("batch-receipt*.json"), *folder.glob("[0-9][0-9][0-9].json")]
    for path in sorted(paths):
        receipt = lvs.load(path)
        first = receipts.setdefault(receipt.get("job_id"), receipt)
        if any(first.get(k) != receipt.get(k) for k in (
                "request_sha256", "unit_count", "units_sha256", "netlist_sha256", "netlist_closure")):
            raise ValueError(f"{directory}: launch receipts disagree for job {receipt.get('job_id')}")
    return receipts


def launch_matches(launch, receipt, request_digest, ids):
    # KLT 0.10.14 hashes the ordered list of corner IDs as default JSON.
    if (not launch or launch.get("request_sha256") != request_digest or launch.get("unit_count") != len(ids)
            or launch.get("units_sha256") != hashlib.sha256(json.dumps(ids).encode()).hexdigest()):
        return False
    # Single-job receipts also carry the source circuit. Grid receipts
    # identify their units, with the circuit verified by the two reports.
    if "netlist_sha256" in launch and launch["netlist_sha256"] != receipt["bench_sha256"]:
        return False
    if "netlist_closure" in launch:
        hashes = [entry.get("sha256") or "" for entry in launch["netlist_closure"] or []]
        return sorted(hashes) == sorted(receipt["includes"].values())
    return True


def worker_matches(block, shard, receipt, library_digest, osdi):
    closure = [entry.get("sha256") for entry in block.get("runner_netlist_closure") or []]
    return (bool(receipt.get("staged_bench_sha256")) and closure[:1] == [receipt["staged_bench_sha256"]]
            and sorted(d or "" for d in closure[1:]) == sorted(receipt["includes"].values())
            and block.get("runner_models_lib_sha256") == library_digest and shard["staged_models_match"]
            and word.ws._file_digests(shard["worker_osdi_preload"], "sha256") == osdi)


def report_jobs(directory, report, receipt, models, request, launches, provenance):
    """Return verified corners and requested corners absent from this collection of jobs."""
    env = report["environment"]
    hashes = [entry["sha256"] for entry in env["netlist_closure"]]
    if (env["backend"]["resolved"] != "batch" or not hashes or hashes[0] != receipt["bench_sha256"]
            or sorted(hashes[1:]) != sorted(receipt["includes"].values())):
        raise ValueError(f"{directory}: batch circuit differs from the submitted circuit")
    files = provenance["staged_model_files"]
    libraries = [f["sha256"] for f in files if f.get("kind") == "library" and f.get("field") == "models.lib"]
    osdi = models["submitter_osdi_sha256"]
    if (not provenance["model_sources_match_pin"] or len(libraries) != 1
            or word.ws._file_digests(files, "sha256") != models.get("staged_model_sha256")
            or set(osdi) != {f"{name}.osdi" for name in word.ws.OSDI}):
        return set(), set()

    remote = env.get("remote") or {}
    blocks = remote.get("fleet", [remote])
    request_digest = word.receipt_request_sha256(request)
    requested = word.requested_supplies(request["corners"])
    claims, verified = {}, set()
    jobs = [block.get("job_id") for block in blocks if block]
    for block, shard in zip(blocks, provenance["shards"]):
        if not block:
            continue
        job, ids = block.get("job_id"), block.get("corner_ids") or []
        for cid in ids:
            claims[cid] = claims.get(cid, 0) + 1
        if (job and jobs.count(job) == 1 and 0 < len(ids) <= request["batch"]["max_units_per_job"]
                and set(ids) <= requested.keys()
                and launch_matches(launches.get(job), receipt, request_digest, ids)
                and worker_matches(block, shard, receipt, libraries[0], osdi)):
            verified.update(ids)
    return {cid for cid in verified if claims[cid] == 1}, requested.keys() - claims.keys()


def verify_worker(directory, kind, receipt, samples, models, request):
    """Return the corner IDs whose own job matches everything that was submitted."""
    report_path = directory / "batch.json.gz"
    if receipt["exit_code"] not in (0, 3, 4) or not report_path.exists():
        if (directory / "provenance.json").exists():
            raise ValueError(f"{directory}: no completed batch report for archived provenance")
        return set()
    report = word.load_report(str(report_path))
    provenance = word.ws.extract_provenance(report, lvs.load(PDK_PIN))
    if provenance != lvs.load(directory / "provenance.json"):
        raise ValueError(f"{directory}: archived model provenance differs from the batch report")

    # Scalars, execution status and waveform references all come from the original report.
    scalars = {cid: {k: v for k, v in row.items() if k != "waveform_sha256"} for cid, row in samples.items()}
    if scalars != source_samples(report, kind):
        raise ValueError(f"{directory}: source samples differ from the batch report")
    launches = launch_receipts(directory)
    verified, absent = report_jobs(directory, report, receipt, models, request, launches, provenance)
    # KLT can return checkpointed samples without their job blocks after a
    # second resume. Require the identical corner in a directly verified
    # earlier report. A current job's claim always takes precedence.
    reused = (report["environment"].get("resume") or {}).get("resumed_corners", 0)
    if reused > 0 and absent:
        unclaimed = {row["corner_id"]: row for row in report["corners"] if row["corner_id"] in absent}
        recovered = set()
        for digest in receipt.get("prior_report_sha256", []):
            if not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError(f"{directory}: invalid prior report digest")
            path = directory / "prior" / (digest + ".json.gz")
            if lvs.sha(path) != digest:
                raise ValueError(f"{path}: prior batch report digest mismatch")
            earlier = word.load_report(str(path))
            prov = word.ws.extract_provenance(earlier, lvs.load(PDK_PIN))
            proven, _ = report_jobs(directory, earlier, receipt, models, request, launches, prov)
            recovered.update(row["corner_id"] for row in earlier["corners"]
                             if row["corner_id"] in proven and row == unclaimed.get(row["corner_id"]))
        if len(recovered) > reused:
            raise ValueError(f"{directory}: prior reports exceed KLT's count of reused corners")
        verified.update(recovered)
    return verified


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
