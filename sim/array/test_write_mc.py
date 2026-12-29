#!/usr/bin/env python3
"""Tests for sim/array/write_mc.py (pure Python, no simulator).

Run: python3 -I sim/array/test_write_mc.py
"""
from __future__ import annotations

import gzip
import json
import math
import random
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import array_post as ap  # noqa: E402
import write_mc as wm  # noqa: E402

N = wm.N_LEVELS


def meas(top_a: int, top_b: int, ldrv_c: float = 0.05, ldrv_d: float = 0.05, **over) -> dict:
    """Measurements of one paired single-column sample: write-0 flips up to top_a, write-1 up to top_b."""
    m: dict = {}
    for pol, top, sign in (("a", top_a, -1), ("b", top_b, 1)):
        for k in range(N):
            d = sign * 1.1 if k <= top else -sign * 1.1
            m[f"{pol}_end_{k}"] = m[f"{pol}_fin_{k}"] = d
    m.update(fl_c=-1.1, ff_c=-1.2, hs_c=-1.2, tf_c=1.08e-9, ldrv_c=ldrv_c)
    m.update(fl_d=1.1, ff_d=1.2, hs_d=1.2, tf_d=5.08e-9, ldrv_d=ldrv_d)
    m.update(over)
    return m


def test_margin_is_min_of_polarities_with_25mv_inclusive_lsl():
    v = wm.sample_verdict(meas(12, 8, 0.05, 0.05))      # trips 0.300 / 0.200 -> margins 0.250 / 0.150
    a, b = v["polarity"]["a"], v["polarity"]["b"]
    assert a["trip_lo_v"] == 0.3 and a["trip_hi_v"] == 0.325
    assert b["trip_lo_v"] == 0.2 and b["trip_hi_v"] == 0.225
    assert abs(a["margin_lo_v"] - 0.25) < 1e-9 and abs(b["margin_lo_v"] - 0.15) < 1e-9
    assert abs(v["margin_lo_v"] - 0.15) < 1e-9 and abs(v["margin_hi_v"] - 0.175) < 1e-9
    assert v["certain_pass"] and v["possible_pass"] and v["pass"] and not v["ambiguous"]


def test_25mv_lsl_is_inclusive_with_half_up_microvolt_rounding():
    # Exact 25 mV passes; 24.9995 mV rounds half-up to 25,000 uV and passes; 24.9994 mV fails certain_pass.
    v_exact = wm.sample_verdict(meas(12, 12, ldrv_c=0.275, ldrv_d=0.05))
    assert v_exact["margin_lo_v"] == 0.025 and v_exact["certain_pass"] and not v_exact["ambiguous"]
    v_half_up = wm.sample_verdict(meas(12, 12, ldrv_c=0.2750005, ldrv_d=0.05))
    assert v_half_up["margin_lo_v"] == 0.0249995 and v_half_up["certain_limit_v"] == 0.025
    assert v_half_up["certain_pass"]
    v_below = wm.sample_verdict(meas(12, 12, ldrv_c=0.2750006, ldrv_d=0.05))
    assert v_below["certain_limit_v"] == 0.024999 and not v_below["certain_pass"] and v_below["possible_pass"]
    assert v_below["ambiguous"]


def test_open_upper_endpoint_at_half_up_tie():
    rows = [wm.sample_verdict(meas(12, 12, ldrv_c=driven))
            for driven in (0.3000004, 0.3000005, 0.3000006)]
    assert rows[1]["margin_hi_v"] == 0.0249995
    assert [r["possible_pass"] for r in rows] == [True, False, False]
    assert [r["certain_pass"] for r in rows] == [False, False, False]
    ss = wm.sample_set({"samples": rows})
    possible = next(m for m in ss["measurements"] if m["name"] == "write_margin_possible_v")
    assert possible["samples"] == [0.025, 0.024999, 0.024999]


