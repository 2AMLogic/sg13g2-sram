#!/usr/bin/env python3
"""Tests for sim/array/word_readback.py (pure Python, no simulator).

Run: python3 -I sim/array/test_word_readback.py
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from fcntl import LOCK_EX, flock
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import word_readback as wr

REPO = HERE.parent.parent
ARCHIVED_WRITE = HERE / "records/20261213T011450Z/reports/write_grid.json.gz"
ARCHIVED_PILOT = HERE / "records/20261222T041951Z/reports/pilot_r50.json.gz"
# Captured from klayout-tools==0.9.2's sim_batch_receipt.new_receipt(None, job_id,
# request, [None]) using wr.make_request (500 ps; nominal netlist
# "../../sim/array/bench_word.cir", control "../weak.cir"). The capacity-only
# fixture uses the nominal pilot with batch={"capacity_wait_s": 60, "max_concurrent_jobs": 2}.
# The job IDs and corner placeholder are synthetic. No jobs are submitted.
KLT_RECEIPTS = HERE / "fixtures/word_readback_receipts_0.9.2.json"
VDD = 1.2


def _good() -> dict:
    """Measurements of a macro that reads every expected word at full rail."""
    m = {"vdd_check": VDD}
    for _, _, word, slug in wr.READS:
        m.update({f"{slug}_q{k:02d}": VDD * wr._bit(word, k) for k in range(wr.N_BITS)})
    return m


def _flip(m: dict, slug: str, k: int) -> None:
    m[f"{slug}_q{k:02d}"] = VDD - m[f"{slug}_q{k:02d}"]


def _data_at(bench: str, t_ns: float) -> int:
    """D[31:0] as the generated PWL sources drive it at t_ns."""
    word = 0
    for k in range(wr.N_BITS):
        body = re.search(rf"(?m)^Vpd{k} pd{k} 0 PWL\((.*)\)$", bench).group(1).split()
        level = 0
        for t, v in zip(body[::2], body[1::2]):
            if float(t.rstrip("n")) <= t_ns:
                level = int(v)
        word |= level << k
    return word


def test_committed_bench_is_current():
    assert (HERE / "bench_word.cir").read_text() == wr.gen_bench(str(REPO / wr.MACRO_SPICE))


def test_good_capture_passes_and_names_every_stage():
    out = wr.verdict_word(_good())
    assert out["pass"] and not out["failures"] and len(out["reads"]) == len(wr.READS)
    assert {s: r["stage"] for s, r in out["reads"].items()} == {
        "vfy0": "preload verify", "vfy1": "preload verify",
        "wa_t": "after pattern A", "wa_n0": "after pattern A", "wa_n1": "after pattern A",
        "wb_t": "after complement of A", "wb_n0": "after complement of A", "wb_n1": "after complement of A"}


def test_flipped_bit_fails_the_named_address_and_pattern():
    m = _good()
    _flip(m, "wa_t", 7)
    out = wr.verdict_word(m)
    assert not out["pass"] and out["checks"]["after_a_target"] is False
    [f] = out["failures"]
    assert (f["address"], f["stage"], f["lanes_off"], f["error"]) == ("0x5A", "after pattern A", [7], "word mismatch")


def test_absent_neighbor_sample_does_not_pass():
    m = _good()
    del m["wb_n0_q03"]
    out = wr.verdict_word(m)
    assert not out["pass"] and out["checks"]["after_b_neighbors"] is None
    [f] = out["failures"]
    assert (f["address"], f["stage"], f["absent_pins"], f["lanes_off"]) == ("0x5B", "after complement of A", [3], [])
    assert f["error"] == "absent sample"


def test_partial_word_keeps_its_known_bad_lanes():
    m = _good()
    _flip(m, "vfy0", 7)
    del m["vfy0_q03"]
    out = wr.verdict_word(m)
    [f] = out["failures"]
    assert (f["lanes_off"], f["absent_pins"]) == ([7], [3])
    assert f["error"] == "word mismatch; absent sample" and out["checks"]["preload_verified"] is False


def test_data_input_never_carries_the_expected_word_in_a_read():
    bench = (HERE / "bench_word.cir").read_text()
    for kind, _, word, slug in wr.CYCLES:
        driven = _data_at(bench, wr.EDGES_NS[slug])
        assert driven == (word if kind == wr.WRITE else word ^ 0xFFFF_FFFF), slug


def test_input_echo_fails_every_read():
    bench = (HERE / "bench_word.cir").read_text()
    m = {"vdd_check": VDD}
    for _, _, _, slug in wr.READS:
        driven = _data_at(bench, wr.EDGES_NS[slug])
        m.update({f"{slug}_q{k:02d}": VDD * wr._bit(driven, k) for k in range(wr.N_BITS)})
    out = wr.verdict_word(m)
    assert not out["pass"] and len(out["failures"]) == len(wr.READS)


def _refused(fn, *args) -> str:
    try:
        fn(*args)
    except SystemExit as e:
        return str(e)
    raise AssertionError("not refused")


def test_rail_only_failure_names_the_lane_even_in_a_partial_word():
    m = _good()
    m["wa_t_q01"] = 0.95
    for missing in ([], [3]):
        if missing:
            del m["wa_t_q03"]
        [failure] = wr.verdict_word(m)["failures"]
        assert failure["pins_outside_rail"] == [1] and failure["lanes_off"] == []
        assert failure["absent_pins"] == missing


def _report(bench: Path, values: dict, macro: Path = REPO / wr.MACRO_SPICE) -> dict:
    # KLT records the bench first, then its include. External names are redacted.
    closure = []
    for path in (bench.resolve(), macro.resolve()):
        location = ({"scope": "repo", "path": path.relative_to(wr.REPO).as_posix()}
                    if path.is_relative_to(wr.REPO) else {"scope": "external", "path": None})
        closure.append({**location, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    return {"status": "pass", "netlist": {k: closure[0][k] for k in ("scope", "path")},
            "environment": {"netlist_closure": closure},
            "corners": [{"corner_id": "mos_tt/1.200V/25C", "supply_v": {"vdd": VDD}, "status": "pass",
                         "measurements": [{"name": n, "value": v} for n, v in values.items()]}]}


def test_public_reducer_gates_execution_and_keeps_observations():
    report = _report(HERE / "bench_word.cir", _good())
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "report.json"
        for report_status, corner_status in (("error", "error"), ("pass", "error"), ("error", "pass")):
            report["status"] = report_status
            corner = report["corners"][0]
            corner.update(status=corner_status, diagnostics=[{"message": "simulation failed"}] if corner_status == "error" else [])
            path.write_text(json.dumps(report))
            reduced = json.loads(subprocess.check_output([sys.executable, "-IB", wr.__file__, "reduce", path, "fixture"]))
            [row] = reduced["corners"]
            assert row["reads"]["wa_t"]["observed_word"] == wr.PATTERN_A
            assert row["pass"] == (corner_status == "pass")
            assert not reduced["all_pass"] and reduced["any_fail"]
            if corner_status == "error":
                assert row["error"] == "simulation failed"


def _record(tmp: Path, *, nominal_twice=False, grid_closure=None, step=wr.MAX_STEP_PS,
            typical=True, alter_control=False, macro_dir=None) -> Path:
    """Run the submission writer on real decks and pair the requests with synthetic captures."""
    (tmp / "requests").mkdir()
    (tmp / "reports").mkdir()
    nominal = HERE / "bench_word.cir"
    weak = tmp / "weak.cir"
    macro = (macro_dir or tmp) / "macro_weakdrv.spice"
    text, count = wr.weaken((REPO / wr.MACRO_SPICE).read_text(), "write")
    assert count == 4
    macro.write_text(text)
    wr.negctl_bench(str(nominal), str(weak), {"macro.spice": str(macro)})
    if alter_control:
        weak.write_text(weak.read_text().replace("Bcen CEN 0 V = 0", "Bcen CEN 0 V = 1"))
    for is_control, name, bench, report in (
        (False, "request_word_grid", nominal, "word_grid"),
        (True, "request_word_negctl", nominal if nominal_twice else weak, "negctl_word"),
    ):
        path = tmp / "requests" / f"{name}.json"
        net = os.path.relpath(bench, path.parent)
        wr.write_request(path, wr.make_request(typical or is_control, net, max_step_ps=step))
        values = _good()
        if is_control:
            _flip(values, "wa_t", 7)
        body = _report(bench, values, macro if bench == weak else REPO / wr.MACRO_SPICE)
        if grid_closure is not None and not is_control:
            body["environment"]["netlist_closure"] = grid_closure
        with gzip.open(tmp / "reports" / f"{report}.json.gz", "wt") as f:
            json.dump(body, f)
    return tmp


def test_record_describes_the_submitted_pilot_and_weakened_control():
    with tempfile.TemporaryDirectory() as tmp:
        rec = _record(Path(tmp), step=50)
        sub = json.loads((rec / "requests/request_word_grid.submission.json").read_text())
        record = wr.cmd_assemble_record(str(rec), "stamp")
    assert record["schematic_revision"]["commit"] == sub["commit"]
    assert record["schematic_revision"]["macro_spice_sha256"] == sub["files"][wr.MACRO_SPICE]
    assert record["word_readback"]["all_pass"] and record["weak_driver_negative_control"]["control_detected"]
    assert record["scope"].startswith("1 requested corner (")
    assert record["requested_corners"] == wr.ap._corners(True)
    stim = record["requested_stimulus"]
    assert stim["max_step_ps"] == 50 and stim["analysis"]["args"] == "50p 84n 0 50p uic"
    assert all(link["status"] == "unverified" for link in record["request_to_run"].values())


def test_record_keeps_full_grid_coverage_and_missing_results():
    with tempfile.TemporaryDirectory() as tmp:
        rec = _record(Path(tmp), typical=False)
        control = _read_capture(rec, "negctl_word")
        control["corners"] = []
        _write_capture(rec, "negctl_word", control)
        record = wr.cmd_assemble_record(str(rec), "stamp")
        for filename, count in (("word_readback.json", 44), ("negctl_word.json", 1)):
            rows = json.loads((rec / filename).read_text())["corners"]
            missing = [r for r in rows if r.get("error") == "missing requested corner"]
            assert len(missing) == count and all(r["unobserved"] for r in missing)
    assert record["scope"].startswith("45 requested corners (5 process x 3 supply x 3 temperature)")
    assert record["word_readback"]["passing_corner_count"] == 1
    assert len(record["word_readback"]["failing_corners"]) == 44
    assert not record["word_readback"]["all_pass"]


def _read_capture(rec: Path, label: str) -> dict:
    with gzip.open(rec / "reports" / f"{label}.json.gz", "rt") as f:
        return json.load(f)


def _write_capture(rec: Path, label: str, report: dict) -> None:
    with gzip.open(rec / "reports" / f"{label}.json.gz", "wt") as f:
        json.dump(report, f)


def test_copied_typical_capture_fails_at_other_requested_voltages():
    with tempfile.TemporaryDirectory() as tmp:
        rec = _record(Path(tmp), typical=False)
        report = _read_capture(rec, "word_grid")
        [typical] = report["corners"]
        report["corners"] = [{**typical, "corner_id": f"{p}/{v:.3f}V/{t}C", "supply_v": {"vdd": v}}
                             for p in wr.ap.PROCESS for v in wr.ap.SUPPLY_V for t in wr.ap.TEMP_C]
        _write_capture(rec, "word_grid", report)
        result = wr.cmd_assemble_record(rec, "stamp")["word_readback"]
        assert result["passing_corner_count"] == 15 and len(result["failing_corners"]) == 30 and not result["all_pass"]
        detail = json.loads((rec / "word_readback.json").read_text())
        assert detail["vdd_tolerance_v"] == 0.001
        for row in detail["corners"]:
            assert row["reads"]["wa_t"]["observed_word"] == wr.PATTERN_A
            assert row["vdd_v"] == VDD and row["requested_vdd_v"] == row["reported_vdd_v"]
            assert row["pass"] == (row["requested_vdd_v"] == VDD)


def test_supply_tolerance_and_inconsistent_report_metadata():
    report = _report(HERE / "bench_word.cir", _good())
    [corner] = report["corners"]
    vdd = next(m for m in corner["measurements"] if m["name"] == "vdd_check")
    for measured, expected in ((1.199, True), (1.201, True), (1.19899, False), (1.20101, False), (None, False)):
        vdd["value"] = measured
        assert wr.reduce_report(report, "grid")["all_pass"] == expected
    vdd["value"] = 1.08
    corner["supply_v"]["vdd"] = 1.08
    [row] = wr.reduce_report(report, "grid")["corners"]
    assert not row["pass"] and (row["requested_vdd_v"], row["reported_vdd_v"], row["vdd_v"]) == (VDD, 1.08, 1.08)


def test_control_requires_the_requested_supply_and_complete_evidence():
    with tempfile.TemporaryDirectory() as tmp:
        rec = _record(Path(tmp))
        report = _read_capture(rec, "negctl_word")
        [corner] = report["corners"]
        for measurements, expected in (({**_good(), "vdd_check": 1.08, "wa_t_q07": VDD}, "inconclusive"),
                                       ({}, "inconclusive"), ({"vdd_check": VDD}, "inconclusive"),
                                       (_good(), "not detected")):
            corner["measurements"] = [{"name": k, "value": v} for k, v in measurements.items()]
            _write_capture(rec, "negctl_word", report)
            record = wr.cmd_assemble_record(rec, "stamp")
            ctl = record["weak_driver_negative_control"]
            assert record["word_readback"]["all_pass"]
            assert ctl["status"] == expected and not ctl["control_detected"]
            assert f"(0.15 um stacks): {expected}." in (rec / "SUMMARY.md").read_text()


def test_stuck_low_control_is_inconclusive_and_keeps_preload_reads():
    with tempfile.TemporaryDirectory(dir=REPO) as tmp:
        rec = _record(Path(tmp))
        report = _read_capture(rec, "negctl_word")
        for m in report["corners"][0]["measurements"]:
            if m["name"] != "vdd_check":
                m["value"] = 0.0
        _write_capture(rec, "negctl_word", report)
        record = wr.cmd_assemble_record(rec, "stamp")
        assert record["word_readback"]["all_pass"]
        ctl = record["weak_driver_negative_control"]
        assert ctl["status"] == "inconclusive" and not ctl["control_detected"] and not ctl["corners"]
        assert "(0.15 um stacks): inconclusive." in (rec / "SUMMARY.md").read_text()
        [corner] = json.loads((rec / ctl["detail_file"]).read_text())["corners"]
        assert corner["checks"]["preload_verified"] is False
        for cycle in ("vfy0", "vfy1"):
            assert corner["reads"][cycle]["observed_word"] == 0
            assert corner["reads"][cycle]["lanes_off"]


def test_external_control_requires_the_bench_and_macro_hashes_in_their_roles():
    with tempfile.TemporaryDirectory() as tmp:
        rec = _record(Path(tmp))
        report = _read_capture(rec, "negctl_word")
        bench, macro = report["environment"]["netlist_closure"]
        assert report["netlist"] == {"path": None, "scope": "external"}
        assert bench["path"] is macro["path"] is None and bench["sha256"] != macro["sha256"]
        assert wr.cmd_assemble_record(rec, "stamp")["weak_driver_negative_control"]["control_detected"]
        for invalid in ([macro, bench], [bench, bench], [macro, macro], [bench], [bench, macro, macro],
                        [bench, {**macro, "scope": "absent"}]):
            report["environment"]["netlist_closure"] = invalid
            _write_capture(rec, "negctl_word", report)
            assert "report does not match its submission" in _refused(wr.cmd_assemble_record, rec, "stamp")
        report["environment"]["netlist_closure"] = [bench, macro]
        report["netlist"]["scope"] = "absent"
        _write_capture(rec, "negctl_word", report)
        assert "different top-level bench" in _refused(wr.cmd_assemble_record, rec, "stamp")


def test_control_include_can_cross_the_checkout_boundary():
    with tempfile.TemporaryDirectory(dir=REPO) as inside, tempfile.TemporaryDirectory() as outside:
        for bench_dir, macro_dir in ((inside, outside), (outside, inside)):
            rec = _record(Path(bench_dir), macro_dir=Path(macro_dir))
            ctl = wr.cmd_assemble_record(rec, "stamp")["weak_driver_negative_control"]
            assert ctl["control_detected"]


def test_partial_word_updates_rail_extrema_and_disqualifies_control():
    with tempfile.TemporaryDirectory() as tmp:
        rec = _record(Path(tmp))
        report = _read_capture(rec, "word_grid")
        values = _good()
        values.update(wa_t_q01=0.95, wa_t_q00=0.18)
        del values["wa_t_q03"]
        report["corners"][0]["measurements"] = [{"name": k, "value": v} for k, v in values.items()]
        _write_capture(rec, "word_grid", report)
        record = wr.cmd_assemble_record(rec, "stamp")
        assert record["word_readback"]["q_rail_extremes_v"] == {"min_high_v": 0.95, "max_low_v": 0.18}
        ctl = record["weak_driver_negative_control"]
        assert ctl["status"] == "inconclusive" and not ctl["control_detected"]
        assert "(0.15 um stacks): inconclusive." in (rec / "SUMMARY.md").read_text()


def test_nominal_deck_submitted_twice_is_refused():
    with tempfile.TemporaryDirectory() as tmp:
        rec = _record(Path(tmp), nominal_twice=True)
        assert "weak-driver variant" in _refused(wr.cmd_assemble_record, rec, "stamp")
        assert not (rec / "record.json").exists()


def test_weak_macro_with_changed_stimulus_is_refused():
    with tempfile.TemporaryDirectory() as tmp:
        rec = _record(Path(tmp), alter_control=True)
        assert "weak-driver variant" in _refused(wr.cmd_assemble_record, rec, "stamp")


def test_report_of_another_netlist_is_refused():
    with gzip.open(ARCHIVED_WRITE, "rt") as f:
        closure = json.load(f)["environment"]["netlist_closure"]
    with tempfile.TemporaryDirectory() as tmp:
        rec = _record(Path(tmp), grid_closure=closure)
        message = _refused(wr.cmd_assemble_record, str(rec), "stamp")
        assert "design/column/column.spice" in message and not (rec / "record.json").exists()


def test_replay_refuses_changed_archived_requests():
    with tempfile.TemporaryDirectory() as tmp:
        rec = _record(Path(tmp))
        for name in ("request_word_grid", "request_word_negctl"):
            path = rec / "requests" / f"{name}.json"
            original = path.read_bytes()
            req = json.loads(original)
            req["analysis"]["args"] = "50p 84n 0 50p uic"
            path.write_text(json.dumps(req))
            assert "request digest" in _refused(wr.cmd_assemble_record, rec, "stamp")
            assert not (rec / "word_readback.json").exists()
            path.write_bytes(original)


def _batch_receipts(rec: Path, label: str, fixture: str) -> list[Path]:
    """Archive KLT-generated receipts and the corresponding synthetic report job IDs."""
    receipts = json.loads(KLT_RECEIPTS.read_text())[fixture]
    job_ids = [receipt["job_id"] for receipt in receipts]
    report = _read_capture(rec, label)
    jobs = [{"job_id": job} for job in job_ids]
    report["environment"]["remote"] = jobs[0] if len(jobs) == 1 else {"fleet": jobs, "job_ids": job_ids}
    _write_capture(rec, label, report)
    dest = rec / "receipts" / label
    dest.mkdir(parents=True)
    paths = []
    for receipt in receipts:
        job = receipt["job_id"]
        path = dest / ("batch-receipt.json" if len(jobs) == 1 else f"batch-receipt-{job}.json")
        path.write_text(json.dumps(receipt))
        paths.append(path)
    return paths


def test_retry_with_valid_new_submissions_cannot_verify_old_reports():
    # The archived KLT receipts use the same relative netlist paths as these requests.
    with tempfile.TemporaryDirectory(dir=REPO) as tmp:
        rec = _record(Path(tmp))
        paths = {label: rec / "requests" / f"request_word_{suffix}.json"
                 for label, suffix in (("word_grid", "grid"), ("negctl_word", "negctl"))}
        receipts = {label: _batch_receipts(rec, label, fixture)[0]
                    for label, fixture in (("word_grid", "pilot_grid"), ("negctl_word", "pilot_control"))}
        reports = {label: (rec / "reports" / f"{label}.json.gz").read_bytes() for label in paths}
        subprocess.run([sys.executable, "-IB", wr.__file__, "assemble-record", rec, "original"], check=True)
        record = json.loads((rec / "record.json").read_text())
        assert all(link["status"] == "verified" for link in record["request_to_run"].values())
        assert record["requested_stimulus"]["max_step_ps"] == 500
        for path in paths.values():
            net = json.loads(path.read_text())["netlist"]
            wr.write_request(path, wr.make_request(typical=True, netlist=net, max_step_ps=50))
        for label, receipt in receipts.items():
            error = _refused(wr.cmd_assemble_record, rec, "retry")
            assert label in error and "request digest" in error
            receipt.unlink()
        record = wr.cmd_assemble_record(rec, "retry")
        assert record["requested_stimulus"]["max_step_ps"] == 50
        assert all(link["status"] == "unverified" for link in record["request_to_run"].values())
        assert "unverified for the grid and unverified for the control" in (rec / "SUMMARY.md").read_text()
        assert all((rec / "reports" / f"{label}.json.gz").read_bytes() == content for label, content in reports.items())


def test_receipts_must_cover_the_reported_jobs():
    with tempfile.TemporaryDirectory(dir=REPO) as tmp:
        rec = _record(Path(tmp), typical=False)
        first, second = _batch_receipts(rec, "word_grid", "full_grid")
        record = wr.cmd_assemble_record(rec, "stamp")
        assert record["request_to_run"]["word_grid"]["status"] == "verified"
        assert record["request_to_run"]["negctl_word"]["status"] == "unverified"
        second.unlink()
        link = wr.cmd_assemble_record(rec, "stamp")["request_to_run"]["word_grid"]
        assert link["status"] == "unverified" and link["matched_job_ids"] == ["job-a"]
        receipt = json.loads(first.read_text())
        first.write_text(json.dumps({**receipt, "job_id": "another-run"}))
        assert "job outside the report" in _refused(wr.cmd_assemble_record, rec, "stamp")


def test_receipt_digest_ignores_only_submission_scheduling():
    with tempfile.TemporaryDirectory() as tmp:
        receipts = Path(tmp)
        receipt_path = receipts / "batch-receipt.json"
        fixtures = json.loads(KLT_RECEIPTS.read_text())
        [receipt] = fixtures["pilot_grid"]
        receipt_path.write_text(json.dumps(receipt))
        request = wr.make_request(True, "../../sim/array/bench_word.cir")
        request["batch"].update(capacity_wait_s=30, max_concurrent_jobs=1)
        before = json.dumps(request)
        assert wr.request_run_link(receipts, request, [receipt["job_id"]])["status"] == "verified"
        assert json.dumps(request) == before
        request["batch"]["max_units_per_job"] = 2
        assert "request digest" in _refused(wr.request_run_link, receipts, request, [receipt["job_id"]])

        [receipt] = fixtures["batch_only_submission_fields"]
        receipt_path.write_text(json.dumps(receipt))
        request["batch"] = {"capacity_wait_s": 15, "max_concurrent_jobs": 1}
        assert wr.request_run_link(receipts, request, [receipt["job_id"]])["status"] == "verified"
        del request["batch"]
        assert wr.request_run_link(receipts, request, [receipt["job_id"]])["status"] == "verified"


def test_submitted_files_must_match_the_submitted_revision():
    files = wr.netlist_closure(HERE / "bench_word.cir")
    files[wr.MACRO_SPICE] = "0" * 64
    grid = {"commit": wr._git("rev-parse", "HEAD"), "netlist": "sim/array/bench_word.cir", "files": files}
    assert "macro.spice" in _refused(wr.schematic_revision, grid, {})


# --- the integration pilot and the grid it gates ------------------------------------------------------------
RUNTIMES = {"d500": 6000.0, "d50": 4000.0, "r500": 2000.0, "r50": 1500.0}


def _receipt(directory: Path, path: Path, job: str) -> dict:
    request = json.loads(path.read_text())
    del request["batch"]["capacity_wait_s"], request["batch"]["max_concurrent_jobs"]
    digest = hashlib.sha256(json.dumps(request, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    receipt = {"job_id": job, "request_sha256": digest}
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "batch-receipt.json").write_text(json.dumps(receipt))
    return receipt


def _with_model_evidence(report: dict, job: str) -> dict:
    """Use the actual staged-model and worker metadata with synthetic measurements."""
    captured = wr.load_report(str(ARCHIVED_PILOT))["environment"]
    env = report["environment"]
    for key in ("staged_model_inputs", "osdi_preload_runner_resolved", "remote"):
        env[key] = captured[key]
    env["remote"]["job_id"] = job
    return report


def _pilot_record(tmp: Path, **overrides) -> Path:
    """The four pilot requests paired with synthetic captures; overrides[label] edits its report."""
    (tmp / "requests").mkdir()
    (tmp / "reports").mkdir()
    for label, _, _ in wr.PILOT_VARIANTS:
        path = tmp / "requests" / f"request_pilot_{label}.json"
        bench = wr.HERE / "bench_word.cir"
        wr.write_request(path, wr.pilot_request(label, os.path.relpath(bench, path.parent)))
        report = _report(bench, _good(), wr.REPO / wr.MACRO_SPICE)
        job = f"job-{label}"
        receipts = tmp / "receipts" / f"pilot_{label}"
        receipt = _receipt(receipts, path, job)
        (receipts / "submit.json").write_text(json.dumps(receipt))
        _with_model_evidence(report, job)
        report["corners"][0]["runtime_s"] = RUNTIMES[label]
        if label in overrides:
            overrides[label](report)
        _write_capture(tmp, f"pilot_{label}", report)
    return tmp


def _shift(report: dict, slug: str, k: int, delta: float) -> None:
    m = next(m for m in report["corners"][0]["measurements"] if m["name"] == f"{slug}_q{k:02d}")
    m["value"] += delta


def _abort(report: dict, diagnostics=(("timestep_too_small", "ngspice aborted the transient"),
                                      ("analysis_aborted", "tran simulation(s) aborted")), runtime_s=505.5) -> None:
    corner = report["corners"][0]
    corner.update(status="error", runtime_s=runtime_s, measurements=[],
                  diagnostics=[{"code": code, "message": message} for code, message in diagnostics])


def test_pilot_requests_probe_both_levers_on_the_simlong_profile():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "requests").mkdir()
        assert wr.cmd_pilot_requests(str(tmp)) == ["d500", "d50", "r500", "r50"]
        for label, options, step in wr.PILOT_VARIANTS:
            path = tmp / "requests" / f"request_pilot_{label}.json"
            request = json.loads(path.read_text())
            assert request["corners"] == wr.ap._corners(True)
            assert request["analysis"]["args"] == f"{step}p {wr.T_STOP_NS:g}n 0 {step}p uic"
            assert request["options"].get("ngspice_options") == options
            assert request["batch"] == {"capacity_wait_s": 600, "max_units_per_job": 1, "max_concurrent_jobs": 3,
                                        "image_profile": "simlong"}
            assert request["options"]["timeout_s"] == wr.SIMLONG_TIMEOUT_S == 7200 - 120
            stim = json.loads(wr.submission_path(path).read_text())["stimulus"]
            assert (stim["max_step_ps"], stim["ngspice_options"], stim["job_profile"], stim["unit_timeout_s"]) == (
                step, options, "simlong", wr.SIMLONG_TIMEOUT_S)
            assert path.is_file() and wr.submission_path(path).is_file()
    assert wr.make_request()["options"]["timeout_s"] == wr.TIMEOUT_S == 3600 - 120
    assert "image_profile" not in wr.make_request()["batch"] and "ngspice_options" not in wr.make_request()["options"]


def test_pilot_verdict_validates_each_pair_and_prefers_default_tolerances():
    with tempfile.TemporaryDirectory() as tmp:
        rec = _pilot_record(Path(tmp), r500=lambda r: _shift(r, "wa_t", 3, 0.005), r50=lambda r: _shift(r, "wb_n0", 9, -0.005))
        pilot = wr.cmd_pilot_verdict(str(rec))
        assert json.loads((rec / "pilot.json").read_text()) == pilot
    by_pair = {(c["candidate"], c["reference"]): c for c in pilot["comparisons"]}
    assert all(c["status"] == "validated" for c in by_pair.values())
    assert by_pair["d500", "d50"]["max_abs_delta_v"] == 0 and by_pair["d500", "d50"]["pins_compared"] == 8 * 32
    assert abs(by_pair["r500", "d500"]["max_abs_delta_v"] - 0.005) < 1e-12
    campaign = pilot["campaign"]
    assert campaign["validated_variants"] == ["d50", "d500", "r50", "r500"] and campaign["decision"] is None
    # d500 (6000 s x 1.6) fits no profile; d50 fits simlong and, at the default tolerances, wins
    # over the faster relaxed runs that fit the default profile.
    assert [(f["label"], f["image_profile"], f["timeout_s"]) for f in campaign["fitting"]] == [
        ("d50", "simlong", wr.SIMLONG_TIMEOUT_S), ("r50", "sim", wr.TIMEOUT_S), ("r500", "sim", wr.TIMEOUT_S)]
    selected = campaign["selected"]
    assert (selected["label"], selected["max_step_ps"], selected["ngspice_options"], selected["image_profile"],
            selected["timeout_s"]) == ("d50", 50, None, "simlong", wr.SIMLONG_TIMEOUT_S)
    assert pilot["variants"]["d500"]["runtime_s"] == 6000.0 and pilot["variants"]["r50"]["job_ids"] == ["job-r50"]


def test_pilot_verdict_refutes_a_disagreement_and_an_engine_abort():
    with tempfile.TemporaryDirectory() as tmp:
        # 50 mV off a rail, still inside the 10 % rail window: both runs pass, the pins disagree.
        rec = _pilot_record(Path(tmp), d500=lambda r: _shift(r, "wa_t", 1, -0.05))
        pilot = wr.cmd_pilot_verdict(str(rec))
        by_pair = {(c["candidate"], c["reference"]): c for c in pilot["comparisons"]}
        assert by_pair["d500", "d50"]["status"] == "refuted" and "differ by more than 0.01 V" in by_pair["d500", "d50"]["reasons"][0]
        assert by_pair["d500", "d50"]["max_abs_delta_v"] == 0.05 and pilot["variants"]["d500"]["pass"]
        assert by_pair["r500", "d500"]["status"] == "refuted" and by_pair["r50", "d50"]["status"] == "validated"
        assert pilot["campaign"]["validated_variants"] == ["r50"]
        assert pilot["campaign"]["selected"]["label"] == "r50"
        report = _read_capture(rec, "pilot_r50")
        _abort(report)
        _write_capture(rec, "pilot_r50", report)
        pilot = wr.cmd_pilot_verdict(str(rec))
        [reason] = next(c for c in pilot["comparisons"] if c["candidate"] == "r50")["reasons"]
        assert "the engine aborted on this deck at these settings" in reason and "505.5 s" in reason
        assert pilot["campaign"]["decision"] == "needed" and pilot["campaign"]["selected"] is None
        assert pilot["campaign"]["fitting"] == []


def test_short_campaign_uses_sim_and_can_resume_an_older_simlong_selection():
    with tempfile.TemporaryDirectory() as tmp:
        rec = _pilot_record(Path(tmp), d500=lambda r: r["corners"][0].update(runtime_s=2000))
        pilot = wr.cmd_pilot_verdict(rec)
        selected = pilot["campaign"]["selected"]
        assert (selected["label"], selected["image_profile"], selected["timeout_s"]) == ("d500", "sim", wr.TIMEOUT_S)
        # Before shorter jobs used sim, the identical evidence selected this longer ceiling.
        selected.update(image_profile=wr.SIMLONG, timeout_s=wr.SIMLONG_TIMEOUT_S)
        (rec / "pilot.json").write_text(json.dumps(pilot))
        assert wr.cmd_grid_requests(rec) == selected
        assert wr.cmd_pilot_verdict(rec)["campaign"]["selected"] == selected
        assert wr.cmd_grid_requests(rec, resume=True) == selected
        selected["timeout_s"] += 1
        (rec / "pilot.json").write_text(json.dumps(pilot))
        assert "do not validate" in _refused(wr.cmd_grid_requests, rec, True)


def test_pilot_verdict_is_inconclusive_when_a_run_did_not_finish():
    with tempfile.TemporaryDirectory() as tmp:
        rec = _pilot_record(Path(tmp), d500=lambda r: _abort(r, (("batch_job_timeout", "killed at the job ceiling"),), None))
        pilot = wr.cmd_pilot_verdict(str(rec))
        by_pair = {(c["candidate"], c["reference"]): c for c in pilot["comparisons"]}
        assert by_pair["d500", "d50"]["status"] == by_pair["r500", "d500"]["status"] == "inconclusive"
        assert "lower bound" in by_pair["d500", "d50"]["reasons"][0]
        assert by_pair["r50", "d50"]["status"] == "validated"
        assert pilot["campaign"]["selected"]["label"] == "r50" and pilot["variants"]["d500"]["failure_kind"] == "incomplete"
        report = _read_capture(rec, "pilot_r50")
        report["corners"][0]["measurements"] = [m for m in report["corners"][0]["measurements"] if m["name"] != "wb_n1_q03"]
        _write_capture(rec, "pilot_r50", report)
        pilot = wr.cmd_pilot_verdict(str(rec))
        [reason] = next(c for c in pilot["comparisons"] if c["candidate"] == "r50")["reasons"]
        assert "0x58 after complement of A (absent sample)" in reason
        assert pilot["variants"]["r50"]["stages"]["b"]["neighbors_absent"] == ["wb_n1"]
        assert pilot["variants"]["r50"]["stages"]["b"]["target_absent"] is False


def test_agreement_only_at_the_coarse_step_cannot_authorize_a_grid():
    with tempfile.TemporaryDirectory() as tmp:
        rec = _pilot_record(Path(tmp), d50=_abort, r50=_abort)
        pilot = wr.cmd_pilot_verdict(rec)
        coarse = next(c for c in pilot["comparisons"] if c["candidate"] == "r500" and c["reference"] == "d500")
        assert coarse["status"] == "validated"
        assert pilot["campaign"]["selected"] is None and not pilot["campaign"]["validated_variants"]
        assert "validated no configuration" in _refused(wr.cmd_grid_requests, rec)


def test_pilot_requires_the_reported_job_and_its_request_receipt():
    with tempfile.TemporaryDirectory() as tmp:
        rec = _pilot_record(Path(tmp))
        wr.cmd_pilot_verdict(rec)
        original = _read_capture(rec, "pilot_d50")
        _write_capture(rec, "pilot_d50", _read_capture(rec, "pilot_d500"))
        assert "matching request receipt" in _refused(wr.cmd_pilot_verdict, rec)
        assert "matching request receipt" in _refused(wr.cmd_grid_requests, rec)  # stale pilot.json
        _write_capture(rec, "pilot_d50", original)
        receipt = rec / "receipts/pilot_d50/batch-receipt.json"
        body = json.loads(receipt.read_text())
        receipt.write_text(json.dumps({**body, "request_sha256": "0" * 64}))
        assert "request digest" in _refused(wr.cmd_pilot_verdict, rec)
        receipt.write_text(json.dumps({**body, "job_id": "different-job"}))
        assert "conflicting pilot jobs" in _refused(wr.cmd_pilot_verdict, rec)
        receipt.unlink()
        assert wr.cmd_pilot_verdict(rec)["variants"]["d50"]["job_ids"] == ["job-d50"]
        receipt.with_name("submit.json").unlink()
        assert "matching request receipt" in _refused(wr.cmd_pilot_verdict, rec)


def test_pilot_checks_named_variant_even_when_its_job_and_digest_match():
    with tempfile.TemporaryDirectory() as tmp:
        rec = _pilot_record(Path(tmp))
        path = rec / "requests/request_pilot_d50.json"
        netlist = json.loads(path.read_text())["netlist"]
        for variant in ("d500", "r50"):
            wr.write_request(path, wr.pilot_request(variant, netlist))
            directory = rec / "receipts/pilot_d50"
            receipt = _receipt(directory, path, "job-d50")
            (directory / "submit.json").write_text(json.dumps(receipt))
            assert "differs from pilot variant d50" in _refused(wr.cmd_pilot_verdict, rec)


def _grid_captures(rec: Path, control_values: dict) -> None:
    """Captures for the grid and control requests of a record made by grid-requests."""
    grid = json.loads((rec / "requests/request_word_grid.json").read_text())
    control = json.loads((rec / "requests/request_word_negctl.json").read_text())
    nominal = _report(wr.HERE / "bench_word.cir", _good(), wr.REPO / wr.MACRO_SPICE)
    [typical] = nominal["corners"]
    # The capture scaled to each requested supply: every pin and the supply check move with VDD.
    nominal["corners"] = [{**typical, "corner_id": cid, "supply_v": {"vdd": vdd},
                           "measurements": [{**m, "value": round(m["value"] * vdd / VDD, 9)} for m in typical["measurements"]]}
                          for cid in sorted(ws_ids(grid["corners"])) for vdd in [float(cid.split("/")[1][:-1])]]
    _write_capture(rec, "word_grid", _with_model_evidence(nominal, "job-word_grid"))
    weak = (rec / "requests" / control["netlist"]).resolve()
    negative = _report(weak, control_values, weak.parent / "macro_weakdrv.spice")
    _write_capture(rec, "negctl_word", _with_model_evidence(negative, "job-negctl_word"))
    for member, suffix in (("word_grid", "grid"), ("negctl_word", "negctl")):
        _receipt(rec / "receipts" / member, rec / "requests" / f"request_word_{suffix}.json", f"job-{member}")


def test_grid_refuses_to_publish_either_member_without_a_verified_receipt():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        rec = root / "record"
        rec.mkdir()
        _pilot_record(rec)
        assert wr.cmd_pilot_verdict(rec)["campaign"]["selected"]["ngspice_options"] is None
        wr.cmd_grid_requests(rec)
        _grid_captures(rec, _good())
        # Return same-circuit reports through the public batch-set entry point.
        members = []
        for name, suffix in (("word_grid", "grid"), ("negctl_word", "negctl")):
            report_path = root / f"{name}.json"
            report_path.write_text(json.dumps(_read_capture(rec, name)))
            members.append({"request": str(rec / "requests" / f"request_word_{suffix}.json"), "report": str(report_path)})
        batch = root / "batch.json"
        batch.write_text(json.dumps({"requests": members}))
        stub = root / "klt"
        stub.write_text('#!/bin/sh\ncat "$BATCH_RESULT"\n')
        stub.chmod(0o755)
        env = {**os.environ, "PATH": f"{root}:{os.environ['PATH']}", "PDK_ROOT": tmp, "BATCH_RESULT": str(batch)}
        for name in ("word_grid", "negctl_word"):
            receipt = rec / "receipts" / name / "batch-receipt.json"
            saved = receipt.read_bytes()
            receipt.unlink()
            report_path = root / f"{name}.json"
            original = report_path.read_bytes()
            other = json.loads(original)
            other["environment"]["remote"]["job_id"] = "job-at-relaxed-tolerances"
            other["environment"]["ngspice_options"] = wr.RELAXED_OPTIONS
            report_path.write_text(json.dumps(other))
            result = subprocess.run([HERE / "run_word_readback.sh", "grid", rec], env=env, text=True, capture_output=True)
            assert result.returncode != 0 and "unverified request-to-run link" in result.stderr, result.stdout + result.stderr
            assert not any((rec / p).exists() for p in ("record.json", "SUMMARY.md", "word_readback.json", "negctl_word.json"))
            receipt.write_bytes(saved)
            report_path.write_bytes(original)
        (rec / "pilot.json").unlink()
        assert "collect the pilot" in _refused(wr.cmd_assemble_record, rec, "incomplete-pilot")
        assert not (rec / "record.json").exists()


def _wrong_model_source(report: dict) -> None:
    env = report["environment"]
    name = "sg13g2_moslv_mod.lib"
    staged = next(f for f in env["staged_model_inputs"] if f["name"] == name)
    staged.update(source_sha256="0" * 64, sha256="1" * 64)
    worker = env["remote"]
    for models in (worker["runner_model_inputs"], worker["worker_environment"]["model_inputs"]):
        next(f for f in models if f["name"] == name)["sha256"] = staged["sha256"]


def _wrong_worker_model(report: dict) -> None:
    report["environment"]["remote"]["worker_environment"]["model_inputs"][0]["sha256"] = "0" * 64


def _wrong_osdi(report: dict) -> None:
    report["environment"]["remote"]["runner_osdi_preload"][0]["sha256"] = "0" * 64


def test_actual_model_evidence_gates_pilot_and_campaign():
    with tempfile.TemporaryDirectory() as tmp:
        rec = _pilot_record(Path(tmp), r500=_abort)
        assert wr.cmd_pilot_verdict(rec)["campaign"]["selected"]["label"] == "d50"
        wr.cmd_grid_requests(rec)
        _grid_captures(rec, _good())
        original = _read_capture(rec, "pilot_d50")
        cases = (("model_sources_match_pin", _wrong_model_source),
                 ("all_shards_staged_models_match", _wrong_worker_model),
                 ("all_shards_osdi_preload_match", _wrong_osdi))
        for key, corrupt in cases:
            report = _read_capture(rec, "pilot_d50")
            corrupt(report)
            _write_capture(rec, "pilot_d50", report)
            # A saved, formerly validated pilot cannot still authorize a grid.
            assert "collected reports do not validate" in _refused(wr.cmd_grid_requests, rec)
            pilot = wr.pilot_verdict(rec)
            evidence = pilot["variants"]["d50"]["model_evidence"]
            assert not evidence[key] and all(v for k, v in evidence.items() if k != key)
            assert pilot["campaign"]["selected"] is None
            comparison = next(c for c in pilot["comparisons"] if c["candidate"] == "d500")
            assert comparison["status"] == "inconclusive" and key in comparison["reasons"][0]
            _write_capture(rec, "pilot_d50", original)
        for member, label in (("grid", "word_grid"), ("control", "negctl_word")):
            original = _read_capture(rec, label)
            for key, corrupt in cases:
                report = _read_capture(rec, label)
                corrupt(report)
                _write_capture(rec, label, report)
                error = _refused(wr.cmd_assemble_record, rec, "stamp")
                assert f"{member} has unverified model provenance" in error and key in error
                assert not (rec / "record.json").exists()
                _write_capture(rec, label, original)
        assert wr.cmd_assemble_record(rec, "stamp")["word_readback"]["all_pass"]


def test_grid_requests_follow_the_validated_pilot_and_refuse_without_one():
    with tempfile.TemporaryDirectory() as tmp:
        rec = _pilot_record(Path(tmp))
        rec_pilot = Path(str(rec) + "-nopilot")
        (rec_pilot / "requests").mkdir(parents=True)
        assert "collect the pilot before the grid" in _refused(wr.cmd_grid_requests, str(rec_pilot))
        (rec_pilot / "pilot.json").write_text(json.dumps({"campaign": {"selected": None, "decision": "needed"}}))
        assert "validated no configuration that fits a job ceiling" in _refused(wr.cmd_grid_requests, str(rec_pilot))
        assert not (rec_pilot / "requests/request_word_grid.json").exists()
        wr.cmd_pilot_verdict(str(rec))
        selected = wr.cmd_grid_requests(str(rec))
        assert selected["label"] == "d50"
        grid = json.loads((rec / "requests/request_word_grid.json").read_text())
        control = json.loads((rec / "requests/request_word_negctl.json").read_text())
        assert len(ws_ids(grid["corners"])) == 45 and ws_ids(control["corners"]) == {wr.PILOT_CORNER}
        for request in (grid, control):
            assert request["analysis"]["args"].startswith("50p ") and "ngspice_options" not in request["options"]
            assert request["batch"]["image_profile"] == "simlong" and request["options"]["timeout_s"] == wr.SIMLONG_TIMEOUT_S
            assert request["batch"]["capacity_retries"] == 4
        weak = (rec / "benches/macro_weakdrv.spice").read_text()
        expected, count = wr.weaken((REPO / wr.MACRO_SPICE).read_text(), "write")
        assert weak == expected and count == 4 and weak != (REPO / wr.MACRO_SPICE).read_text()
        assert ".include ./macro_weakdrv.spice" in (rec / "benches/bench_word_negctl.cir").read_text()
        values = _good()
        _flip(values, "wa_t", 7)
        _grid_captures(rec, values)
        record = wr.cmd_assemble_record(str(rec), "stamp")
        assert record["integration_pilot"]["campaign"]["selected"]["label"] == "d50"
        assert record["word_readback"]["all_pass"] and record["weak_driver_negative_control"]["control_detected"]
        summary = (rec / "SUMMARY.md").read_text()
        assert "- Integration pilot at mos_tt/1.200V/25C (simlong, `pilot.json`):" in summary
        assert "d500 against d50: validated (d500 6000.0 s, d50 4000.0 s, max |dQ| 0 V)" in summary
        assert ("Campaign configuration: d50: 50 ps, ngspice defaults, profile simlong, unit timeout 7080 s "
                "(pilot 4000.0 s x 1.6)") in summary
        # A request edited after its submission is refused by the digest; one resubmitted at
        # another cap than the pilot validated is not the campaign either.
        (rec / "requests/request_word_grid.json").write_text(json.dumps({**grid, "analysis": {"kind": "tran", "args": "500p 84n 0 500p uic"}}))
        assert "does not match a captured request digest" in _refused(wr.cmd_assemble_record, str(rec), "stamp")
        control = json.loads((rec / "requests/request_word_negctl.json").read_text())
        wr.write_request(rec / "requests/request_word_grid.json", wr.make_request(False, grid["netlist"], 500, profile="simlong"))
        assert "differ in analysis" in _refused(wr.cmd_assemble_record, str(rec), "stamp")
        wr.write_request(rec / "requests/request_word_negctl.json",
                         wr.make_request(True, control["netlist"], 500, profile="simlong"))
        assert "not submitted at the pilot's validated configuration" in _refused(wr.cmd_assemble_record, str(rec), "stamp")


def test_assembly_checks_profile_and_timeout_of_each_member():
    with tempfile.TemporaryDirectory() as tmp:
        rec = _pilot_record(Path(tmp))
        wr.cmd_pilot_verdict(rec)
        wr.cmd_grid_requests(rec)
        _grid_captures(rec, _good())
        for suffix, member in (("grid", "grid"), ("negctl", "control")):
            path = rec / "requests" / f"request_word_{suffix}.json"
            original = json.loads(path.read_text())
            for section, key, value in (("batch", "image_profile", "sim"), ("options", "timeout_s", wr.TIMEOUT_S)):
                changed = {**original, section: {**original[section], key: value}}
                wr.write_request(path, changed)
                assert f"{member} was not submitted at the pilot's validated configuration" in _refused(
                    wr.cmd_assemble_record, rec, "stamp")
            wr.write_request(path, original)


def _commit(repo: Path, message: str) -> None:
    subprocess.run(["git", "-C", repo, "add", "."], check=True)
    subprocess.run(["git", "-C", repo, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                    "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", message], check=True)


def _simulation_checkout(root: Path) -> Path:
    repo = root / "repo"
    subprocess.run(["git", "init", "--quiet", repo], check=True)
    for name in ("sim/array/bench_word.cir", wr.MACRO_SPICE, "sim/pdk.json"):
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / name, path)
    _commit(repo, "Initial simulation inputs")
    return repo


def test_pilot_and_campaign_require_the_same_circuit_across_commits():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        repo = _simulation_checkout(root)
        bench = repo / "sim/array/bench_word.cir"
        macro = repo / wr.MACRO_SPICE
        with patch.multiple(wr, REPO=repo, HERE=bench.parent):
            rec = root / "original"
            rec.mkdir()
            _pilot_record(rec)
            pilot = wr.cmd_pilot_verdict(rec)
            assert pilot["nominal_files"] == wr.netlist_closure(bench)
            # Old pilot summaries lack this field; their collected reports still bind the circuit.
            del pilot["nominal_files"]
            (rec / "pilot.json").write_text(json.dumps(pilot))
            (repo / "README.md").write_text("Unrelated documentation edit\n")
            _commit(repo, "Unrelated commit")
            wr.cmd_grid_requests(rec)
            _grid_captures(rec, _good())
            assert wr.cmd_assemble_record(rec, "stamp")["integration_pilot"]["campaign"]["selected"]["label"] == "d50"

            original_macro = macro.read_text()
            changed_macro = original_macro.replace("XMN Y A VSS VSS sg13_lv_nmos w=0.5u",
                                                   "XMN Y A VSS VSS sg13_lv_nmos w=0.8u", 1)
            assert changed_macro != original_macro
            macro.write_text(changed_macro)
            _commit(repo, "Change inverter width")
            assert "circuit differs from the validated pilot" in _refused(wr.cmd_grid_requests, rec)
            # Old captures are still replayable after the checkout's circuit changes.
            assert wr.cmd_assemble_record(rec, "stamp")["word_readback"]["all_pass"]

            changed = root / "changed"
            changed.mkdir()
            _pilot_record(changed)
            wr.cmd_pilot_verdict(changed)
            wr.cmd_grid_requests(changed)
            _grid_captures(changed, _good())
            # A mixed pilot cannot validate even when the reports and receipts independently match.
            saved = {}
            for pattern in ("requests/request_pilot_d50.*", "reports/pilot_d50.*", "receipts/pilot_d50/*"):
                for path in changed.glob(pattern):
                    destination = rec / path.relative_to(changed)
                    saved[destination] = destination.read_bytes()
                    shutil.copyfile(path, destination)
            assert "pilot variants use different circuits" in _refused(wr.cmd_pilot_verdict, rec)
            for path, content in saved.items():
                path.write_bytes(content)
            # Pair the changed grid with the original pilot's complete, valid evidence.
            for pattern in ("requests/request_pilot_*", "reports/pilot_*", "receipts/pilot_*/*"):
                for path in rec.glob(pattern):
                    shutil.copyfile(path, changed / path.relative_to(rec))
            shutil.copyfile(rec / "pilot.json", changed / "pilot.json")
            assert "circuit differs from the validated pilot" in _refused(wr.cmd_assemble_record, changed, "stamp")

            macro.write_text(original_macro)
            bench.write_text(bench.read_text() + "* Changed bench\n")
            _commit(repo, "Change nominal bench")
            assert "circuit differs from the validated pilot" in _refused(wr.cmd_grid_requests, rec)


def test_campaign_model_configuration_and_pdk_pin():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        repo = _simulation_checkout(root)
        with patch.multiple(wr, REPO=repo, HERE=repo / "sim/array"):
            rec = _pilot_record(root)
            pilot = wr.cmd_pilot_verdict(rec)
            wr.cmd_grid_requests(rec)
            _grid_captures(rec, _good())
            pin_path = repo / "sim/pdk.json"
            pin = json.loads(pin_path.read_text())
            members = [rec / f"requests/request_word_{name}.json" for name in ("grid", "negctl")]
            requests = [json.loads(p.read_text()) for p in members]

            with patch.dict(wr.ap.post_common.MODELS, lib="different.lib"):
                assert "model configuration or PDK pin" in _refused(wr.cmd_grid_requests, rec)
            # The control, too, must use the pilot's staged models and OSDI preload list.
            for key, value in (("stage_model_inputs", False), ("osdi_preload", [])):
                changed = {**requests[1], "options": {**requests[1]["options"], key: value}}
                wr.write_request(members[1], changed)
                assert "model configuration or PDK pin" in _refused(wr.cmd_assemble_record, rec, "stamp")
            wr.write_request(members[1], requests[1])

            # Both a release change and different model sources under the same tag invalidate the pilot.
            for changed_pin in ({**pin, "release_tag": "another-release"},
                                {**pin, "ngspice_model_sources": {**pin["ngspice_model_sources"], "sha256": {}}}):
                pin_path.write_text(json.dumps(changed_pin))
                _commit(repo, "Change PDK pin")
                assert "model configuration or PDK pin" in _refused(wr.cmd_grid_requests, rec)
                for path, request in zip(members, requests):
                    changed = {**request, "options": {**request["options"], "pdk_revision": changed_pin["release_tag"]}}
                    wr.write_request(path, changed)
                assert "model configuration or PDK pin" in _refused(wr.cmd_assemble_record, rec, "stamp")
            # A correctly receipted variant from the new pin cannot join the three original variants.
            path = rec / "requests/request_pilot_d50.json"
            wr.write_request(path, wr.pilot_request("d50", json.loads(path.read_text())["netlist"]))
            _receipt(rec / "receipts/pilot_d50", path, "job-d50")
            assert "pilot variants use different model configurations" in _refused(wr.cmd_pilot_verdict, rec)
            assert pilot["model_configuration"]["pdk_pin"]["release_tag"] == pin["release_tag"]


def test_resume_preserves_the_original_submission_after_head_advances():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        repo = _simulation_checkout(root)
        with patch.multiple(wr, REPO=repo, HERE=repo / "sim/array"):
            rec = _pilot_record(root)
            wr.cmd_pilot_verdict(rec)
            wr.cmd_grid_requests(rec)
            _grid_captures(rec, _good())
            submitted_at = wr._git("rev-parse", "HEAD")
            originals = {path: path.read_bytes() for path in (rec / "requests").glob("request_word_*.json")}
            (repo / "README.md").write_text("Unrelated edit\n")
            _commit(repo, "Documentation after submission")
            assert wr._git("rev-parse", "HEAD") != submitted_at
            wr.cmd_grid_requests(rec, resume=True)
            assert all(path.read_bytes() == data for path, data in originals.items())
            assert wr.cmd_assemble_record(rec, "stamp")["schematic_revision"]["commit"] == submitted_at

            path = rec / "requests/request_word_grid.json"
            path.write_bytes(originals[path] + b" ")
            assert "captured request digest" in _refused(wr.cmd_grid_requests, rec, True)
            path.write_bytes(originals[path])
            for path in originals:
                path.unlink()
            assert "resume requires the original" in _refused(wr.cmd_grid_requests, rec, True)
            assert all(not path.exists() for path in originals)


def test_pending_pilot_checks_saved_inputs_before_submission():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        repo = _simulation_checkout(root)
        with patch.multiple(wr, REPO=repo, HERE=repo / "sim/array"):
            rec = _pilot_record(root)
            originals = {p: p.read_bytes() for p in (rec / "requests").glob("*.json")}
            (repo / "README.md").write_text("Unrelated edit\n")
            _commit(repo, "Documentation after submission")
            wr.cmd_check_pilot_requests(rec)
            assert all(path.read_bytes() == contents for path, contents in originals.items())
            path = rec / "requests/request_pilot_r50.json"
            path.write_bytes(originals[path] + b" ")
            assert "captured request digest" in _refused(wr.cmd_check_pilot_requests, rec)
            path.write_bytes(originals[path])
            pin_path = repo / "sim/pdk.json"
            pin = json.loads(pin_path.read_text())
            pin["ngspice_model_sources"]["sha256"]["sg13g2_moslv_mod.lib"] = "0" * 64
            pin_path.write_text(json.dumps(pin))
            _commit(repo, "Different PDK sources at the same release tag")
            assert "PDK pin differs" in _refused(wr.cmd_check_pilot_requests, rec)


def test_collect_replays_archived_spot_loss_and_preserves_status_on_refresh_failure():
    archive = ARCHIVED_PILOT.parent.parent
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        rec, fleet = root / "record", root / "fleet"
        # Give the copied submissions their recorded PDK inputs even in a shallow CI clone.
        subprocess.run(["git", "init", "--quiet", root], check=True)
        pin = json.loads((archive / "pilot.json").read_text())["model_configuration"]["pdk_pin"]
        (root / "sim").mkdir()
        (root / "sim/pdk.json").write_text(json.dumps(pin))
        _commit(root, "Archived pilot PDK inputs")
        revision = subprocess.check_output(["git", "-C", root, "rev-parse", "HEAD"], text=True).strip()
        shutil.copytree(archive / "requests", rec / "requests")
        shutil.copytree(archive / "receipts", rec / "receipts")
        fleet.mkdir()
        for sidecar in (rec / "requests").glob("*.submission.json"):
            sidecar.write_text(json.dumps({**json.loads(sidecar.read_text()), "commit": revision}))

        for label, _, _ in wr.PILOT_VARIANTS:
            status = rec / f"receipts/pilot_{label}/status.json"
            observed = json.loads(status.read_bytes())
            job = observed["job_id"]
            shutil.copyfile(status, fleet / f"{job}.json")
            report = archive / f"reports/pilot_{label}.json.gz"
            if report.exists():
                shutil.copyfile(report, fleet / f"{job}.json.gz")
                (fleet / f"{job}.exit").write_text(observed["exit_code"])

        stub = root / "klt"
        stub.write_text("""#!/usr/bin/env bash
