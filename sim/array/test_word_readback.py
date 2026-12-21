#!/usr/bin/env python3
"""Tests for sim/array/word_readback.py (pure Python, no simulator).

Run: python3 -I sim/array/test_word_readback.py
"""
from __future__ import annotations

import gzip
import json
import re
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


def _record(tmp: Path, grid_closure: dict | None = None) -> Path:
    """A record directory with synthetic reports for the committed bench."""
    files = wr.netlist_closure(HERE / "bench_word.cir")
    (tmp / "requests").mkdir()
    (tmp / "reports").mkdir()
    for request, report in (("request_word_grid", "word_grid"), ("request_word_negctl", "negctl_word")):
        path = tmp / "requests" / f"{request}.json"
        path.write_text(json.dumps(wr.make_request(typical=True)))
        wr.submission_path(path).write_text(json.dumps({"commit": "submitted-commit", "files": files}))
        ran = grid_closure if grid_closure is not None and report == "word_grid" else files
        body = {"status": "pass",
                "environment": {"netlist_closure": [{"path": p, "sha256": h} for p, h in ran.items()]},
                "corners": [{"corner_id": "mos_tt/1.200V/25C", "status": "pass",
                             "measurements": [{"name": n, "value": v} for n, v in _good().items()]}]}
        with gzip.open(tmp / "reports" / f"{report}.json.gz", "wt") as f:
            json.dump(body, f)
    return tmp


def test_record_takes_revision_from_the_submission():
    files = wr.netlist_closure(HERE / "bench_word.cir")
    real = wr._committed_sha256
    wr._committed_sha256 = lambda commit, path: files[path] if commit == "submitted-commit" else None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            record = wr.cmd_assemble_record(str(_record(Path(tmp))), "stamp")
    finally:
        wr._committed_sha256 = real
    assert record["schematic_revision"]["commit"] == "submitted-commit"
    assert record["schematic_revision"]["macro_spice_sha256"] == files[wr.MACRO_SPICE]
    assert record["word_readback"]["all_pass"]


def test_report_of_another_netlist_is_refused():
    with gzip.open(ARCHIVED_WRITE, "rt") as f:
        closure = {e["path"]: e["sha256"] for e in json.load(f)["environment"]["netlist_closure"]}
    with tempfile.TemporaryDirectory() as tmp:
        rec = _record(Path(tmp), grid_closure=closure)
        message = _refused(wr.cmd_assemble_record, str(rec), "stamp")
        assert "design/column/column.spice" in message and not (rec / "record.json").exists()


def test_submitted_files_must_match_the_submitted_revision():
    files = wr.netlist_closure(HERE / "bench_word.cir")
    files[wr.MACRO_SPICE] = "0" * 64
    assert "macro.spice" in _refused(wr.schematic_revision, {"commit": "HEAD", "files": files})


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