def test_trip_resolution_ambiguous_at_25mv_boundary():
    # trip_lo = 0.300, trip_hi = 0.325, ldrv_c = 0.290 -> margin_lo = 0.010 (< 0.025), margin_hi = 0.035 (>= 0.025)
    v = wm.sample_verdict(meas(12, 12, ldrv_c=0.290, ldrv_d=0.05))
    assert abs(v["margin_lo_v"] - 0.010) < 1e-9 and abs(v["margin_hi_v"] - 0.035) < 1e-9
    assert not v["certain_pass"] and v["possible_pass"] and v["ambiguous"]


def test_weak_driver_fails_both_certain_and_possible():
    v = wm.sample_verdict(meas(12, 12, ldrv_c=0.35, fl_c=0.9, ff_c=1.2, tf_c=None))
    assert not v["certain_pass"] and not v["possible_pass"] and not v["completes"]
    assert v["margin_lo_v"] < 0 and v["margin_hi_v"] < 0 and not v["ambiguous"]


def test_reset_crossing_after_driven_period_does_not_pass_write_check():
    # If the driven write never flipped, the inter-phase reset at 3.50 ns or trip reset at 8.10 ns crosses Q=QB.
    v0 = wm.sample_verdict(meas(12, 12, tf_c=3.51e-9, fl_c=0.9, ff_c=1.2))
    assert v0["polarity"]["a"]["flip_time_ns"] is None
    assert not v0["polarity"]["a"]["checks"]["flipped_within_pulse"] and not v0["completes"]
    v1 = wm.sample_verdict(meas(12, 12, tf_d=8.11e-9, fl_d=-0.9, ff_d=-1.2))
    assert v1["polarity"]["b"]["flip_time_ns"] is None
    assert not v1["polarity"]["b"]["checks"]["flipped_within_pulse"] and not v1["completes"]


def test_functional_failure_with_high_margin_fails_both_certain_and_possible():
    # Half-selected cell disturbed despite 250 mV margin -> must fail BOTH certain_pass and possible_pass!
    v = wm.sample_verdict(meas(12, 12, ldrv_c=0.05, ldrv_d=0.05, hs_d=-1.2))
    assert v["margin_lo_v"] == 0.25 and v["margin_hi_v"] == 0.275
    assert not v["completes"] and not v["certain_pass"] and not v["possible_pass"] and not v["ambiguous"]


def test_no_flip_at_zero_volts_and_saturated_and_gapped_are_unresolved_and_fail():
    v_none = wm.sample_verdict(meas(-1, 12))
    assert v_none["margin_lo_v"] is None and not v_none["trips_resolved"]
    assert not v_none["certain_pass"] and not v_none["possible_pass"]
    v_sat = wm.sample_verdict(meas(N - 1, N - 1))
    assert v_sat["polarity"]["a"]["saturated"] and not v_sat["trips_resolved"]
    assert v_sat["margin_lo_v"] is None and not v_sat["certain_pass"] and not v_sat["possible_pass"]
    m_gap = meas(12, 12)
    m_gap["a_end_3"] = m_gap["a_fin_3"] = 1.1
    v_gap = wm.sample_verdict(m_gap)
    assert v_gap["polarity"]["a"]["monotonic"] is False and not v_gap["trips_resolved"]
    assert v_gap["margin_lo_v"] is None and not v_gap["certain_pass"] and not v_gap["possible_pass"]


def test_missing_or_non_finite_measurement_fails():
    m = meas(12, 12)
    del m["b_end_5"]
    v = wm.sample_verdict(m)
    assert not v["certain_pass"] and not v["possible_pass"] and v["margin_lo_v"] is None
    v = wm.sample_verdict(meas(12, 12, ldrv_d=float("nan")))
    assert not v["certain_pass"] and not v["possible_pass"] and v["margin_lo_v"] is None
    v = wm.sample_verdict(meas(12, 12, tf_c=None))
    assert not v["certain_pass"] and not v["possible_pass"] and not v["polarity"]["a"]["checks"]["flipped_within_pulse"]