set -eu
if [[ "$1 $2" == "sim --job-status" ]]; then
    [[ ! -e "$FLEET/$3.fail" ]] || exit 5
    cat "$FLEET/$3.json"
else
    [[ "$1" == sim && "$5" == --attach && "$9" == --report-out ]]
    cp "$FLEET/$6.json.gz" "${10}"
    exit "$(cat "$FLEET/$6.exit")"
fi
""")
        stub.chmod(0o755)
        env = {**os.environ, "PATH": f"{root}:{os.environ['PATH']}", "PDK_ROOT": tmp,
               "FLEET": str(fleet), "GIT_DIR": str(root / ".git")}

        def collect():
            return subprocess.run([HERE / "run_word_readback.sh", "collect", rec], env=env,
                                  text=True, capture_output=True)

        saved = rec / "receipts/pilot_d50/status.json"
        original = saved.read_bytes()
        reclaimed = json.loads(original)
        response = fleet / (reclaimed["job_id"] + ".json")
        failed = response.with_suffix(".fail")
        failed.touch()
        assert collect().returncode == 5
        assert saved.read_bytes() == original
        failed.unlink()
        for invalid in (b"", b"{", json.dumps({**reclaimed, "job_id": "another-job"}).encode()):
            response.write_bytes(invalid)
            assert collect().returncode != 0
            assert saved.read_bytes() == original

        for state in ("running", "interrupted"):
            response.write_text(json.dumps({**reclaimed, "state": state, "detail": ""}))
            assert collect().returncode == 7
            assert not (rec / "pilot.json").exists()
        # The fleet returns the bucket name in both the field and the job URI.
        response.write_bytes(original.replace(b"<bucket>", b"test-fleet-bucket"))
        # The submit response can be the sole surviving receipt for both a lost job and a completed one.
        for label in ("d50", "r50"):
            (rec / f"receipts/pilot_{label}/batch-receipt.json").unlink()
        result = collect()
        assert result.returncode == 0, result.stdout + result.stderr
        assert saved.read_bytes() == original
        assert {p.name for p in (rec / "reports").iterdir()} == {p.name for p in (archive / "reports").iterdir()}
        assert (rec / "pilot.json").read_bytes() == (archive / "pilot.json").read_bytes()

        def published():
            paths = [rec / "pilot.json", *sorted((rec / "reports").iterdir())]
            return {path: path.read_bytes() for path in paths}

        evidence = published()
        jobs = {label: json.loads((rec / f"receipts/pilot_{label}/status.json").read_bytes())["job_id"]
                for label in ("r500", "r50")}
        shutil.copyfile(fleet / f"{jobs['r500']}.json.gz", fleet / f"{jobs['r50']}.json.gz")
        (fleet / f"{jobs['r50']}.exit").write_text("4")
        rejected = collect()
        assert rejected.returncode == 1 and "word_readback.py" in rejected.stderr, rejected.stderr
        assert published() == evidence
        assert not list(rec.glob(".collect.*"))


def test_runner_collects_then_assembles_fresh_and_resumed_batch_sets():
    with tempfile.TemporaryDirectory(dir=REPO) as tmp:
        root = Path(tmp)
        rec = root / "word record"
        rec.mkdir()
        _pilot_record(rec)
        fleet, scratch = root / "fleet", root / "scratch"
        fleet.mkdir()
        scratch.mkdir()
        for report in (rec / "reports").glob("pilot_*.json.gz"):
            report.rename(fleet / report.name)
        # A pending-only record committed to Git has no empty reports directory.
        (rec / "reports").rmdir()
        interrupted = rec / "receipts/pilot_d50"
        (interrupted / "batch-receipt.json").rename(fleet / "pilot_d50_receipt.json")
        (interrupted / "submit.json").unlink()
        stub = root / "klt"
        stub.write_text("""#!/usr/bin/env bash
