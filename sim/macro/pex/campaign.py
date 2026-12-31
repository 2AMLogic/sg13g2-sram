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
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(gzip.compress(data, mtime=0) if path.suffix == ".gz" else data)
    tmp.replace(path)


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
    dest.mkdir(parents=True, exist_ok=True)
    save(stage / "request.json", req)
    bench = stage / req["netlist"]
    closure = {p.name: lvs.sha(p) for p in stage.glob("*.spice")}
    identity = {"client_version": CLIENT_VERSION, "request_sha256": lvs.sha(stage / "request.json"),
                "bench_sha256": lvs.sha(bench), "includes": closure, "dry_run": dry,
                "staged_bench_sha256": evidence.staged_bench_sha256(bench)}
    # A pending submission and KLT's own output directory survive loss of
    # the PEX scratch tree. The exit code is published last, after collection.
    submission = dest / "submission.json"
    resume = submission.exists()
    out = stage / "out" if dry else dest / "receipts"
    if resume:
        previous = evidence.checked_submission(dest)
        if any(previous.get(k) != value for k, value in identity.items()):
            raise ValueError(f"{dest}: inputs differ from the submission to resume")
        if previous.get("exit_code") is not None:
            return previous
    else:
        if out.exists() and not dry:
            raise ValueError(f"{out}: cannot identify the previous submission")
        save(dest / "request.json", req)
        save(submission, identity)
    cmd = ["uvx", "--from", f"klayout-tools=={CLIENT_VERSION}", "klt", "sim", str(stage / "request.json"),
           "--backend", "batch", "--wait-for-capacity", "600", "-o", str(out), "--format", "json"]
    report_path = dest / "batch.json.gz"
    cmd += ["--dry-run"] if dry else ["--report-out", str(report_path)]
    prior = dest / "prior"
    if resume and not dry:
        if report_path.is_file():
            prior.mkdir(exist_ok=True)
            report_path.replace(prior / (lvs.sha(report_path) + ".json.gz"))
        cmd.append("--resume")
    result = subprocess.run(cmd, capture_output=True, text=True)
    receipt = {**identity, "exit_code": result.returncode}
    if prior.is_dir():
        receipt["prior_report_sha256"] = sorted(p.name.removesuffix(".json.gz") for p in prior.glob("*.json.gz"))
    if dry and result.returncode == 0:
        plan = json.loads(result.stdout)
        if (plan["status"] != "valid" or plan["backend"] != "batch"
                or plan["unit_count"] != len(word.requested_supplies(req["corners"]))
                or {f["name"]: f["sha256"] for f in plan["staged_includes"]} != closure):
            raise ValueError(f"{kind}: batch staging disagrees with requested circuit or corners")
        receipt.update(unit_count=plan["unit_count"], staged_model_inputs=plan["staged_files"])
    if result.returncode not in ((0,) if dry else (0, 3, 4)) or (not dry and not report_path.is_file()):
        log = re.sub(r"s3://[^/\s]+", "s3://<bucket>", result.stderr or result.stdout)
        (dest / "batch.stderr").write_text(log)
        if dry:
            sys.exit(f"{kind}: batch validation failed (exit {result.returncode}): {log[-1000:]}")
        if (result.returncode < 0 or result.returncode in (130, 143)
                or any(out.rglob("batch-receipt*.json")) or (out / "batch-shards.json").exists()):
            raise RuntimeError(f"{kind}: batch collection interrupted (exit {result.returncode}); resume the campaign at {dest.parents[1]}")
        # A submission failure has no source measurements. Keep the evidence
        # and let PEX emit its null/error rows, including the other leg.
        save(dest / "samples.json.gz", {})
    elif not dry:
        archive_batch_report(dest, kind, report_path)
    save(submission, receipt)
    return receipt


def archive_batch_report(dest, kind, report_path):
    report = word.load_report(str(report_path))
    save(dest / "provenance.json", word.ws.extract_provenance(report, lvs.load(PDK_PIN)))
    save(dest / "samples.json.gz", evidence.source_samples(report, kind, archive=dest))
    # KLT can return a partial report after an interrupt, or when a job
    # outlives the client's poll budget. Its map and running jobs are live.
    remote = report["environment"].get("remote") or {}
    if remote.get("interrupted") or any(
            d.get("code") in ("batch_poll_timeout", "batch_job_interrupted")
            for corner in report["corners"] for d in corner.get("diagnostics") or []):
        raise RuntimeError(f"{kind}: collection unfinished; resume the campaign at {dest.parents[1]}")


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


def input_hashes():
    return {str(p.relative_to(ROOT)): lvs.sha(p) for p in (
        lvs.GDS, lvs.SCHEMATIC, lvs.SOCKET, lvs.RECORD, lvs.EXTRACTED, PDK_PIN,
        *(ROOT / name for name in FIXTURE_SOURCES))}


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
        "inputs": input_hashes(),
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
            if (any(before[k] != after[k] for k in ("bench_sha256", "request_sha256", "includes"))
                    or before.get("staged_bench_sha256") != after.get("staged_bench_sha256")):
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
            models = model_inputs(args.path)
            save(args.path / "model-inputs.json", models)
            mode = os.getenv("MACRO_PEX_MODE")
            if mode in ("pilot", "grid"):
                path = Path(os.environ["MACRO_PEX_RECORD"]) / "campaign.json"
                identity = {"mode": mode, "inputs": input_hashes(), **models}
                if os.environ["MACRO_PEX_RESUME"] == "1":
                    if lvs.load(path) != identity:
                        sys.exit("resume requires the original mode, fixtures and models")
                else:
                    save(path, identity)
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