def test_clopper_pearson_exact_values_and_tails():
    cp10 = wm.clopper_pearson(10, 10, 0.95)
    assert abs(cp10["confidence_interval"]["low"] - 0.6915028921812394) < 1e-12
    assert cp10["confidence_interval"]["high"] == 1.0
    cp40 = wm.clopper_pearson(40, 40, 0.95)
    assert cp40["confidence_interval"]["low"] > 0.91 and cp40["ci_halfwidth"] < 0.045
    cp0 = wm.clopper_pearson(0, 20, 0.95)
    assert cp0["confidence_interval"]["low"] == 0.0
    assert abs(cp0["confidence_interval"]["high"] - (1.0 - 0.025 ** (1.0 / 20))) < 1e-12
    # Interior exact tail check: P(Binom(n, low) >= k) == 0.025 and P(Binom(n, high) <= k) == 0.025
    for k, n in ((8, 10), (57, 60), (1, 20), (25, 50)):
        cp = wm.clopper_pearson(k, n, 0.95)
        lo, hi = cp["confidence_interval"]["low"], cp["confidence_interval"]["high"]
        p_ge_k_at_lo = 1.0 - wm._binom_cdf_le(k - 1, n, lo)
        p_le_k_at_hi = wm._binom_cdf_le(k, n, hi)
        assert abs(p_ge_k_at_lo - 0.025) < 1e-10, (k, n, p_ge_k_at_lo)
        assert abs(p_le_k_at_hi - 0.025) < 1e-10, (k, n, p_le_k_at_hi)


def test_bracket_capability_encloses_all_realizations_inside_brackets():
    # Brackets spanning multiple 25 mV bins: finite upper and lower bounds
    rng = random.Random(42)
    brackets = [(round(0.300 + 0.025 * (i % 4) - 0.0002 * i, 6),
                 round(0.325 + 0.025 * (i % 4) - 0.0002 * i, 6)) for i in range(12)]
    cap = wm.bracket_capability(brackets, lsl=wm.LSL_V, confidence=0.95)
    z_lo = cap["sigma_to_spec_bracket_range"]["low"]
    z_hi = cap["sigma_to_spec_bracket_range"]["high"]
    ci_lo = cap["sigma_to_spec_confidence_interval"]["low"]
    ci_hi = cap["sigma_to_spec_confidence_interval"]["high"]
    assert z_lo is not None and z_hi is not None and ci_lo < z_lo < z_hi < ci_hi
    assert abs(cap["cpk_confidence_interval"]["low"] * 3.0 - ci_lo) < 1e-12
    assert abs(cap["cpk_confidence_interval"]["high"] * 3.0 - ci_hi) < 1e-12
    # Must strictly enclose every random continuous realization inside the brackets
    for _ in range(400):
        xs = [rng.uniform(lo, hi) for lo, hi in brackets]
        pt = wm._point_capability(xs, wm.LSL_V, wm.Z_95)
        assert z_lo - 1e-9 <= pt["sigma_to_spec"] <= z_hi + 1e-9
        assert ci_lo - 1e-9 <= pt["sigma_to_spec_confidence_interval"]["low"]
        assert pt["sigma_to_spec_confidence_interval"]["high"] <= ci_hi + 1e-9


def test_bracket_capability_overlapping_single_bin_gives_conservative_finite_lower_bound():
    # All 10 samples fall in one 25 mV bin [0.3748, 0.3998]: raw lo spread is tiny (~3 uV),
    # so bracket propagation must bound sigma_to_spec conservatively from below and mark upper unbounded.
    brackets = [(0.374800 + i * 1e-6, 0.399800 + i * 1e-6) for i in range(10)]
    cap = wm.bracket_capability(brackets, lsl=wm.LSL_V, confidence=0.95)
    assert cap["unbounded_above"] is True and cap["unbounded_below"] is False
    assert cap["sigma_to_spec_bracket_range"]["high"] is None
    assert cap["sigma_to_spec_confidence_interval"]["high"] is None
    # Worst spread puts 5 at 0.3748 and 5 at 0.3998 -> sd ~= 0.01318 -> z_min ~= (0.3873 - 0.025)/0.01318 ~= 27.5
    z_min = cap["sigma_to_spec_bracket_range"]["low"]
    assert z_min is not None and 20.0 < z_min < 35.0
    assert cap["sigma_to_spec_confidence_interval"]["low"] < z_min