set -eu
[[ "$1" == sim ]]
shift
case "$1" in
  --job-status) printf '{"job_id":"%s","terminal":true,"state":"completed","elapsed_seconds":100}\\n' "$2";;
  --batch-set)
    [[ ! -e "$FLEET/refuse-submit" ]] || { echo "unexpected submission" >&2; exit 5; }
    echo batch >> "$FLEET/submissions"
    if [[ -e "$FLEET/hold" ]]; then
      touch "$FLEET/held"
      while [[ -e "$FLEET/hold" ]]; do sleep 0.05; done
    fi
    [[ "$2" == */request_word_grid.json && "$3" == */request_word_negctl.json ]]
    if [[ -e "$FLEET/expect-resume" ]]; then [[ "$4" == --resume ]]; else [[ "$4" == --max-in-flight ]]; fi
    while [[ "$1" != --capacity-retries ]]; do shift; done
    [[ "$2" == 4 ]]
    while [[ "$1" != -o ]]; do shift; done
    mkdir -p "$2"
    cp -R "$FLEET"/request_word_* "$2/"
    cat "$FLEET/aggregate.json";;
  */request_pilot_*.json)
    label=${1##*/request_pilot_}
    label=${label%.json}
    if [[ " $* " == *" --submit-only "* ]]; then
      [[ "$label" == d50 ]]
      while [[ "$1" != -o ]]; do shift; done
      printf '%s\\n' "$label" >> "$FLEET/launches"
      cp "$FLEET/pilot_d50_receipt.json" "$2/batch-receipt.json"
      exit 130
    fi
    while [[ "$1" != --attach ]]; do shift; done
    [[ "$2" == "job-$label" ]]
    while [[ "$1" != --report-out ]]; do shift; done
    cp "$FLEET/pilot_$label.json.gz" "$2";;
  *) exit 2;;
