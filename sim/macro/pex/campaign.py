"""Record the full-macro extraction, stage its paired fixtures and replay the deltas."""

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import access
import margins
import probes

word = access.word
lvs = probes.lvs
ROOT = lvs.ROOT
PDK_PIN = ROOT / "sim/pdk.json"
CLIENT_VERSION = "0.10.14"
BENCHES = {
    "access": list(access.ROWS),
    "read": ["read_snm_v"],
    "hold": ["hold_snm_v"],
    "write": ["write0_margin_v", "write1_margin_v", "write_margin_v"],
}
REFERENCES = {
    "standalone_read_hold_snm": "sim/bitcell/records/20261028T143337Z/grid_snm.json",
    "standalone_write_trip": "sim/bitcell/records/20261028T143337Z/grid_write.json",
    "column_driver_inclusive_write": "sim/array/records/20261213T040704Z/write_grid.json",
}
FIXTURE_SOURCES = (
    "sim/macro/run_pex.sh", "sim/macro/pex/campaign.py", "sim/macro/pex/probes.py",
    "sim/macro/pex/access.py", "sim/macro/pex/margins.py", "sim/array/word_readback.py",
    "sim/array/array_post.py", "sim/array/write_signoff.py", "sim/lib/common/post_common.py",
    "sim/lib/common/snm_extract.py",
    "sim/array/bench_write.cir", "design/bitcell/bitcell.spice", "layout/reports/lvs_macro.py",
)


def save(path, document):
    data = (json.dumps(document, indent=2, allow_nan=False) + "\n").encode()
    path.write_bytes(gzip.compress(data, mtime=0) if path.suffix == ".gz" else data)


def check_inputs():
    lvs.check()
    pin = lvs.load(PDK_PIN)
    models = Path(os.environ["PDK_ROOT"]) / pin["variant"] / "libs.tech/ngspice/models"
    for name, digest in pin["ngspice_model_sources"]["sha256"].items():
        if lvs.sha(models / name) != digest:
            sys.exit(f"PDK source differs from {pin['release_tag']}: {name}")


def pins(dut):
    return next(l.split()[2:] for l in word.ap._join_continuations(dut.read_text())
                if l.lower().startswith(".subckt macro "))


def source_samples(report, kind):
    """Keep the loaded vectors with their raw samples even after the tool scratch directory goes away."""
    by_id = {}
    for corner in report["corners"]:
        cid = corner["corner_id"]
        if cid in by_id:
            raise ValueError(f"duplicate batch corner {cid}")
        row = {k: corner.get(k) for k in ("status", "measurements", "supply_v", "engine_exit_code",
                                           "engine_killed_by_signal", "diagnostics")}
        wave = (corner.get("artifacts") or {}).get("waveform")
        if kind in ("read", "hold"):
            if wave and Path(wave).is_file():
                row["vectors"] = word.ap.post_common.columns(wave)
            else:
                row["waveform_error"] = "no butterfly waveform returned"
        by_id[cid] = row
    return by_id


def reduce_bench(req, kind, samples):
    supplies = word.requested_supplies(req["corners"])
    if samples.keys() - supplies.keys():
        raise ValueError("unexpected corner in batch report")
    rows = {}
    for cid, vdd in sorted(supplies.items()):
        c = samples.get(cid) or {}
        detail = {}
        if (c.get("status") in ("pass", "fail", "error") and c.get("engine_exit_code") == 0
                and not c.get("engine_killed_by_signal") and (c.get("supply_v") or {}).get("vdd") == vdd):
            if kind == "access":
                measured = [access.timing(c, name, vdd) for name in BENCHES[kind]]
            else:
                measured, detail = margins.reduce(kind, c, vdd)
        else:
            measured = [{"name": n, "value": None, "unit": "ns" if kind == "access" else "V",
                         "status": "error", "message": c.get("status") or "no batch result for corner"}
                        for n in BENCHES[kind]]
        rows[cid] = {"measurements": measured, "detail": detail}
    return rows


