"""Reproduce each macro PEX comparison from its submitted fixtures and worker samples."""

from pathlib import Path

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


def source_samples(report, kind, *, load_waveforms):
    """Keep the loaded vectors with their raw samples even after the tool scratch directory goes away."""
    by_id = {}
    for corner in report["corners"]:
        cid = corner["corner_id"]
        if cid in by_id:
            raise ValueError(f"duplicate batch corner {cid}")
        row = {k: corner.get(k) for k in ("status", "measurements", "supply_v", "engine_exit_code",
                                           "engine_killed_by_signal", "diagnostics")}
        wave = (corner.get("artifacts") or {}).get("waveform")
        if load_waveforms and kind in ("read", "hold"):
            if wave and Path(wave).is_file():
                row["vectors"] = word.ap.post_common.columns(wave)
            else:
                row["waveform_error"] = "no butterfly waveform returned"
        by_id[cid] = row
    return by_id


def reduce_bench(req, kind, samples, verified):
    supplies = word.requested_supplies(req["corners"])
    if samples.keys() - supplies.keys():
        raise ValueError("unexpected corner in batch report")
    rows = {}
    for cid, vdd in sorted(supplies.items()):
        c = samples.get(cid) or {}
        detail = {}
        if (verified and c.get("status") in ("pass", "fail", "error") and c.get("engine_exit_code") == 0
                and not c.get("engine_killed_by_signal") and (c.get("supply_v") or {}).get("vdd") == vdd):
            if kind == "access":
                measured = [access.timing(c, name, vdd) for name in BENCHES[kind]]
            else:
                measured, detail = margins.reduce(kind, c, vdd)
        else:
            reason = c.get("status") or "no batch result for corner"
            if c and not verified:
                reason = "unverified worker model inputs"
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


def worker_models_verified(provenance, models):
    # The client and every worker must agree on the pinned source libraries,
    # their staged bytes (after include rewriting), and the actual OSDI binaries.
    staged = word.ws._file_digests(provenance["staged_model_files"], "sha256")
    osdi = word.ws._file_digests(provenance["osdi_preload_runner_resolved"], "sha256")
    return (provenance["model_sources_match_pin"]
            and provenance["all_shards_staged_models_match"]
            and provenance["all_shards_osdi_preload_match"]
            and staged == models.get("staged_model_sha256") and osdi == models["submitter_osdi_sha256"])


def verify_worker(directory, kind, receipt, samples, models, units_per_job):
    report_path = directory / "batch.json.gz"
    if receipt["exit_code"] not in (0, 3, 4) or not report_path.exists():
        if (directory / "provenance.json").exists():
            raise ValueError(f"{directory}: no completed batch report for archived provenance")
        return False
    report = word.load_report(str(report_path))
    env = report["environment"]
    hashes = [entry["sha256"] for entry in env["netlist_closure"]]
    if (env["backend"]["resolved"] != "batch" or not hashes or hashes[0] != receipt["bench_sha256"]
            or sorted(hashes[1:]) != sorted(receipt["includes"].values())):
        raise ValueError(f"{directory}: batch circuit differs from the submitted circuit")
    provenance = word.ws.extract_provenance(report, lvs.load(PDK_PIN))
    if provenance != lvs.load(directory / "provenance.json"):
        raise ValueError(f"{directory}: archived model provenance differs from the batch report")

    # Butterfly vectors are archived while the worker artifact is accessible.
    # Every scalar and execution status is also present in the original report.
    scalars = {cid: {k: v for k, v in row.items() if k not in ("vectors", "waveform_error")}
               for cid, row in samples.items()}
    if scalars != source_samples(report, kind, load_waveforms=False):
        raise ValueError(f"{directory}: source samples differ from the batch report")
    # A truncated fleet list cannot vouch for more executed corners than
    # its distinct jobs could have run under the submitted unit cap.
    jobs = {job for job in provenance["job_ids"] if job}
    executed = sum(row["engine_exit_code"] == 0 for row in scalars.values())
    return len(jobs) * units_per_job >= executed and worker_models_verified(provenance, models)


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
        verified = verify_worker(bench, kind, receipt, samples, models, req["batch"]["max_units_per_job"])
        checks[f"{directory.name}/{kind}"] = verified
        for cid, row in reduce_bench(req, kind, samples, verified).items():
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