def test_bracket_capability_negative_control_below_lsl():
    brackets = [(-0.100 + 0.025 * (i % 3), -0.075 + 0.025 * (i % 3)) for i in range(12)]
    cap = wm.bracket_capability(brackets, lsl=wm.LSL_V, confidence=0.95)
    assert cap["sigma_to_spec_bracket_range"]["high"] < 0
    assert cap["cpk_confidence_interval"]["high"] < 0


def test_two_overlapping_draws_propagate_unbounded_sigma_to_both_confidence_limits():
    for sign in (1, -1):
        brackets = [(min(sign * lo, sign * hi), max(sign * lo, sign * hi))
                    for lo, hi in ((0.35, 0.375), (0.36, 0.385))]
        cap = wm.bracket_capability(brackets)
        assert cap["unbounded_above"] is (sign > 0)
        assert cap["unbounded_below"] is (sign < 0)
        assert cap["confidence_unbounded_below"] and cap["confidence_unbounded_above"]
        for metric in ("cpk", "sigma_to_spec"):
            assert cap[f"{metric}_confidence_interval"] == {"low": None, "high": None}
        assert wm._worst_corner(
            [{"corner_id": "overlapping", "capability": cap}],
            lambda c: c["capability"]["cpk_confidence_interval"]["low"], capability=True,
        ) == {"corner_id": "overlapping", "value": None, "unbounded_below": True}


def test_pearson():
    assert wm.pearson([1, 2, 3, 4], [2, 4, 6, 8]) == 1.0
    assert wm.pearson([1, 2, 3, 4], [8, 6, 4, 2]) == -1.0
    assert wm.pearson([1, 1, 1], [1, 2, 3]) is None and wm.pearson([1, 2], [1, 2]) is None


def _report(path: Path, per_corner: dict[str, list[dict | None]], seed: int = 7) -> Path:
    corners = []
    n = 0
    for base_cid, samples in per_corner.items():
        proc, vdd_s, temp_s = base_cid.split("/")
        vdd = float(vdd_s.rstrip("V"))
        temp = int(temp_s.rstrip("C"))
        n = len(samples)
        for i, m in enumerate(samples):
            c = {"corner_id": f"{base_cid}/mc{i}", "process": proc, "supply_v": {"vdd": vdd},
                 "temperature_c": temp, "status": "pass" if m else "error",
                 "monte_carlo": {"sample_index": i},
                 "diagnostics": [] if m else [{"code": "timestep_too_small", "message": "aborted"}],
                 "measurements": ([{"name": k, "value": v} for k, v in m.items()] if m
                                  else [{"name": "fl_c", "value": None}, {"name": "a_end_0", "value": None}])}
            corners.append(c)
    with gzip.open(path, "wt") as f:
        json.dump({"environment": {"monte_carlo": {"n": n, "seed": seed, "vary": "mismatch"}},
                   "corners": corners}, f)
    return path


def test_report_must_match_both_the_bench_and_its_column():
    archive = HERE / "records/20261214T082911Z"
    control = archive / "negctl"
    bench = control / "bench_write_mc.cir"
    column = control / "column_weakdrv.spice"
    env = wm.load_report(archive / "reports/negctl.json.gz")["environment"]
    wm.verify_report_netlists(env, bench, column)

    # Even when the top-level bench matches, its included column can be stale.
    top, included = env["netlist_closure"]
    stale_column = {**included, "sha256": "0" * 64}
    shared_node = wm.load_report(archive / "reports/repeat.json.gz")["environment"]
    for report_env, expected_bench, expected_column in (
        ({**env, "netlist_closure": [top, stale_column]}, bench, column),
        ({**env, "netlist_closure": [top]}, bench, column),
        ({**env, "netlist_sha256": "0" * 64}, bench, column),
        (shared_node, HERE / "bench_write_mc.cir", HERE / wm.MC_COLUMN),
    ):
        try:
            wm.verify_report_netlists(report_env, expected_bench, expected_column)
        except ValueError:
            continue
        raise AssertionError("accepted a report with a different or missing netlist")