esac
""")
        stub.chmod(0o755)
        env = {**os.environ, "PATH": f"{root}:{os.environ['PATH']}", "PDK_ROOT": tmp,
               "TMPDIR": str(scratch), "FLEET": str(fleet), "KLT_WALL_S": ""}
        env.pop("WORK", None)

        def run(phase, expected=0):
            result = subprocess.run([HERE / "run_word_readback.sh", phase, rec], cwd=root, env=env,
                                    capture_output=True, text=True)
            assert result.returncode == expected, result.stdout + result.stderr
            assert not list(scratch.iterdir())
            return result

        locked = os.open(rec, os.O_RDONLY)
        try:
            flock(locked, LOCK_EX)
            assert "could not lock record" in run("pilot", expected=7).stderr
            assert not (fleet / "launches").exists()
        finally:
            os.close(locked)
        run("pilot", expected=7)
        receipt_path = interrupted / "batch-receipt.json"
        receipt = receipt_path.read_bytes()
        assert not (interrupted / "submit.json").exists()
        wrong = {**json.loads(receipt), "request_sha256": "0" * 64}
        receipt_path.write_text(json.dumps(wrong))
        for phase in ("pilot", "collect"):
            assert "request digest differs" in run(phase, expected=1).stderr
        receipt_path.write_bytes(receipt)
        run("pilot")
        run("collect")
        assert (fleet / "launches").read_text().splitlines() == ["d50"]
        assert not (interrupted / "submit.json").exists()
        assert json.loads((rec / "pilot.json").read_text())["campaign"]["selected"]["label"] == "d50"
        wr.cmd_grid_requests(rec)
        values = _good()
        _flip(values, "wa_t", 7)
        _grid_captures(rec, values)
        members = []
        work = rec / "work/campaign"
        # Captured from KLT 8143b8dd646c: run_sim_set forwarded --capacity-retries 4
        # to each member, then corner_receipt_identity and the launch writer emitted
        # these fields with fake transport. The request netlist paths are relative.
        client_digests = {
            "word_grid": "26d56f18c9441155a20da275f1efc9284a9662a7d0386757f07786b9046675e6",
            "negctl_word": "9ac15833b27a800bb775875cdd2317468cf73a569135fc88b66eaf93feec229a",
        }
        for stem, name in (("request_word_grid", "word_grid"), ("request_word_negctl", "negctl_word")):
            path = rec / "requests" / f"{stem}.json"
            directory = fleet / stem
            directory.mkdir()
            receipt = {"job_id": f"job-{name}", "request_sha256": client_digests[name]}
            (directory / "batch-receipt.json").write_text(json.dumps(receipt))
            report = _read_capture(rec, name)
            remote = report["environment"]["remote"]
            if name == "word_grid":
                # The replaced shard's receipt remains alongside both jobs in the final report.
                for job in ("job-interrupted", "job-replacement"):
                    (directory / f"batch-receipt-{job}.json").write_text(json.dumps({**receipt, "job_id": job}))
                report["environment"]["remote"] = {"fleet": [remote, {**remote, "job_id": "job-replacement"}]}
            (directory / "report.json").write_text(json.dumps(report))
            members.append({"request": str(path), "report": str(work / stem / "report.json")})
            (rec / "reports" / f"{name}.json.gz").unlink()
            shutil.rmtree(rec / "receipts" / name)
        (fleet / "aggregate.json").write_text(json.dumps({"requests": members}))
        for submissions, state in enumerate(("fresh", "control receipt", "shard map"), start=1):
            if state != "fresh":
                # Model a session interrupted before assembly finalized the record.
                (rec / "record.json").unlink()
                shutil.rmtree(work)
                (fleet / "expect-resume").touch()
                if state == "control receipt":
                    member = "request_word_negctl"
                    (work / member).mkdir(parents=True)
                    shutil.copyfile(fleet / member / "batch-receipt.json", work / member / "batch-receipt.json")
                else:
                    (work / "request_word_grid").mkdir(parents=True)
                    (work / "request_word_grid/batch-shards.json").write_text("{}")
            if state in ("fresh", "control receipt"):
                # Race a second grid on a fresh record, then standalone assembly on a
                # resume with enough archived evidence to finalize if the lock is missed.
                competing_phase = "grid" if state == "fresh" else "assemble"
                (fleet / "hold").touch()
                first = subprocess.Popen([HERE / "run_word_readback.sh", "grid", rec], cwd=root, env=env,
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                try:
                    deadline = time.monotonic() + 60
                    while not (fleet / "held").exists():
                        assert first.poll() is None and time.monotonic() < deadline
                        time.sleep(0.05)
                    second = subprocess.run([HERE / "run_word_readback.sh", competing_phase, rec], cwd=root, env=env,
                                            capture_output=True, text=True, timeout=60)
                    assert not (rec / "record.json").exists()
                finally:
                    (fleet / "hold").unlink()
                    output = first.communicate(timeout=120)
                    (fleet / "held").unlink(missing_ok=True)
                assert second.returncode == 7 and "could not lock record" in second.stderr, second.stderr
                assert first.returncode == 0, output
                assert (fleet / "submissions").read_text().splitlines() == ["batch"] * submissions
                assert not list(scratch.iterdir()) and not list(rec.glob(".grid.*"))
            else:
                run("grid")
            record = json.loads((rec / "record.json").read_text())
            assert record["word_readback"]["all_pass"] and record["weak_driver_negative_control"]["control_detected"]
            for name in ("word_grid", "negctl_word"):
                jobs = ["job-replacement", "job-word_grid"] if name == "word_grid" else ["job-negctl_word"]
                assert record["request_to_run"][name]["matched_job_ids"] == jobs
                assert record["request_to_run"][name]["status"] == "verified"
        def published():
            return {p: p.read_bytes() for p in rec.rglob("*") if p.is_file()
                    and p.relative_to(rec).parts[0] != "work" and p.name != "campaign.stderr"}

        evidence = published()
        control = fleet / "request_word_negctl/report.json"
        control_report = control.read_bytes()
        shutil.copyfile(fleet / "request_word_grid/report.json", control)
        (rec / "record.json").unlink()
        rejected = run("grid", expected=1)
        assert "word_readback.py" in rejected.stderr, rejected.stderr
        del evidence[rec / "record.json"]
        assert published() == evidence
        control.write_bytes(control_report)
        run("grid")

        shutil.rmtree(work)
        evidence = {p: p.read_bytes() for p in rec.rglob("*") if p.is_file()}
        (fleet / "refuse-submit").touch()
        run("grid")
        assert evidence == {p: p.read_bytes() for p in rec.rglob("*") if p.is_file()}
        (fleet / "refuse-submit").unlink()

        archived = rec / "receipts/word_grid"
        assert (archived / "batch-receipt-job-interrupted.json").is_file()
        replacement = archived / "batch-receipt-job-replacement.json"
        receipt = json.loads(replacement.read_text())
        replacement.write_text(json.dumps({**receipt, "request_sha256": "0" * 64}))
        assert "request digest differs" in _refused(wr.cmd_assemble_record, rec, "stamp")
        # A previous successful run's archived control must not fill a gap in this set.
        (rec / "record.json").unlink()
        (fleet / "expect-resume").unlink()
        (fleet / "refuse-submit").touch()
        failed = subprocess.run([HERE / "run_word_readback.sh", "grid", rec], cwd=root, env=env,
                                capture_output=True, text=True)
        assert failed.returncode == 6
        assert (rec / "reports/campaign.json").read_bytes() == evidence[rec / "reports/campaign.json"]
        (fleet / "refuse-submit").unlink()
        (fleet / "aggregate.json").write_text(json.dumps({"requests": members[:1]}))
        failed = subprocess.run([HERE / "run_word_readback.sh", "grid", rec], cwd=root, env=env,
                                capture_output=True, text=True)
        assert failed.returncode != 0 and "missing batch report for request_word_negctl" in failed.stderr
        assert (rec / "reports/campaign.json").read_bytes() == evidence[rec / "reports/campaign.json"]
        # A second grid row carrying the control's report must not become the archived grid either.
        published_reports = {name: (rec / "reports" / name).read_bytes()
                             for name in ("campaign.json", "word_grid.json.gz", "negctl_word.json.gz")}
        shutil.rmtree(work)
        (fleet / "aggregate.json").write_text(json.dumps({"requests": [
            *members, {**members[0], "report": str(work / "request_word_negctl/report.json")}]}))
        failed = subprocess.run([HERE / "run_word_readback.sh", "grid", rec], cwd=root, env=env,
                                capture_output=True, text=True)
        assert failed.returncode != 0 and "duplicate batch members for request_word_grid" in failed.stderr
        assert {name: (rec / "reports" / name).read_bytes() for name in published_reports} == published_reports
        assert not list(rec.glob(".grid.*")) and not list(scratch.iterdir())


def ws_ids(corners: dict) -> set:
    return wr.ws.requested_corner_ids(corners)


def test_unobserved_and_absent_corners_are_missing_not_failed():
    report = _report(HERE / "bench_word.cir", _good())
    corner = report["corners"][0]
    corner["measurements"] = [m for m in corner["measurements"] if m["name"] != "vdd_check"]
    [row] = wr.reduce_report(report, "grid")["corners"]
    assert row["unobserved"] and row["sampled_pins"] == 0 and not row["pass"]
    report = _report(HERE / "bench_word.cir", _good())
    corner = report["corners"][0]
    corner["measurements"] = [m for m in corner["measurements"] if m["name"] != "wb_n0_q03"]
    [row] = wr.reduce_report(report, "grid")["corners"]
    assert not row["unobserved"] and row["sampled_pins"] == 255
    assert row["stages"]["b"]["neighbors_absent"] == ["wb_n0"] and row["stages"]["b"]["neighbors_ok"] is None
    assert row["stages"]["a"]["target_absent"] is False and row["stages"]["a"]["neighbors_absent"] == []


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
