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
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import word_readback as wr

REPO = HERE.parent.parent
ARCHIVED_WRITE = HERE / "records/20261213T011450Z/reports/write_grid.json.gz"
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
        location = ({"scope": "repo", "path": path.relative_to(REPO).as_posix()}
                    if path.is_relative_to(REPO) else {"scope": "external", "path": None})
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
        record = wr.cmd_assemble_record(str(rec), "stamp")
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


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
