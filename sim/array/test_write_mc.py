#!/usr/bin/env python3
"""Tests for sim/array/write_mc.py (pure Python, no simulator).

Run: python3 -I sim/array/test_write_mc.py
"""
from __future__ import annotations

import gzip
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import write_mc as wm  # noqa: E402

N = wm.N_LEVELS


def meas(top_a: int, top_b: int, ldrv_c: float = 0.05, ldrv_d: float = 0.05, **over) -> dict:
    """Measurements of one sample: write-0 trip cells flip up to top_a, write-1 up to top_b."""
    m = {}
    for pol, top, sign in (("a", top_a, -1), ("b", top_b, 1)):
        for k in range(N):
            d = sign * 1.1 if k <= top else -sign * 1.1
            m[f"{pol}_end_{k}"] = m[f"{pol}_fin_{k}"] = d
    for c, sign in (("c", -1), ("d", 1)):
        m.update({f"fl_{c}": sign * 1.1, f"ff_{c}": sign * 1.2, f"hs_{c}": sign * 1.2, f"tf_{c}": 1.08e-9})
    m["ldrv_c"], m["ldrv_d"] = ldrv_c, ldrv_d
    m.update(over)
    return m


def test_margin_is_min_of_polarities_on_the_lower_trip_end():
    v = wm.sample_verdict(meas(12, 8, 0.05, 0.05))      # trips 0.300 / 0.200
    a, b = v["polarity"]["a"], v["polarity"]["b"]
    assert a["trip_lo_v"] == 0.3 and b["trip_lo_v"] == 0.2
    assert abs(a["margin_lo_v"] - 0.25) < 1e-9 and abs(b["margin_lo_v"] - 0.15) < 1e-9
    assert abs(v["margin_lo_v"] - 0.15) < 1e-9 and v["pass"] and not v["ambiguous"]
    assert abs(v["margin_hi_v"] - 0.175) < 1e-9          # the bracket is carried, one 25 mV step wide


def test_trip_resolution_makes_a_sample_ambiguous_not_a_pass():
    v = wm.sample_verdict(meas(12, 12, ldrv_c=0.3, ldrv_d=0.0))   # write-0: lower end 0.0 V, upper end 0.025 V
    assert abs(v["margin_lo_v"]) < 1e-9 and not v["pass"] and v["ambiguous"]


def test_weak_driver_fails_both_ways():
    v = wm.sample_verdict(meas(12, 12, ldrv_c=0.35))
    assert not v["pass"] and v["margin_lo_v"] < 0 and not v["ambiguous"]


def test_no_flip_at_zero_volts_is_unmeasurable_and_fails():
    v = wm.sample_verdict(meas(-1, 12))
    assert v["margin_lo_v"] is None and not v["pass"]
    assert wm.sample_set({"samples": [v]})["measurements"][0]["failed_unmeasurable"] == 1


def test_saturated_trip_has_no_upper_end():
    v = wm.sample_verdict(meas(N - 1, N - 1))
    assert v["polarity"]["a"]["saturated"] and v["margin_hi_v"] is None and v["pass"]


def test_non_monotonic_trip_is_flagged():
    m = meas(12, 12)
    m["a_end_3"] = m["a_fin_3"] = 1.1
    assert wm.sample_verdict(m)["polarity"]["a"]["monotonic"] is False


def test_missing_or_non_finite_measurement_fails():
    m = meas(12, 12)
    del m["b_end_5"]
    v = wm.sample_verdict(m)
    assert not v["pass"] and v["margin_lo_v"] is None
    v = wm.sample_verdict(meas(12, 12, ldrv_d=float("nan")))
    assert not v["pass"] and v["margin_lo_v"] is None
    v = wm.sample_verdict(meas(12, 12, tf_c=None))          # driver never flips the cell
    assert not v["pass"] and not v["polarity"]["a"]["checks"]["flipped_within_pulse"]


def test_pearson():
    assert wm.pearson([1, 2, 3, 4], [2, 4, 6, 8]) == 1.0
    assert wm.pearson([1, 2, 3, 4], [8, 6, 4, 2]) == -1.0
    assert wm.pearson([1, 1, 1], [1, 2, 3]) is None and wm.pearson([1, 2], [1, 2]) is None


