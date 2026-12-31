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
import evidence
import margins
import probes

word = access.word
lvs = probes.lvs
ROOT = lvs.ROOT
PDK_PIN = evidence.PDK_PIN
CLIENT_VERSION = "0.10.14"
BENCHES = evidence.BENCHES
REFERENCES = {
    "standalone_read_hold_snm": "sim/bitcell/records/20261028T143337Z/grid_snm.json",
    "standalone_write_trip": "sim/bitcell/records/20261028T143337Z/grid_write.json",
    "column_driver_inclusive_write": "sim/array/records/20261213T040704Z/write_grid.json",
}
FIXTURE_SOURCES = (
    "sim/macro/run_pex.sh", "sim/macro/pex/campaign.py", "sim/macro/pex/probes.py",
    "sim/macro/pex/access.py", "sim/macro/pex/margins.py", "sim/macro/pex/evidence.py", "sim/array/word_readback.py",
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
    # KLT writes one launch receipt per job under the output directory.
    for i, path in enumerate(sorted((stage / "out").rglob("batch-receipt*.json"))):
        (dest / "receipts").mkdir(exist_ok=True)
        (dest / "receipts" / f"{i:03}.json").write_bytes(path.read_bytes())
    receipt = {"client_version": CLIENT_VERSION, "request_sha256": lvs.sha(dest / "request.json"),
               "bench_sha256": lvs.sha(bench), "includes": closure,
               "staged_bench_sha256": evidence.staged_bench_sha256(bench),
               "dry_run": dry, "exit_code": result.returncode}
    if dry and result.returncode == 0:
        plan = json.loads(result.stdout)
        if (plan["status"] != "valid" or plan["backend"] != "batch"
                or plan["unit_count"] != len(word.requested_supplies(req["corners"]))
                or {f["name"]: f["sha256"] for f in plan["staged_includes"]} != closure):
            raise ValueError(f"{kind}: batch staging disagrees with requested circuit or corners")
        receipt.update(unit_count=plan["unit_count"], staged_model_inputs=plan["staged_files"])
    save(dest / "submission.json", receipt)
    if result.returncode not in ((0,) if dry else (0, 3, 4)) or (not dry and not report_path.is_file()):
        log = re.sub(r"s3://[^/\s]+", "s3://<bucket>", result.stderr or result.stdout)
        (dest / "batch.stderr").write_text(log)
        if dry:
            sys.exit(f"{kind}: batch validation failed (exit {result.returncode}): {log[-1000:]}")
        # A submission failure has no source measurements. Keep the evidence
        # and let PEX emit its null/error rows, including the other leg.
        save(dest / "samples.json.gz", {})
    elif not dry:
        report = word.load_report(str(report_path))
        save(dest / "provenance.json", word.ws.extract_provenance(report, lvs.load(PDK_PIN)))
        save(dest / "samples.json.gz", evidence.source_samples(report, kind, archive=dest))
    return receipt


def model_inputs(work):
    """Stage the common model library once before either DUT can be measured."""
    stage = work / "model-check"
    req = access.prepare(lvs.SCHEMATIC, stage, "schematic", {}, typical=True)
    plan = batch(stage, work / "model-check-receipt", req, "access", dry=True)
    osdi = Path(os.environ["PDK_ROOT"]) / lvs.load(PDK_PIN)["variant"] / "libs.tech/ngspice/osdi"
    binaries = [osdi / (name + ".osdi") for name in word.ws.OSDI]
    return {
        "staged_model_sha256": evidence.staged_model_hashes(plan["staged_model_inputs"]),
        "submitter_osdi_sha256": {p.name: lvs.sha(p) for p in binaries},
    }


def leg(netlist, stage, rec, side, typical, dry, models):
    mapping, drivers = probes.probe_map(netlist) if side == "extracted" else ({}, {})
    if mapping:
        save(rec / "probes.json.gz", mapping)
        save(rec / "margin-drivers.json", drivers)
    for kind in BENCHES:
        directory = stage / kind
        if kind == "access":
            req = access.prepare(netlist, directory, side, mapping, typical)
        else:
            req = margins.prepare(kind, netlist, directory, side, pins(netlist), mapping, drivers, typical)
        dest = rec / side / kind
        batch(directory, dest, req, kind, dry)
    if not dry:
        doc, _ = evidence.read_leg(rec / side, lvs.sha(netlist), typical, dry, models)
        save(rec / side / "measurements.json", doc)
        return doc


def record(mode, rec, work):
    env = lvs.load(work / "envelope.json")
    if env["provenance"]["input"]["content_hash"] != "sha256:" + lvs.sha(lvs.GDS):
        raise ValueError("PEX layout differs from the LVS input")
    if env["reference_netlist_sha256"] != "sha256:" + lvs.sha(lvs.SCHEMATIC):
        raise ValueError("PEX reference differs from the LVS schematic")
    netlist = work / "macro.spice"
    if env["extraction"]["netlist_sha256"] != lvs.sha(netlist):
        raise ValueError("PEX netlist digest mismatch")
    models = lvs.load(work / "model-inputs.json")
    grid = os.getenv("MACRO_PEX_GRID", "grid")
    if mode == "prepare":
        if env["status"] != "not_checked" or env["measurement"]["mode"] != "extract-only":
            raise ValueError("expected an extract-only envelope")
        for side, dut in (("schematic", lvs.SCHEMATIC), ("extracted", netlist)):
            leg(dut, work / side, rec, side, typical=grid == "pilot", dry=True, models=models)
    comparison = evidence.comparison(env, rec, mode, grid, models)
    mapping = word.load_report(str(rec / "probes.json.gz"))
    pairs = (("schematic", lvs.SCHEMATIC), ("extracted", netlist))
    targets = probes.observed_nets(mapping)
    drivers = lvs.load(rec / "margin-drivers.json")
    hubs = {"CLK", "Q[0]", "VDD", "VSS", *(d["hub"] for d in drivers.values())}
    for target in targets.values():
        for cell in target["storage"].values():
            hubs.update(cell[key] for key in ("storage", "bitline", "wordline"))
    result = {
        "kind": "macro_pex", "mode": mode, "schematic_git_revision": subprocess.check_output(
            ["git", "log", "-1", "--format=%H", "--", str(lvs.SCHEMATIC)], cwd=ROOT, text=True).strip(),
        "grid": grid,
        "inputs": {str(p.relative_to(ROOT)): lvs.sha(p) for p in (
            lvs.GDS, lvs.SCHEMATIC, lvs.SOCKET, lvs.RECORD, lvs.EXTRACTED, PDK_PIN,
            *(ROOT / name for name in FIXTURE_SOURCES))},
        "pex_envelope_sha256": lvs.sha(work / "envelope.json"), "extracted_sha256": lvs.sha(netlist),
        "pins": {side: pins(dut) for side, dut in pairs},
        **models,
        "storage_nodes_bound": len(mapping), "probe_groups": targets, "hub_parasitics": probes.parasitics(netlist, hubs),
        **comparison,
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
    inputs = summary["inputs"]
    if (env["reference_netlist_sha256"] != "sha256:" + inputs[str(lvs.SCHEMATIC.relative_to(ROOT))]
            or env["extraction"]["netlist_sha256"] != summary["extracted_sha256"]
            or env["provenance"]["input"]["content_hash"] != "sha256:" + inputs[str(lvs.GDS.relative_to(ROOT))]
            or inputs[str(PDK_PIN.relative_to(ROOT))] != lvs.sha(PDK_PIN)):
        raise ValueError("record input identities disagree with the PEX envelope or PDK pin")
    comparison = evidence.comparison(env, record_dir, summary["mode"], summary["grid"], summary)
    for field, value in comparison.items():
        if summary[field] != value:
            raise ValueError("replay mismatch: " + field)
    deltas = comparison["delta_rows"]
    count = sum(row["delta"] is not None for row in deltas)
    print(f"Reproduced a numerical delta for {count} of {len(deltas)} comparison rows")


def replay(original, fresh):
    a, b = [lvs.load(d / "record.json") for d in (original, fresh)]
    for field in ("inputs", "schematic_git_revision", "extracted_sha256", "storage_nodes_bound",
                  "probe_groups", "hub_parasitics", "pins", "grid", "submitter_osdi_sha256"):
        if a[field] != b[field]:
            sys.exit("replay mismatch: " + field)
    if a.get("staged_model_sha256") != b.get("staged_model_sha256"):
        sys.exit("replay mismatch: staged model files")
    for name in ("probes.json.gz", "margin-drivers.json"):
        if word.load_report(str(original / name)) != word.load_report(str(fresh / name)):
            sys.exit("replay mismatch: " + name)
    for side in ("schematic", "extracted"):
        for kind in BENCHES:
            before, after = [evidence.checked_submission(d / side / kind) for d in (original, fresh)]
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
        if args.path is not None:
            save(args.path / "model-inputs.json", model_inputs(args.path))
        return
    rec = Path(os.environ["MACRO_PEX_RECORD"])
    mode = os.environ["MACRO_PEX_MODE"]
    if args.action == "leg":
        side = os.environ["KLT_PEX_SIDE"]
        models = lvs.load(Path(os.environ["MACRO_PEX_WORK"]) / "model-inputs.json")
        print(json.dumps(leg(args.path, Path(os.environ["KLT_PEX_ARTIFACTS_DIR"]), rec,
                             side, typical=mode == "pilot", dry=False, models=models)))
    elif args.action == "replay":
        replay(args.path, rec)
    else:
        record(mode, rec, Path(os.environ["MACRO_PEX_WORK"]))


if __name__ == "__main__":
    main()