def test_same_seed_repeat_requires_two_matching_measured_draws():
    typical = "mos_tt_mismatch/1.200V/25C"
    samples = [meas(12, 12), meas(11, 12, tf_c=None)]
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        main = wm.load_report(_report(root / "main.json.gz", {typical: samples}))
        repeat = wm.load_report(_report(root / "repeat.json.gz", {typical: samples}))
        assert wm.same_seed_reproduced(main, repeat)
        assert not wm.same_seed_reproduced(main, {"corners": repeat["corners"][:1]})

        changed = wm.load_report(_report(root / "changed.json.gz", {typical: [meas(11, 12), samples[1]]}))
        assert not wm.same_seed_reproduced(main, changed)

        aborted = wm.load_report(_report(root / "aborted.json.gz", {typical: [samples[0], None]}))
        assert not wm.same_seed_reproduced(aborted, aborted)
        assert not wm.same_seed_reproduced(main, aborted)
        assert not wm.same_seed_reproduced(aborted, repeat)

        incomplete = wm.load_report(_report(root / "incomplete.json.gz", {typical: [meas(12, 12, ldrv_c=None), samples[1]]}))
        assert not wm.same_seed_reproduced(incomplete, incomplete)


def test_reduce_report_multi_corner_functional_failures_and_sample_set():
    with tempfile.TemporaryDirectory() as d:
        # Corner 1: 1 certain pass, 1 ambiguous (lo=10 mV, hi=35 mV), 1 functional fail with high margin, 1 sim error
        c1 = [
            meas(12, 12, ldrv_c=0.05, ldrv_d=0.05),                       # certain pass (250 mV)
            meas(12, 12, ldrv_c=0.290, ldrv_d=0.05),                      # ambiguous (10 mV .. 35 mV)
            meas(12, 12, ldrv_c=0.05, ldrv_d=0.05, hs_c=1.2),             # functional fail (HS flipped!) despite 250 mV
            None,                                                          # simulator error
        ]
        # Corner 2: 4 certain passes with spread across bins
        c2 = [meas(10 + (i % 3), 10 + ((i + 1) % 3), ldrv_c=0.05, ldrv_d=0.05) for i in range(4)]
        r = _report(Path(d) / "r.json.gz", {
            "mos_sf_mismatch/1.080V/-40C": c1,
            "mos_tt_mismatch/1.080V/-40C": c2,
        })
        req = wm.make_request(n=4, seed=7)
        req["corners"] = {"process": ["mos_sf_mismatch", "mos_tt_mismatch"],
                          "supply_v": {"vdd": [1.08]}, "temperature_c": [-40]}
        red = wm.reduce_report(str(r), "pvt", req)
        assert red["corner_count"] == 2 and red["sample_count"] == 8 and red["indices_complete"]
        assert red["spec_limit"]["lsl_v"] == 0.025 and red["spec_limit"]["inclusive"] is True
        g1, g2 = red["corners"]
        # Functional failure + sim error MUST fail BOTH certain and possible yield!
        assert g1["certain_pass_count"] == 1 and g1["possible_pass_count"] == 2
        assert g1["functional_fail_count"] == 1 and g1["errored_count"] == 1 and g1["ambiguous_count"] == 1
        assert g1["yield_certain"]["passes"] == 1 and g1["yield_certain"]["n"] == 4
        assert g1["yield_possible"]["passes"] == 2 and g1["yield_possible"]["n"] == 4
        assert g1["yield_certain"]["confidence_interval"]["low"] < g1["yield_possible"]["confidence_interval"]["low"]
        assert g2["certain_pass_count"] == 4 and g2["possible_pass_count"] == 4
        assert g2["capability"]["sigma_to_spec_confidence_interval"]["low"] is not None
        assert red["worst_corner_by_certain_yield_ci_low"]["corner_id"] == "mos_sf_mismatch/1.080V/-40C"

        ss = wm.sample_set(red)
        by_name = {m["name"]: m for m in ss["measurements"]}
        assert by_name["write_margin_certain_v"]["limits"] == {"min": 0.025, "exclusive_min": False}
        # In c1, 2 samples (functional fail with 250 mV + sim error) must be failed_unmeasurable, not passes!
        m_c1_cert = by_name["write_margin_certain__mos_sf_mismatch_1.080V_m40C"]
        m_c1_poss = by_name["write_margin_possible__mos_sf_mismatch_1.080V_m40C"]
        assert m_c1_cert["failed_unmeasurable"] == 2 and len(m_c1_cert["samples"]) == 2
        assert m_c1_poss["failed_unmeasurable"] == 2 and len(m_c1_poss["samples"]) == 2
        assert ss["provenance"]["seed"] == 7 and ss["provenance"]["draws_per_population"] == 4
        json.dumps(ss, allow_nan=False)