def batch(stage, dest, req, kind, dry):
    dest.mkdir(parents=True)
    save(stage / "request.json", req)
    save(dest / "request.json", req)
    bench = stage / req["netlist"]
    closure = {p.name: lvs.sha(p) for p in stage.glob("*.spice")}
    cmd = ["uvx", "--from", f"klayout-tools=={CLIENT_VERSION}", "klt", "sim", str(stage / "request.json"),
           "--backend", "batch", "--wait-for-capacity", "600", "-o", str(stage / "out"), "--format", "json"]
    report_path = dest / "batch.json.gz"
    cmd += ["--dry-run"] if dry else ["--report-out", str(report_path)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    receipt = {"client_version": CLIENT_VERSION, "request_sha256": lvs.sha(dest / "request.json"),
               "bench_sha256": lvs.sha(bench), "includes": closure,
               "dry_run": dry, "exit_code": result.returncode}
    if dry and result.returncode == 0:
        plan = json.loads(result.stdout)
        if (plan["status"] != "valid" or plan["backend"] != "batch"
                or plan["unit_count"] != len(word.requested_supplies(req["corners"]))
                or {f["name"]: f["sha256"] for f in plan["staged_includes"]} != closure):
            raise ValueError(f"{kind}: batch staging disagrees with requested circuit or corners")
        receipt.update(unit_count=plan["unit_count"], staged_model_inputs=plan["staged_files"])
        staged = {f["name"]: f.get("source_sha256", f["sha256"]) for f in plan["staged_files"]}
        if staged != lvs.load(PDK_PIN)["ngspice_model_sources"]["sha256"]:
            raise ValueError(f"{kind}: staged model sources differ from the PDK pin")
    save(dest / "submission.json", receipt)
    if result.returncode not in ((0,) if dry else (0, 3, 4)) or (not dry and not report_path.is_file()):
        log = re.sub(r"s3://[^/\s]+", "s3://<bucket>", result.stderr or result.stdout)
        (dest / "batch.stderr").write_text(log)
        if dry:
            sys.exit(f"{kind}: batch validation failed (exit {result.returncode}): {log[-1000:]}")
        # A submission failure has no source measurements. Keep the evidence
        # and let PEX emit its null/error rows, including the other leg.
        save(dest / "samples.json.gz", {})
        return reduce_bench(req, kind, {})
    if dry:
        return {}
    report = word.load_report(str(report_path))
    env = report["environment"]
    hashes = [entry["sha256"] for entry in env["netlist_closure"]]
    if (env["backend"]["resolved"] != "batch" or not hashes or hashes[0] != receipt["bench_sha256"]
            or sorted(hashes[1:]) != sorted(closure.values())):
        raise ValueError(f"{kind}: batch report circuit differs from the submitted one")
    provenance = word.ws.extract_provenance(report, lvs.load(PDK_PIN))
    save(dest / "provenance.json", provenance)
    samples = source_samples(report, kind)
    save(dest / "samples.json.gz", samples)
    return reduce_bench(req, kind, samples)


def leg(netlist, stage, rec, side, typical, dry):
    mapping, drivers = probes.probe_map(netlist) if side == "extracted" else ({}, {})
    if mapping:
        save(rec / "probes.json.gz", mapping)
        save(rec / "margin-drivers.json", drivers)
    results = {}
    for kind in BENCHES:
        directory = stage / kind
        if kind == "access":
            req = access.prepare(netlist, directory, side, mapping, typical)
        else:
            req = margins.prepare(kind, netlist, directory, side, pins(netlist), mapping, drivers, typical)
        dest = rec / side / kind
        for cid, result in batch(directory, dest, req, kind, dry).items():
            entry = results.setdefault(cid, {"corner_id": cid, "measurements": [], "details": {}})
            entry["measurements"].extend(result["measurements"])
            if result["detail"]:
                entry["details"][kind] = result["detail"]
    doc = {"corners": list(results.values()), "source_dut_sha256": lvs.sha(netlist)}
    if not dry:
        save(rec / side / "measurements.json", doc)
    return doc


def compare_sources(envelope, rec):
    sides = {}
    for side in ("schematic", "extracted"):
        entries = {}
        for kind in BENCHES:
            d = rec / side / kind
            if lvs.sha(d / "request.json") != lvs.load(d / "submission.json")["request_sha256"]:
                raise ValueError(f"{side} {kind}: request digest mismatch")
            rows = reduce_bench(lvs.load(d / "request.json"), kind, word.load_report(str(d / "samples.json.gz")))
            entries.update({(cid, r["name"]): r for cid, result in rows.items() for r in result["measurements"]})
        sides[side] = entries
    deltas, worst = [], {}
    for d in envelope["delta"]:
        key = d["corner_id"], d["spec_row"]
        s, e = [sides[side].pop(key) for side in ("schematic", "extracted")]
        if (s["value"], e["value"], s["status"], e["status"]) != (
                d["schematic_value"], d["extracted_value"], d["schematic_status"], d["extracted_status"]):
            raise ValueError(f"PEX delta disagrees with source measurements: {key}")
        delta = None if s["value"] is None or e["value"] is None else e["value"] - s["value"]
        percent = None if delta is None or s["value"] == 0 else round(100 * delta / abs(s["value"]), 3)
        if d["delta_pct"] != percent:
            raise ValueError(f"PEX delta percentage disagrees with the source measurements: {key}")
        row = {"corner_id": key[0], "name": key[1], "unit": s["unit"], "schematic": s["value"],
               "extracted": e["value"], "delta": delta, "schematic_status": s["status"], "extracted_status": e["status"]}
        deltas.append(row)
        if delta is not None and (key[1] not in worst or abs(delta) > abs(worst[key[1]]["delta"])):
            worst[key[1]] = row
    if any(sides.values()):
        raise ValueError("PEX omitted measurements from a source document")
    return deltas, worst


def record(mode, rec, work):
    env = lvs.load(work / "envelope.json")
    if env["provenance"]["input"]["content_hash"] != "sha256:" + lvs.sha(lvs.GDS):
        raise ValueError("PEX layout differs from the LVS input")
    if env["reference_netlist_sha256"] != "sha256:" + lvs.sha(lvs.SCHEMATIC):
        raise ValueError("PEX reference differs from the LVS schematic")
    netlist = work / "macro.spice"
    if env["extraction"]["netlist_sha256"] != lvs.sha(netlist):
        raise ValueError("PEX netlist digest mismatch")
    if mode == "prepare":
        if env["status"] != "not_checked" or env["measurement"]["mode"] != "extract-only":
            raise ValueError("expected an extract-only envelope")
        for side, dut in (("schematic", lvs.SCHEMATIC), ("extracted", netlist)):
            leg(dut, work / side, rec, side, typical=os.getenv("MACRO_PEX_GRID") == "pilot", dry=True)
        deltas, worst = [], {}
    else:
        deltas, worst = compare_sources(env, rec)
    mapping = word.load_report(str(rec / "probes.json.gz"))
    grid = word.ws.requested_corner_ids(word.ap._corners(False))
    observed = {d["corner_id"] for d in deltas if d["delta"] is not None}
    pairs = (("schematic", lvs.SCHEMATIC), ("extracted", netlist))
    for side, dut in pairs:
        if lvs.load(rec / side / "access/submission.json")["includes"] != {"dut.spice": lvs.sha(dut)}:
            raise ValueError("the port bench DUT differs from the PEX input")
    targets = probes.observed_nets(mapping)
    drivers = lvs.load(rec / "margin-drivers.json")
    hubs = {"CLK", "Q[0]", "VDD", "VSS", *(d["hub"] for d in drivers.values())}
    for target in targets.values():
        for cell in target["storage"].values():
            hubs.update(cell[key] for key in ("storage", "bitline", "wordline"))
    coverage = {}
    for names in BENCHES.values():
        for name in names:
            paired = {d["corner_id"] for d in deltas if d["name"] == name and d["delta"] is not None}
            coverage[name] = {"paired": len(paired), "missing": sorted(grid - paired)}
            if name in worst:
                key = name.split("_")[0] if name.startswith(("read0", "read1")) else "margin_and_write_completion"
                worst[name] = {**worst[name], "probe_group": key}
    worker_checks = {}
    if mode != "prepare":
        for side, _ in pairs:
            for kind in BENCHES:
                path = rec / side / kind / "provenance.json"
                evidence = lvs.load(path) if path.exists() else {}
                worker_checks[f"{side}/{kind}"] = all(evidence.get(field) for field in (
                    "model_sources_match_pin", "all_shards_staged_models_match", "all_shards_osdi_preload_match"))
    osdi = Path(os.environ["PDK_ROOT"]) / lvs.load(PDK_PIN)["variant"] / "libs.tech/ngspice/osdi"
    result = {
        "kind": "macro_pex", "mode": mode, "schematic_git_revision": subprocess.check_output(
            ["git", "log", "-1", "--format=%H", "--", str(lvs.SCHEMATIC)], cwd=ROOT, text=True).strip(),
        "grid": os.getenv("MACRO_PEX_GRID", "grid"),
        "inputs": {str(p.relative_to(ROOT)): lvs.sha(p) for p in (
            lvs.GDS, lvs.SCHEMATIC, lvs.SOCKET, lvs.RECORD, lvs.EXTRACTED, PDK_PIN,
            *(ROOT / name for name in FIXTURE_SOURCES))},
        "pex_envelope_sha256": lvs.sha(work / "envelope.json"), "extracted_sha256": lvs.sha(netlist),
        "pins": {side: pins(dut) for side, dut in pairs},
        "submitter_osdi_sha256": {name: lvs.sha(osdi / name) for name in
                                  (model + ".osdi" for model in word.ws.OSDI)},
        "storage_nodes_bound": len(mapping), "probe_groups": targets, "hub_parasitics": probes.parasitics(netlist, hubs),
        "spec_corners": len(grid), "corners_with_a_paired_value": len(observed), "missing_corners": sorted(grid - observed),
        "worker_model_hashes_verified": worker_checks,
        "measurements_by_bench": BENCHES, "coverage_by_row": coverage,
        "delta_rows": deltas, "largest_absolute_delta_by_row": worst,
        "reference_measurements": REFERENCES,
    }
    save(rec / "record.json", result)


def check_deltas(record_dir):
    summary = lvs.load(record_dir / "record.json")
    with gzip.open(record_dir / "pex-envelope.json.gz", "rb") as f:
        payload = f.read()
    if hashlib.sha256(payload).hexdigest() != summary["pex_envelope_sha256"]:
        sys.exit("original PEX envelope digest mismatch")
    env = json.loads(payload)
    if summary["mode"] == "prepare":
        if env["delta"] or summary["delta_rows"]:
            sys.exit("unexpected delta in extract-only record")
        print("Extract-only record: zero measured deltas")
        return
    deltas, worst = compare_sources(env, record_dir)
    stored = {name: {k: v for k, v in row.items() if k != "probe_group"}
              for name, row in summary["largest_absolute_delta_by_row"].items()}
    if (deltas, worst) != (summary["delta_rows"], stored):
        sys.exit("replay mismatch: source deltas")
    count = sum(row["delta"] is not None for row in deltas)
    print(f"Reproduced a numerical delta for {count} of {len(deltas)} comparison rows")


def replay(original, fresh):
    a, b = [lvs.load(d / "record.json") for d in (original, fresh)]
    for field in ("inputs", "extracted_sha256", "probe_groups", "hub_parasitics", "pins", "grid", "submitter_osdi_sha256"):
        if a[field] != b[field]:
            sys.exit("replay mismatch: " + field)
    for name in ("probes.json.gz", "margin-drivers.json"):
        if word.load_report(str(original / name)) != word.load_report(str(fresh / name)):
            sys.exit("replay mismatch: " + name)
    for side in ("schematic", "extracted"):
        for kind in BENCHES:
            before, after = [lvs.load(d / side / kind / "submission.json") for d in (original, fresh)]
            if any(before[k] != after[k] for k in ("bench_sha256", "request_sha256", "includes")):
                sys.exit(f"replay mismatch: {side} {kind} bench or DUT")
    check_deltas(original)
    print("Reproduced the extracted netlist, probe bindings and all eight benches:", b["extracted_sha256"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check", "leg", "record", "replay", "check-deltas"])
    parser.add_argument("path", nargs="?", type=Path)
    args = parser.parse_args()
    if args.action == "check-deltas":
        if args.path is None:
            parser.error("check-deltas requires a record directory")
        check_deltas(args.path)
        return
    if args.action == "check":
        check_inputs()
        return
    rec = Path(os.environ["MACRO_PEX_RECORD"])
    mode = os.environ["MACRO_PEX_MODE"]
    if args.action == "leg":
        side = os.environ["KLT_PEX_SIDE"]
        print(json.dumps(leg(args.path, Path(os.environ["KLT_PEX_ARTIFACTS_DIR"]), rec, side, mode == "pilot", False)))
    elif args.action == "replay":
        replay(args.path, rec)
    else:
        record(mode, rec, Path(os.environ["MACRO_PEX_WORK"]))


if __name__ == "__main__":
    main()
