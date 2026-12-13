#!/usr/bin/env python3
"""Tests for sim/array/array_post.py (pure Python, no simulator).

Run: python3 -I sim/array/test_array_post.py
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import array_post as ap  # noqa: E402

REPO = HERE.parent.parent


def write_meas(trip_top: int, ldrv: float = 0.05, flip_abs_ns: float = 1.08, **over) -> dict:
    """Measurement dict of the write bench: trip cells 0..trip_top flip."""
    m = {}
    for k in range(ap.N_LEVELS):
        d = -1.1 if k <= trip_top else 1.1
        m[f"d_end_{k}"], m[f"d_fin_{k}"] = d, d
    for c, sign in (("c", -1), ("d", 1)):
        m.update({f"fl_{c}": sign * 1.1, f"ff_{c}": sign * 1.2, f"ldrv_{c}": ldrv,
                  f"tf_{c}": flip_abs_ns * 1e-9, f"hs_{c}": sign * 1.2})
    m.update(over)
    return m


def test_write_margin_positive_and_worst_case():
    v = ap.verdict_write(write_meas(trip_top=12))          # trip level 0.300 V
    assert v["trip_level_v"] == 0.3
    assert all(abs(cs["margin_v"] - 0.25) < 1e-9 for cs in v["cases"].values())
    assert v["write_margin_v"] == 0.25 and v["pass"], v
    assert abs(v["cases"]["c"]["flip_time_ns"] - 0.07) < 1e-9
    # asymmetric drivers: the margin reported is the worse of the two
    m = write_meas(12, ldrv_d=0.2)
    assert abs(ap.verdict_write(m)["write_margin_v"] - 0.1) < 1e-9


def test_write_margin_guard_band():
    # Trip at 0.400 V. A margin must reach one grid step (0.025 V); a positive sub-step margin fails.
    for driven_low, expected_pass in ((0.375, True), (0.3750004, True), (0.3751, False), (0.3999996, False),
                                      (0.4, False), (0.4000004, False)):
        v = ap.verdict_write(write_meas(16, ldrv_d=driven_low))
        assert v["pass"] is expected_pass, (driven_low, v)
        assert v["cases"]["c"]["pass"] and v["cases"]["d"]["pass"] is expected_pass, v
    # A passing corner never records a zero margin.
    v = ap.verdict_write(write_meas(16, ldrv=0.38))
    assert v["write_margin_v"] == 0.02 and not v["pass"], v
    v = ap.verdict_write(write_meas(16, ldrv=0.3))
    assert v["write_margin_v"] == 0.1 and v["pass"], v

    # Every exact one-step pair passes, including the 0.350 V trip and 0.325 V driven low.
    for top in range(1, ap.N_LEVELS - 1):
        driven_low = round((top - 1) * ap.BL_STEP_V, 6)
        v = ap.verdict_write(write_meas(top, ldrv=driven_low))
        assert v["write_margin_v"] == ap.BL_STEP_V and v["pass"], v


def test_write_margin_tie_is_one_rule_on_every_grid_level():
    # Equal 24.9995 mV margins at different grid levels: half-up on the decimal inputs, same verdict and same record.
    for top, trip, low in ((2, 0.05, 0.0250005), (3, 0.075, 0.0500005), (16, 0.4, 0.3750005)):
        v = ap.verdict_write(write_meas(top, ldrv=low))
        assert v["trip_level_v"] == trip
        assert v["write_margin_v"] == 0.025 and v["pass"], (top, v)
    for top, low in ((2, 0.0250006), (3, 0.0500006), (16, 0.3750006)):
        v = ap.verdict_write(write_meas(top, ldrv=low))
        assert v["write_margin_v"] == 0.024999 and not v["pass"], (top, v)


def test_write_unresolved_trip_never_passes():
    gapped = write_meas(12)
    gapped["d_end_5"] = gapped["d_fin_5"] = 1.1            # a hole below higher passing levels
    v = ap.verdict_write(gapped)
    assert v["trip_monotonic"] is False and v["trip_resolved"] is False
    assert v["write_margin_v"] is None and v["pass"] is False and "gapped" in v["note"], v
    sat = ap.verdict_write(write_meas(ap.N_LEVELS - 1))     # every level flips: lower bound only
    assert sat["trip_saturated"] and sat["trip_resolved"] is False
    assert sat["write_margin_v"] is None and sat["pass"] is False and "lower bound" in sat["note"], sat
    ok = ap.verdict_write(write_meas(12))
    assert ok["trip_monotonic"] and ok["trip_resolved"] and ok["pass"], ok
    rep_ = {"corners": [{"corner_id": cid, "status": "ok", "measurements": [{"name": k, "value": x} for k, x in m.items()]}
                        for cid, m in (("gap", gapped), ("sat", write_meas(ap.N_LEVELS - 1)), ("ok", write_meas(12)))]}
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "w.json"
        path.write_text(json.dumps(rep_))
        out = ap.cmd_write(str(path), "t")
    assert out["failing_corners"] == ["gap", "sat"] and not out["all_pass"], out


def test_write_margin_not_positive_is_counted():
    v = ap.verdict_write(write_meas(trip_top=12, ldrv=0.32))   # driver does not reach the trip level
    assert not v["pass"] and v["write_margin_v"] < 0
    v = ap.verdict_write(write_meas(trip_top=-1))             # no cell flips even at 0 V
    assert v["trip_level_v"] is None and v["write_margin_v"] is None and not v["pass"]
    assert "not positive" in v["note"]


def test_write_missing_measurement_fails():
    m = write_meas(12)
    del m["d_end_3"]
    v = ap.verdict_write(m)
    assert not v["pass"] and "error" in v
    # a missing hold sample is never immaterial: even where d_end >= 0 (cell did not flip) the corner errors
    for name in ("d_fin_32", "d_fin_20", "d_end_32"):
        m = write_meas(12)
        del m[name]
        v = ap.verdict_write(m)
        assert not v["pass"] and "error" in v, name
    m = write_meas(12, tf_c=None)                             # driver never flips the cell
    v = ap.verdict_write(m)
    assert not v["pass"] and v["cases"]["c"]["flip_time_ns"] is None and not v["cases"]["c"]["flipped_within_pulse"]


def test_write_slower_than_pulse_fails():
    v = ap.verdict_write(write_meas(12, flip_abs_ns=2.2))
    assert not v["cases"]["c"]["flipped_within_pulse"] and not v["pass"]


def test_write_flip_window_is_the_half_open_pulse():
    for crossing_ns, delay_ns, inside in ((0.95, -0.06, False), (1.01, 0.0, True),
                                          (2.00996, 1.0, True), (2.01, 1.0, False)):
        v = ap.verdict_write(write_meas(12, flip_abs_ns=crossing_ns))
        for c in ("c", "d"):
            cs = v["cases"][c]
            assert cs["flip_time_ns"] == delay_ns, (crossing_ns, c, cs["flip_time_ns"])
            assert cs["flipped_within_pulse"] is inside and cs["pass"] is inside, (crossing_ns, c, cs)
        assert v["pass"] is inside, (crossing_ns, v)


def test_write_unusable_voltage_fails_only_its_corner():
    """NaN / overflowing driven-low voltage must fail that corner, not abort the grid (both polarities)."""
    bad = {"ldrv_c": float("nan"), "ldrv_d": float("nan")}
    for over in ({"ldrv_c": float("nan")}, {"ldrv_d": float("nan")}, {"ldrv_d": 1e303}, {"ldrv_c": 1e303}, bad):
        rep = {"corners": [
            {"corner_id": "bad", "status": "ok",
             "measurements": [{"name": k, "value": v} for k, v in write_meas(12, **over).items()]},
            {"corner_id": "good", "status": "ok",
             "measurements": [{"name": k, "value": v} for k, v in write_meas(12).items()]}]}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "w.json"
            path.write_text(json.dumps(rep))        # json.dumps writes NaN as a bare NaN token; json.load reads it back
            out = ap.cmd_write(str(path), "t")
        assert [c["corner_id"] for c in out["corners"]] == ["bad", "good"], over
        assert [c["pass"] for c in out["corners"]] == [False, True], (over, out)
        assert out["failing_corners"] == ["bad"], over


def test_write_non_finite_samples_never_pass_or_report_a_margin():
    """NaN/inf in any required sample fails the corner and withholds the aggregate margin; other corners still grade."""
    nan, inf = float("nan"), float("inf")
    probes = [{"d_end_32": nan}, {"d_fin_32": nan}, {"d_end_0": inf}, {"fl_c": -inf}, {"ff_d": inf}, {"hs_d": inf},
              {"hs_c": nan}, {"ldrv_d": nan, "fl_d": 0.0}, {"ldrv_c": nan, "fl_c": 0.0}, {"tf_c": nan}]
    for over in probes:
        rep = {"corners": [
            {"corner_id": "bad", "status": "ok",
             "measurements": [{"name": k, "value": v} for k, v in write_meas(12, **over).items()]},
            {"corner_id": "good", "status": "ok",
             "measurements": [{"name": k, "value": v} for k, v in write_meas(12).items()]}]}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "w.json"
            path.write_text(json.dumps(rep))
            out = ap.cmd_write(str(path), "t")
        bad, good = out["corners"]
        assert bad["pass"] is False and bad.get("write_margin_v") is None, (over, bad)
        assert good["pass"] is True and good["write_margin_v"] is not None, over
        assert out["failing_corners"] == ["bad"], over
        json.dumps(out, allow_nan=False)            # no NaN token anywhere in the emitted record


def test_archived_write_record_keeps_its_verdicts():
    rec = REPO / "sim/array/records/20261028T144609Z"
    archived = json.loads((rec / "write.json").read_text())
    replay = ap.cmd_write(str(rec / "reports/write.json.gz"), "grid")
    expected_ids = {
        f"{process}/{supply:.3f}V/{temp}C"
        for process in ("mos_tt", "mos_ss", "mos_ff", "mos_sf", "mos_fs")
        for supply in (1.08, 1.20, 1.32)
        for temp in (-40, 25, 125)
    }
    assert replay["corner_count"] == len(expected_ids) == 45
    assert {row["corner_id"] for row in replay["corners"]} == expected_ids
    assert [c["pass"] for c in replay["corners"]] == [c["pass"] for c in archived["corners"]]
    flips = lambda rows: [[cs["flipped_within_pulse"] for cs in c["cases"].values()] for c in rows]
    assert flips(replay["corners"]) == flips(archived["corners"])
    delays = [cs["flip_time_ns"] for c in replay["corners"] for cs in c["cases"].values()]
    assert len(delays) == 90 and 0 < min(delays) and max(delays) < ap.PULSE_NS


def access_meas(**over) -> dict:
    m = {"vdd_check": 1.2, "tclk_read1b": 44.05e-9, "tclk_read0": 28.05e-9, "tclk_write1": 4.05e-9, "tclk_write0": 20.05e-9,
         "tq_read1b": 45.2e-9, "tq_read0": 29.3e-9, "qend_read1": 1.2, "qend_read0": 0.0, "qend_read1b": 1.2,
         "tflip_write1": 5.0e-9, "tflip_write0": 21.0e-9, "twl_rise_write1": 4.5e-9, "twl_rise_write0": 20.5e-9,
         "twl_fall_write1": 7.6e-9, "twl_fall_write0": 23.6e-9,
         "cell_after_write1": 1.2, "cell_after_write0": -1.2,
         "hs_during_max_write1": -1.01, "hs_during_min_write1": -1.2, "hs_after_write1": -1.2,
         "hs_bl_min_write1": 0.05, "hs_bl1_min_write1": 0.05, "hs_blb1_min_write1": 1.14,
         "hs_during_max_write0": -1.01, "hs_during_min_write0": -1.2, "hs_after_write0": -1.2,
         "hs_bl_min_write0": 0.05, "hs_bl1_min_write0": 0.05, "hs_blb1_min_write0": 1.14}
    m.update(over)
    return m


def test_access_times():
    v = ap.verdict_access(access_meas())
    assert v["pass"], v
    assert abs(v["read1_access_ns"] - 1.15) < 1e-6 and abs(v["read0_access_ns"] - 1.25) < 1e-6
    assert abs(v["write1_flip_after_clk_ns"] - 0.95) < 1e-6 and abs(v["write1_flip_after_wl_ns"] - 0.5) < 1e-6
    assert abs(v["write1_wl_pulse_ns"] - 3.1) < 1e-6 and abs(v["write0_wl_pulse_ns"] - 3.1) < 1e-6
    assert v["hs_preloaded_bit"] == 0
    assert v["checks"]["hs_retained_write1"] is True and v["checks"]["hs_retained_write0"] is True
    assert v["hs_unselected_bl_min_write1_v"] == 0.05 and v["hs_unselected_bl_holds_0p6v_write1"] is False
    v_hi = ap.verdict_access(access_meas(hs_bl_min_write1=0.75, hs_bl1_min_write1=0.75))
    assert v_hi["hs_unselected_bl_holds_0p6v_write1"] is True


def test_access_half_select_retention_failure_fails_corner():
    v = ap.verdict_access(access_meas(hs_after_write1=1.2))
    assert not v["checks"]["hs_retained_write1"] and not v["pass"]
    v = ap.verdict_access(access_meas(hs_during_max_write0=0.05))
    assert not v["checks"]["hs_retained_write0"] and not v["pass"]
    v = ap.verdict_access(access_meas(hs_after_write0=-0.4))
    assert not v["checks"]["hs_retained_write0"] and not v["pass"]


def test_archived_access_replays_preserve_grid_and_control():
    for stamp in ("20261028T135153Z", "20261028T144609Z"):
        rec = HERE / "records" / stamp
        for run in ("access", "negctl_access"):
            saved = json.loads((rec / f"{run}.json").read_text())
            replay = ap.cmd_access(str(rec / "reports" / f"{run}.json.gz"), saved["label"])
            assert replay["corners"] == saved["corners"]


def test_declared_half_select_requires_measurements():
    legacy = ap.load_report(str(HERE / "records/20261028T144609Z/reports/access.json.gz"))
    legacy["measurements"] = ap.access_measurements()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "access.json"
        path.write_text(json.dumps(legacy))
        replay = ap.cmd_access(str(path), "grid")
    assert len(replay["failing_corners"]) == 45
    assert all(c["error"] == "missing or non-numeric measurement" for c in replay["corners"])


def test_access_failing_cases_are_counted():
    v = ap.verdict_access(access_meas(tq_read1b=None, qend_read1b=0.0))   # Q never reaches 90 %
    assert not v["pass"] and not v["checks"]["read1_valid"] and v["checks"]["read0_valid"]
    v = ap.verdict_access(access_meas(qend_read1=0.0))                    # the first read returned the wrong value
    assert not v["checks"]["read1_valid"]
    v = ap.verdict_access(access_meas(tflip_write0=None))                 # cell never flips
    assert not v["pass"] and not v["checks"]["write0_completed"]
    v = ap.verdict_access(access_meas(qend_read0=0.5))                    # Q settles mid-rail
    assert not v["checks"]["read0_valid"]
    assert not ap.verdict_access({"vdd_check": 1.2})["pass"]              # missing measurements


def test_access_non_finite_voltage_fails_the_corner_and_is_never_recorded():
    """+inf or -inf in any voltage the checks compare satisfies a `>` or `<` bar, so the corner would
    pass on a value that is not a voltage; every non-finite one fails the corner with the error shape
    and nothing non-finite reaches the record (strict JSON)."""
    error = {"error": "missing or non-numeric measurement", "checks": {}, "pass": False}
    for name in ("vdd_check", "qend_read1", "qend_read0", "qend_read1b", "cell_after_write1", "cell_after_write0",
                 "hs_during_max_write1", "hs_during_min_write1", "hs_after_write1", "hs_bl_min_write1",
                 "hs_during_max_write0", "hs_during_min_write0", "hs_after_write0", "hs_bl_min_write0"):
        for v in (float("inf"), float("-inf"), float("nan")):
            rep = {"corners": [
                {"corner_id": "bad", "status": "pass",
                 "measurements": [{"name": k, "value": x} for k, x in access_meas(**{name: v}).items()]},
                {"corner_id": "good", "status": "pass",
                 "measurements": [{"name": k, "value": x} for k, x in access_meas().items()]}]}
            with tempfile.TemporaryDirectory() as d:
                path = Path(d) / "a.json"
                path.write_text(json.dumps(rep))
                out = ap.cmd_access(str(path), "grid")
            bad, good = out["corners"]
            assert bad == {"corner_id": "bad", "klt_status": "pass", **error}, (name, v, bad)
            assert good["pass"] is True, (name, v, good)
            assert out["failing_corners"] == ["bad"] and out["all_pass"] is False, (name, v, out)
            text = json.dumps(out, allow_nan=False)
            assert "Infinity" not in text and "NaN" not in text, (name, v, text)


def test_access_timeline_is_consistent():
    # every measurement window opens before the edge it measures and the run ends after the last cycle
    assert list(ap.ACCESS_EDGES_NS) == ap.ACCESS_CYCLES
    edges = list(ap.ACCESS_EDGES_NS.values())
    assert all(b - a == ap.ACCESS_PERIOD_NS for a, b in zip(edges, edges[1:]))
    assert ap.ACCESS_T_STOP_NS == edges[-1] + ap.ACCESS_PERIOD_NS
    names = [x["name"] for x in ap.access_measurements()]
    assert len(names) == len(set(names))


def test_requests():
    grid = ap.make_request("write")
    assert len(grid["corners"]["process"]) * len(grid["corners"]["supply_v"]["vdd"]) * len(grid["corners"]["temperature_c"]) == 45
    typ = ap.make_request("access", typical=True)
    assert typ["corners"] == {"process": ["mos_tt"], "supply_v": {"vdd": [1.2]}, "temperature_c": [25]}
    names = [m["name"] for m in grid["measurements"]]
    assert len(names) == len(set(names)) and "d_fin_32" in names
    assert ap.make_request("snm")["analysis"]["kind"] == "dc"


def test_committed_benches_match_their_sources():
    text = ap.gen_access(str(REPO / "design/macro/macro.spice"))
    assert (HERE / "bench_access.cir").read_text() == text, "bench_access.cir is stale: array_post.py gen-access"
    # every measurement node the bench is read through exists in the bench
    for net in ("q0m", "clkm", "thr9", "thr5", "thr1", "wl45m", "cq", "cqb",
                "hsq", "hsqb", "hsbl1", "hsblb1", "hsd"):
        assert f" {net} " in text, net
    wb = (HERE / "bench_write.cir").read_text()
    for k in range(ap.N_LEVELS):
        assert f"Xt{k} bl{k} vdd wl vdd 0 q{k} qb{k} bitcell" in wb
        assert f"Vbl{k} bl{k} 0 DC {0.025 * k:.3f}" in wb


def test_negctl_bench_includes_resolve():
    with tempfile.TemporaryDirectory() as d:
        dst = Path(d) / "sub" / "b.cir"
        dst.parent.mkdir()
        ap.negctl_bench(str(HERE / "bench_snm.cir"), str(dst), {"column.spice": "./column_weak.spice"})
        assert ".include ./column_weak.spice" in dst.read_text()
        ap.negctl_bench(str(HERE / "bench_snm.cir"), str(dst), {})
        inc = [l for l in dst.read_text().splitlines() if l.startswith(".include")][0].split()[1]
        assert (dst.parent / inc).resolve() == (REPO / "design/column/column.spice").resolve()


def test_snm_of_ideal_curves_through_report_path():
    fin = ap._finish({"corners": [{"corner_id": "a", "pass": True}, {"corner_id": "b", "pass": False}]})
    assert fin["failing_corners"] == ["b"] and fin["any_fail"] and fin["corner_count"] == 2


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