def _report(path: Path, samples: list[dict | None], seed: int = 7) -> Path:
    corners = []
    for i, m in enumerate(samples):
        c = {"corner_id": f"mos_tt_mismatch/1.200V/27C/mc{i}", "status": "pass" if m else "error",
             "monte_carlo": {"sample_index": i}, "diagnostics": [],
             "measurements": [{"name": k, "value": v} for k, v in (m or {}).items()]}
        corners.append(c)
    with gzip.open(path, "wt") as f:
        json.dump({"environment": {"monte_carlo": {"n": len(samples), "seed": seed, "vary": "mismatch"}},
                   "corners": corners}, f)
    return path


def test_reduce_report_and_sample_set():
    with tempfile.TemporaryDirectory() as d:
        r = _report(Path(d) / "r.json.gz", [meas(12, 12), meas(12, 10, ldrv_d=0.2), None, meas(12, 12, ldrv_c=0.4)])
        red = wm.reduce_report(str(r), "t")
        assert red["sample_count"] == 4 and red["indices_complete"]
        assert red["pass_count"] == 2 and red["fail_count"] == 2
        assert red["samples"][2]["error"] and not red["samples"][2]["pass"]     # an errored sample is a failure, not dropped
        assert red["monte_carlo"]["seed"] == 7 and red["trip_resolution_v"] == 0.025
        ss = wm.sample_set(red)
        wmv = ss["measurements"][0]
        assert wmv["name"] == "write_margin_v" and wmv["failed_unmeasurable"] == 1 and len(wmv["samples"]) == 3
        assert wmv["limits"] == {"min": 0.0, "exclusive_min": True}
        json.dumps(ss, allow_nan=False)


def test_committed_bench_matches_its_source():
    assert (HERE / "bench_write_mc.cir").read_text() == wm.gen_bench(str(HERE / "bench_write.cir"))


def test_bench_has_one_trip_cell_and_the_deterministic_column():
    text = (HERE / "bench_write_mc.cir").read_text()
    assert text.count(" qb bitcell") == 1 and "Xc " in text and "Xd " in text
    assert "bench_write.cir" in text and text.count("\nXw ") == 1
    assert not [l for l in text.splitlines() if l.lower().startswith((".end", ".control"))]


def test_request_stays_under_the_ngspice_and_fleet_limits():
    req = wm.make_request(10)
    assert "par(" not in json.dumps(req), "ngspice allows 99 par() calls per input file"
    assert req["options"]["timeout_s"] <= 3480 and req["backend"] == "batch"
    assert req["batch"]["capacity_wait_s"] == 600
    assert req["monte_carlo"] == {"n": 10, "seed": wm.SEED, "vary": "mismatch"}
    assert req["corners"]["process"] == ["mos_tt_mismatch"] and req["corners"]["supply_v"] == {"vdd": [1.2]}
    assert len(req["measurements"]) == len({x["name"] for x in req["measurements"]})
    names = {x["name"] for x in req["measurements"]}
    assert {f"{p}_{e}_{k}" for p in "ab" for e in ("end", "fin") for k in range(N)} <= names


def test_flip_time_probe_tolerates_a_cell_that_never_flips():
    tf = [x for x in wm.make_request(2)["measurements"] if x["name"].startswith("tf_")]
    assert len(tf) == 2 and all(x["on_unreached"] == "null" for x in tf)


def test_measurement_times_follow_the_bench_timeline():
    by = {x["name"]: x["spice"] for x in wm.make_request(2)["measurements"]}
    assert by["a_end_0"].endswith("AT=5.95n")                      # 4 + 1.95
    assert by["b_end_0"].endswith(f"AT={4 + 4 * 33 + 1.95:g}n")      # first write-1 period
    assert by["b_fin_32"].endswith(f"AT={4 + 4 * 65 + 3.4:g}n")
    assert wm.T_STOP_NS > 4 + 4 * 65 + 3.4


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok   {name}")
            except Exception as e:  # noqa: BLE001
                fails += 1
                print(f"FAIL {name}: {e!r}")
    raise SystemExit(1 if fails else 0)