def test_reduce_rejects_incomplete_or_unexpected_request_coverage():
    with tempfile.TemporaryDirectory() as d:
        typical = "mos_tt_mismatch/1.200V/25C"
        r = _report(Path(d) / "r.json.gz", {typical: [meas(12, 12), None]})
        original = wm.load_report(r)
        req = wm.make_request(n=2, seed=7, typical=True)
        assert wm.reduce_report(str(r), "main", req)["errored_count"] == 1

        first, second = original["corners"]
        for rows, request, diagnostic in (
            ([first], req, "missing"),
            ([first, second], wm.make_request(n=2, seed=7), "missing"),
            ([first, second, second], req, "duplicate"),
            ([first, {**second, "corner_id": f"{typical}/mc2"}], req, "unexpected"),
            ([first, {**second, "monte_carlo": {"sample_index": 0}}], req, "sample index"),
            ([first, second], wm.make_request(n=3, seed=7, typical=True), "Monte Carlo n"),
        ):
            with gzip.open(r, "wt") as f:
                json.dump({**original, "corners": rows}, f)
            try:
                wm.reduce_report(str(r), "main", request)
            except ValueError as exc:
                assert diagnostic in str(exc)
            else:
                raise AssertionError(f"expected rejection for {diagnostic}")


def test_committed_bench_matches_its_source():
    source = (HERE / "../../design/column/column.spice").read_text()
    column, nodes = wm.independent_column(source)
    assert (HERE / wm.MC_COLUMN).read_text() == column
    assert (HERE / "bench_write_mc.cir").read_text() == wm.gen_bench(str(HERE / "bench_write.cir"), nodes)


def test_all_unselected_storage_nodes_are_independent_and_initialized():
    column = (HERE / wm.MC_COLUMN).read_text()
    bench = (HERE / "bench_write_mc.cir").read_text()
    cells = re.findall(r"(?m)^XU([01])\[(\d+)\] (BL\1 BLB\1 WLU VDD VSS) (\S+) (\S+) bitcell$", column)
    assert len(cells) == 254
    assert len({node for _, _, _, q, qb in cells for node in (q, qb)}) == 508
    assert ".include ./column_write_mc.spice" in bench
    for pair, row, _, q, qb in cells:
        assert (q, qb) == (f"UQ{pair}_{row}", f"UQB{pair}_{row}")
        assert f".ic v(xc.{q.lower()})=0.9 v(xc.{qb.lower()})=0.3" in bench
        assert f"S{q.lower()}r xc.{q.lower()} 0 rpre1 0 sw_arr" in bench
        assert f"S{qb.lower()}r vdd xc.{qb.lower()} rpre1 0 sw_arr" in bench


