#!/usr/bin/env python3
"""Tests for sim/array/word_readback.py (pure Python, no simulator).

Run: python3 -I sim/array/test_word_readback.py
"""
from __future__ import annotations

import gzip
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


def _report(bench: Path, values: dict) -> dict:
    return {"status": "pass", "netlist": {"path": wr._repo_name(bench)},
            "environment": {"netlist_closure": [{"path": p, "sha256": h}
                                                 for p, h in wr.netlist_closure(bench).items()]},
            "corners": [{"corner_id": "mos_tt/1.200V/25C", "status": "pass",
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
            typical=True, alter_control=False) -> Path:
    """Run the submission writer on real decks and pair the requests with synthetic captures."""
    (tmp / "requests").mkdir()
    (tmp / "reports").mkdir()
    nominal = HERE / "bench_word.cir"
    weak = tmp / "weak.cir"
    macro = tmp / "macro_weakdrv.spice"
    text, count = wr.weaken((REPO / wr.MACRO_SPICE).read_text(), "write")
    assert count == 4
    macro.write_text(text)
    wr.negctl_bench(str(nominal), str(weak), {"macro.spice": "./macro_weakdrv.spice"})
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
        body = _report(bench, values)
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
    assert record["stimulus"]["max_step_ps"] == 50 and record["stimulus"]["analysis"]["args"] == "50p 84n 0 50p uic"


def test_record_keeps_full_grid_coverage_and_missing_results():
    with tempfile.TemporaryDirectory() as tmp:
        rec = _record(Path(tmp), typical=False)
        record = wr.cmd_assemble_record(str(rec), "stamp")
    assert record["scope"].startswith("45 requested corners (5 process x 3 supply x 3 temperature)")
    assert record["word_readback"]["passing_corner_count"] == 1
    assert len(record["word_readback"]["failing_corners"]) == 44
    assert not record["word_readback"]["all_pass"]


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