def test_paired_single_column_no_independent_xd_or_xw():
    """Regression test (AC #1): one sample uses ONE column Xc and its own Xc.XC0, never independent Xd or Xw."""
    text = (HERE / "bench_write_mc.cir").read_text()
    lines = [l for l in text.splitlines() if not l.lstrip().startswith("*")]
    col_insts = [l for l in lines if re.search(r"\bcolumn\s*$", l)]
    bitcell_insts = [l for l in lines if re.search(r"\bbitcell\s*$", l)]
    assert len(col_insts) == 1 and col_insts[0].startswith("Xc "), f"expected only Xc column, got {col_insts}"
    assert bitcell_insts == [], f"expected no standalone trip bitcell Xw, got {bitcell_insts}"
    assert not any(re.match(r"^X[dw]\b", l, re.I) for l in lines), "independent Xd or Xw must not exist"
    assert not any("xd." in l.lower() for l in lines), "must not reference independent column Xd"
    # Trip-sweep switches and reset switches must connect directly to Xc.XC0 nodes inside Xc.
    assert any("xc.bl0" in l and l.startswith("Sbl ") for l in lines)
    assert any("xc.blb0" in l and l.startswith("Sblb ") for l in lines)
    assert any("xc.q0" in l and l.startswith("Sq0 ") for l in lines)
    assert any("xc.qb0" in l and l.startswith("Sqb0 ") for l in lines)
    assert not [l for l in lines if l.lower().startswith((".end", ".control"))]


def test_request_covers_45_pvt_corners_and_stays_under_ngspice_and_fleet_limits():
    req = wm.make_request()
    assert "par(" not in json.dumps(req), "ngspice allows 99 par() calls per input file"
    assert req["options"]["timeout_s"] <= 3480 and req["backend"] == "batch"
    assert req["batch"]["capacity_wait_s"] == 600
    assert req["monte_carlo"] == {"n": wm.DEFAULT_N, "seed": wm.SEED, "vary": "mismatch"}
    c = req["corners"]
    assert set(c["process"]) == {f"{p}_mismatch" for p in ap.PROCESS}
    assert set(c["supply_v"]["vdd"]) == set(ap.SUPPLY_V)
    assert set(c["temperature_c"]) == set(ap.TEMP_C)
    assert len(c["process"]) * len(c["supply_v"]["vdd"]) * len(c["temperature_c"]) == 45
    # Typical corner is placed first so --typical repeat/negctl shares its exact RNG seeds.
    assert c["process"][0] == "mos_tt_mismatch" and c["supply_v"]["vdd"][0] == 1.2 and c["temperature_c"][0] == 25
    assert len(req["measurements"]) == len({x["name"] for x in req["measurements"]})
    names = {x["name"] for x in req["measurements"]}
    assert {f"{p}_{e}_{k}" for p in "ab" for e in ("end", "fin") for k in range(N)} <= names
    # Both driven-low measurements read Xc (never Xd)
    by = {x["name"]: x["spice"] for x in req["measurements"]}
    assert "v(xc.bl0)" in by["ldrv_c"] and "v(xc.blb0)" in by["ldrv_d"]
    assert "xd." not in json.dumps(req).lower()


def test_flip_time_probe_tolerates_a_cell_that_never_flips():
    tf = [x for x in wm.make_request(2, typical=True)["measurements"] if x["name"].startswith("tf_")]
    assert len(tf) == 2 and all(x["on_unreached"] == "null" for x in tf)
    by = {x["name"]: x["spice"] for x in tf}
    assert "v(xc.q0)=v(xc.qb0)" in by["tf_c"] and "TD=0.9n" in by["tf_c"]
    assert "v(xc.q0)=v(xc.qb0)" in by["tf_d"] and "TD=4.9n" in by["tf_d"]


def test_measurement_times_follow_the_paired_single_column_timeline():
    by = {x["name"]: x["spice"] for x in wm.make_request(2, typical=True)["measurements"]}
    assert by["fl_c"].endswith("AT=1.95n") and by["ff_c"].endswith("AT=3.4n")
    assert by["fl_d"].endswith("AT=5.95n") and by["ff_d"].endswith("AT=7.4n")
    assert by["a_end_0"].endswith("AT=9.95n")                         # 8 + 1.95
    assert by["b_end_0"].endswith(f"AT={8 + 4 * 33 + 1.95:g}n")       # first write-1 trip period
    assert by["b_fin_32"].endswith(f"AT={8 + 4 * 65 + 3.4:g}n")
    assert wm.T_STOP_NS > 8 + 4 * 65 + 3.4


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
