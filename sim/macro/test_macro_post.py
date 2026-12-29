#!/usr/bin/env python3
"""Tests for sim/macro/macro_post.py (pure Python, no simulator).

Run: python3 -I sim/macro/test_macro_post.py
"""
from __future__ import annotations

import gzip
import hashlib
import json
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import macro_post as mp  # noqa: E402

REPO = HERE.parent.parent
MACRO = str(REPO / "design/macro/macro.spice")
VDD = 1.2


def _latest_record() -> Path:
    return max(path.parent for path in (HERE / "records").glob("*/record.json"))


def test_sweep_schedule_alternates_and_opens_with_a_reference_read():
    for sweep, other in (("high", mp.HIGH_SWEEP_LOW_NS), ("low", mp.LOW_SWEEP_HIGH_NS)):
        cyc = mp.sweep_schedule(sweep)
        assert len(cyc) == 1 + 2 * len(mp.PULSE_GRID_NS)
        assert cyc[0].kind == "init" and cyc[0].value == 0 and cyc[0].high == mp.W_REF_NS
        for k, w in enumerate(mp.PULSE_GRID_NS):
            wr, rd = cyc[1 + 2 * k], cyc[2 + 2 * k]
            assert (wr.kind, rd.kind) == ("write", "read") and wr.value == rd.value == 1 - (k % 2)
            for c in (wr, rd):
                assert (c.high, c.low) == ((w, other) if sweep == "high" else (other, w))
        assert all(b.edge > a.edge + a.high for a, b in zip(cyc, cyc[1:]))
        falls, inputs, samples, end = mp.grid_times(cyc)
        assert all(round(c.edge + c.high, 6) == f for c, f in zip(cyc, falls))
        assert all(i > f + mp.EDGE_NS / 2 for f, i in zip(falls, inputs))          # inputs switch after CLK is fully low
        assert all(f + mp.EDGE_NS / 2 < s < e for f, s, e in zip(falls, samples, [c.edge for c in cyc[1:]] + [end]))
    assert mp.PULSE_GRID_NS[0] == 0.3 and mp.PULSE_GRID_NS[-1] == 3.21
    assert all(b > a for a, b in zip(mp.PULSE_GRID_NS, mp.PULSE_GRID_NS[1:]))


def test_inputs_change_only_in_the_low_phase_and_only_when_needed():
    lines = mp._input_lines(mp.sweep_schedule("high"))
    pgw = next(l for l in lines if l.startswith("Vpgw"))
    # the reference read is a read (GWEN high), the first grid cycle the first write: one switch before it
    assert "PWL(0n 1 " in pgw
    d0 = next(l for l in lines if l.startswith("Vpd0"))
    assert "PWL(0n 0 " in d0 and d0.count(" 1 ") >= 8       # D[0] rises for every write-1


def test_committed_benches_match_their_sources():
    for kind in mp.KINDS:
        text = mp.gen_bench(kind, MACRO)
        assert text == (HERE / f"bench_{kind}.cir").read_text(), f"bench_{kind}.cir is stale"
    energy = mp.gen_bench("energy", MACRO)
    assert ".include ../array/bench_access.cir" in energy and "Vdd" not in energy   # the access bench is the circuit
    assert (HERE / "../array/bench_access.cir").resolve().is_file()


def test_pulse_and_leak_benches_share_the_access_dut():
    import array_post as ap
    top = ap.macro_top_lines(MACRO)
    dut = "\n".join(ap.dut_lines(top))
    for kind in ("pulse_high", "pulse_low", "leak_zeros"):
        assert dut in mp.gen_bench(kind, MACRO)
    one1 = mp.gen_bench("leak_one1", MACRO)
    assert f".ic v(xs[0].xa0.q[{ap.ACCESS_ROW}])=0.9 v(xs[0].xa0.qb[{ap.ACCESS_ROW}])=0.3" in one1
    swapped = [l for l in one1.splitlines() if l.startswith(".ic") and l.split()[1].endswith(")=0.9")]   # Q high
    assert len(swapped) == 1 and "stored pattern: " + mp.PATTERNS["leak_one1"] in one1
    ones = mp.gen_bench("leak_ones", MACRO)
    ic = [l for l in ones.splitlines() if l.startswith(".ic")]
    assert ic and all(l.split()[1].endswith(")=0.9") and l.split()[2].endswith(")=0.3") for l in ic)
    zeros = [l for l in mp.gen_bench("leak_zeros", MACRO).splitlines() if l.startswith(".ic")]
    assert all(")=0.3" in l.split()[1] for l in zeros)


def test_requests():
    for kind in mp.KINDS:
        r = mp.make_request(kind)
        assert r["backend"] == "batch" and r["netlist"] == f"bench_{kind}.cir"
        assert r["corners"] == {"process": mp.PROCESS, "supply_v": {"vdd": mp.SUPPLY_V}, "temperature_c": mp.TEMP_C}
        assert r["batch"] == {"capacity_wait_s": 600, "max_units_per_job": 15}
        t_end = float(r["analysis"]["args"].split()[1].rstrip("n"))
        for m in r["measurements"]:
            if "spice" in m and " AT=" in m["spice"]:
                assert float(m["spice"].split("AT=")[1].rstrip("n")) < t_end
            if kind.startswith("pulse") and "WHEN" in m["spice"]:
                assert m["on_unreached"] == "null"          # an unreached edge is data, not an error
            if "energy" in m:
                assert 0 <= float(m["energy"]["from"].rstrip("n")) < float(m["energy"]["to"].rstrip("n")) <= t_end
        t = mp.make_request(kind, typical=True)
        assert t["corners"]["process"] == ["mos_tt"] and len(t["measurements"]) == len(r["measurements"])
    hi = mp.make_request("pulse_high")
    assert hi["options"]["timeout_s"] <= 3480                       # one unit's serial bound fits the fleet's 3600 s ceiling
    assert float(hi["analysis"]["args"].split()[1].rstrip("n")) > 100
    names = [m["name"] for m in hi["measurements"]]
    assert len(names) == len(set(names)) == 89
    en = mp.make_request("energy")
    assert [m["name"] for m in en["measurements"] if "energy" in m] == [f"e_{c}" for c in mp.ENERGY_PATTERN]
    assert en["measurements"][0]["name"] == "vdd_check" and len(en["measurements"]) == 38
    for kind in mp.KINDS:
        p = mp.make_request(kind, probe=True)          # the probe runs the real cards, retimed
        assert p["analysis"]["args"].endswith(" 3n 0 50p") and len(p["corners"]["process"]) == 1
        assert [m["name"] for m in p["measurements"]] == [m["name"] for m in mp.make_request(kind)["measurements"]]
        for m in p["measurements"]:
            if "spice" in m:
                assert all(float(x.rstrip("n")) < 3 for x in re.findall(r"(?:AT|TD)=(\S+)", m["spice"]))
            if "energy" in m:
                assert (m["energy"]["from"], m["energy"]["to"]) == ("0.5n", "2.5n")
    leak = mp.gen_bench("leak_one1", MACRO)
    assert "Ecenl cenlm 0 CENL 0 1" in leak and "Eact actm 0 xctl.act 0 1" in leak
    cards = {m["name"]: m["spice"] for m in mp.leak_measurements() if "spice" in m}
    assert "v(cenlm)" in cards["cenl_end"] and "v(actm)" in cards["act_end"]


def _pulse_meas(first_pass: dict, sweep: str = "high", stuck_q: bool = False, ref_ok: bool = True) -> dict:
    """Measurements of one sweep where polarity p first passes at grid index first_pass[p] (every
    width from there on works). Cells start holding 0; Q starts on the output latch's power-up value,
    which the reference read replaces when it works. stuck_q: Q never changes (a dead output)."""
    cyc = mp.sweep_schedule(sweep)
    m = {"vdd_check": VDD}
    cell, q = -1, 1
    for k, c in enumerate(cyc):
        if k == 0:                                   # the reference read of the start value
            ok = ref_ok
            q = cell if ref_ok else q
        elif c.kind == "write":
            ok = (k - 1) // 2 >= first_pass[c.value]
            cell = (1 if c.value == 1 else -1) if ok else cell
        else:
            ok = (k - 2) // 2 >= first_pass[c.value]
            q = cell if ok else q                    # a working read returns the stored value
        m[f"c{k}"] = cell * VDD
        m[f"q{k}"] = (1 if stuck_q else q) * VDD
        if c.kind != "read":
            rise = c.edge + 0.4
            m[f"wr{k}"] = rise * 1e-9 if ok else None
            m[f"wf{k}"] = (rise + min(c.high, 1.0)) * 1e-9 if ok else None
    return m


def test_pulse_minimum_is_the_smallest_width_both_polarities_pass():
    v = mp.verdict_pulse(_pulse_meas({1: 3, 0: 4}), "high")
    # polarity 1 is tested at grid indices 0, 2, 4, ...: the first passing one is 4; polarity 0 at 1, 3, 5, ...: 5
    assert v["min_pulse_write1_read1_ns"] == mp.PULSE_GRID_NS[4]
    assert v["min_pulse_write0_read0_ns"] == mp.PULSE_GRID_NS[5]
    assert v["min_pulse_ns"] == mp.PULSE_GRID_NS[5] and v["largest_failing_below_min_ns"] == mp.PULSE_GRID_NS[3]   # the widest failure
    assert v["pass_at_reference"] and v["non_monotonic_polarities"] == [] and v["at_grid_lower_end"] is False
    assert v["wl_width_at_min_ns"] == mp.PULSE_GRID_NS[5] and v["wl_rise_after_clk_at_min_ns"] == 0.4   # min(CLK, 1 ns)
    assert [r["pass"] for r in v["per_width"]] == [False] * 4 + [True] * 10
    assert all(not r["write_ok"] for r in v["per_width"][:4]) and all(not r["read_ok"] for r in v["per_width"][:4])
    lo = mp.verdict_pulse(_pulse_meas({1: 0, 0: 1}, "low"), "low")
    assert lo["min_pulse_ns"] == mp.PULSE_GRID_NS[5] and lo["largest_failing_below_min_ns"] is None   # first valid points
    assert lo["other_phase_ns"] == mp.LOW_SWEEP_HIGH_NS and lo["at_grid_lower_end"] is True


def test_low_sweep_stimulus_validity_follows_the_generated_waveform():
    for sweep in ("high", "low"):
        cyc = mp.sweep_schedule(sweep)
        inputs = mp.grid_times(cyc)[1]
        for k in range(len(mp.PULSE_GRID_NS)):
            # inputs[c - 1] is where cycle c's inputs start to switch; they must be done before CLK starts to rise
            settled = all(inputs[c - 1] + mp.EDGE_NS <= cyc[c].edge - mp.EDGE_NS / 2 + 1e-9 for c in (1 + 2 * k, 2 + 2 * k))
            assert mp.stimulus_valid(sweep, k) == settled, (sweep, k)
    assert [mp.stimulus_valid("low", k) for k in range(6)] == [False] * 4 + [True] * 2
    assert all(mp.stimulus_valid("high", k) for k in range(len(mp.PULSE_GRID_NS)))


def test_cell_differential_thresholds_are_symmetric():
    assert [mp._diff_level(v, 1.2) for v in (1.2, 0.0, -0.876, -1.2)] == [1, 0, 0, -1]
    row = {"polarity": 0, "cell_after_write_v": 0.0, "read": "verified", "write_ok": False}
    assert mp.demonstrated_failure(row, 1.2)                        # Q == QB is not a stored zero


def test_check_report_rejects_partial_wrong_and_incomplete_reports():
    def report(kind, ids, names=None):
        names = names or [m["name"] for m in mp._measurements(kind)]
        return {"environment": {"netlist_closure": [{"path": f"sim/macro/bench_{kind}.cir"}]},
                "corners": [{"corner_id": i, "measurements": [{"name": n} for n in names]} for i in ids]}
    ids = sorted(mp.expected_corner_ids())
    assert len(ids) == 45 and "mos_tt/1.080V/-40C" in ids
    assert mp.check_report(report("leak_one1", ids), "leak_one1") == []
    assert mp.check_report(report("leak_one1", ["mos_tt/1.200V/25C"]), "leak_one1", typical=True) == []
    assert "expected 45" in mp.check_report(report("leak_one1", ["mos_tt/1.200V/25C"]), "leak_one1")[0]
    assert mp.check_report(report("leak_one1", ids[1:] + ids[1:2]), "leak_one1")
    assert "did not simulate" in mp.check_report(report("leak_zeros", ids), "leak_one1")[0]
    assert "e_sb" in mp.check_report(report("leak_one1", ids, ["vdd_check"]), "leak_one1")[0]


def test_demonstrated_failure_excludes_unverified_reads_and_already_held_values():
    row = {"polarity": 0, "cell_after_write_v": -1.2, "read": "unverified", "write_ok": False}
    assert not mp.demonstrated_failure(row, 1.2)                                   # cell already held the value
    assert mp.demonstrated_failure(dict(row, read="fail"), 1.2)
    assert mp.demonstrated_failure(dict(row, cell_after_write_v=1.2), 1.2)         # cell does not hold the value


def test_clk_high_bounds_stated_in_the_spec_hold_in_the_latest_record():
    latest = _latest_record()
    corners = json.loads((latest / "pulse_high.json").read_text())["corners"]
    assert len(corners) == 45
    for c in corners:
        vdd = float(c["corner_id"].split("/")[1].rstrip("V"))
        below = [r for r in c["per_width"] if r["clk_ns"] < c["min_pulse_ns"] and mp.demonstrated_failure(r, vdd)]
        widest = max(below, key=lambda r: r["clk_ns"])
        assert round(c["min_pulse_ns"] / widest["clk_ns"], 2) == 1.73 and widest["polarity"] == 1, c["corner_id"]
        assert all(r["polarity"] == 1 for r in below), c["corner_id"]              # write-0 never demonstrably fails


def test_pulse_stuck_output_and_unflipped_cell_cannot_pass():
    for m in (_pulse_meas({1: 0, 0: 1}, stuck_q=True), _pulse_meas({1: 99, 0: 99})):
        v = mp.verdict_pulse(m, "high")
        assert v["min_pulse_ns"] is None and "no grid width verifies both polarities" in v["note"]
        assert not any(r["pass"] for r in v["per_width"])
    assert "does not complete at any grid width" in mp.verdict_pulse(_pulse_meas({1: 99, 0: 99}), "high")["note"]
    # the write works but the read never changes Q: the read must fail even though Q ends on the right level
    m = _pulse_meas({1: 2, 0: 3})
    for k in range(2, 29, 2):
        m[f"q{k}"] = m[f"q{k - 1}"]               # Q after the read equals Q before it
    v = mp.verdict_pulse(m, "high")
    assert v["min_pulse_ns"] is None and not any(r["read_ok"] for r in v["per_width"])


def test_pulse_non_monotonic_is_flagged_and_never_dropped():
    m = _pulse_meas({1: 2, 0: 3})
    g = 7                                           # a write-0 that worked at grid 3 and 5 fails at grid 7
    m[f"c{1 + 2 * g}"] = m[f"c{2 + 2 * g}"] = VDD   # the cell did not flip back ...
    m[f"q{2 + 2 * g}"] = VDD                        # ... and the read returns the stored 1
    v = mp.verdict_pulse(m, "high")
    assert v["non_monotonic_polarities"] == [1, 0]  # the next write-1 starts from the wrong state too
    assert v["min_pulse_write0_read0_ns"] == mp.PULSE_GRID_NS[9]      # the next tested width of that polarity
    assert v["min_pulse_write1_read1_ns"] == mp.PULSE_GRID_NS[10]
    assert v["min_pulse_ns"] == mp.PULSE_GRID_NS[10]


def test_pulse_widest_width_failing_is_recorded_not_raised():
    m = _pulse_meas({1: 0, 0: 0})
    k = max(i for i in range(len(mp.PULSE_GRID_NS)) if mp.sweep_schedule("high")[1 + 2 * i].value == 1)
    m[f"c{1 + 2 * k}"] = -VDD                       # polarity 1's widest write does not flip the cell
    v = mp.verdict_pulse(m, "high")
    assert v["min_pulse_ns"] is None and v["min_pulse_write1_read1_ns"] is None
    assert v["min_pulse_write0_read0_ns"] is not None
    assert "fails at the widest tested one" in v["note"], v["note"]


def test_pulse_missing_or_unreached_measurements_are_data():
    m = _pulse_meas({1: 2, 0: 3})
    for name in ("wr5", "wf5"):                     # the wordline never reached 50 % at the failing width 2
        m[name] = None
    v = mp.verdict_pulse(m, "high")
    assert v["per_width"][2]["wl_width_ns"] is None and v["per_width"][2]["wl_rise_after_clk_ns"] is None
    # an unreached card reports the next cycle's crossing: outside its own cycle it is no edge of this cycle
    m = _pulse_meas({1: 3, 0: 4})
    nxt = mp.sweep_schedule("high")
    for k in (1, 3):                                # the failing widths 0 and 1: the next write cycle's edges
        later = 1 + 2 * 4
        m[f"wr{k}"], m[f"wf{k}"] = (nxt[later].edge + 0.9) * 1e-9, (nxt[later].edge + 1.6) * 1e-9
    v = mp.verdict_pulse(m, "high")
    assert [r["wl_width_ns"] for r in v["per_width"][:3]] == [None, None, None]
    assert v["per_width"][4]["wl_width_ns"] == 0.622 and v["min_pulse_ns"] == mp.PULSE_GRID_NS[5]
    bad = dict(m, vdd_check=None)
    v = mp.verdict_pulse(bad, "high")
    assert v["error"] and v["min_pulse_ns"] is None and not v["pass_at_reference"]
    v = mp.verdict_pulse({k: x for k, x in m.items() if k != "q7"}, "high")
    assert v["error"] and v["min_pulse_ns"] is None
    v = mp.verdict_pulse(_pulse_meas({1: 2, 0: 3}, ref_ok=False), "high")
    # with the reference read failed, Q still shows its power-up value at the first working read-1
    # (grid 2), so that read cannot change Q and polarity 1 is only known to pass from grid 4
    assert v["min_pulse_ns"] == mp.PULSE_GRID_NS[4] and not v["pass_at_reference"]


def _envelope(corners: list[dict]) -> dict:
    return {"corners": corners}


def _corner(cid: str, values: dict, energy: dict | None = None) -> dict:
    meas = []
    for name, value in values.items():
        entry = {"name": name, "value": value, "status": "pass" if value is not None else "not_reached"}
        if name in (energy or {}):
            entry["energy"] = energy[name]
        meas.append(entry)
    return {"corner_id": cid, "status": "pass", "measurements": meas, "diagnostics": []}


def _leak_corner(e: float) -> dict:
    return _corner("mos_tt/1.200V/25C", {"vdd_check": VDD, "e_sb": e, "e_sb_prev": e, "clkm_end": VDD, "cenl_end": VDD,
                                         "act_end": 0.0}, {"e_sb": {"net": e, "charge": -e}})


def test_one_polaritys_wordline_pulse_does_not_qualify_the_other():
    m = _pulse_meas({1: 3, 0: 4})                   # write-1's minimum is grid 4, write-0's (the larger) grid 5
    k1 = 1 + 2 * 4                                  # the smaller polarity's own minimum has no wordline pulse
    m[f"wr{k1}"] = m[f"wf{k1}"] = None
    v = mp.verdict_pulse(m, "high")
    assert v["min_pulse_ns"] == mp.PULSE_GRID_NS[5] and v["wl_width_at_min_write0_ns"] is not None
    assert v["wl_width_at_min_write1_ns"] is None and v["wl_width_at_min_ns"] is None


def test_missing_sample_and_simulator_error_are_unmeasured_not_failures():
    m = _pulse_meas({1: 3, 0: 4})
    v = mp.verdict_pulse(dict(m, q20=None), "high")
    assert "q20" in v["error"] and v["min_pulse_ns"] is None
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "r.json"
        p.write_text(json.dumps(_envelope([dict(_corner("a", m), status="error")])))
        out = mp.cmd_pulse(str(p), "high", "grid")
    assert out["unmeasured_corners"] == ["a"] and out["corners"][0]["min_pulse_ns"] is None


def test_carried_closure_exceptions_are_kept_only_while_they_hold():
    with tempfile.TemporaryDirectory() as d:
        repo, rec, carry = Path(d), Path(d) / "rec", Path(d) / "carry"
        (rec / "reports").mkdir(parents=True)
        carry.mkdir()
        (repo / "f").write_text("tree")
        now = hashlib.sha256(b"tree").hexdigest()
        for kind in mp.KINDS:
            sha = "old" if kind == "energy" else now
            with gzip.open(rec / "reports" / f"{kind}.json.gz", "wt") as f:
                json.dump({"environment": {"netlist_closure": [{"scope": "repo", "path": "f", "sha256": sha}]}}, f)
        exc = {"report": "energy", "path": "f", "recorded_sha256": "old", "tree_sha256": now}
        (carry / "record.json").write_text(json.dumps({"closure_exceptions": [exc]}))
        assert mp.closure_exceptions(str(rec), str(carry), ["energy"], repo) == [exc]
        for carried, text in (([], "tree"), (["energy"], "changed again")):
            (repo / "f").write_text(text)
            try:
                mp.closure_exceptions(str(rec), str(carry), carried, repo)
            except ValueError as e:
                assert "energy: f" in str(e)
            else:
                raise AssertionError("unexplained mismatch accepted")


def test_leak_verdict_and_report_path():
    dur = mp.LEAK_WINDOW_NS[1] - mp.LEAK_WINDOW_NS[0]
    m = {"vdd_check": VDD, "e_sb": 8e-16, "e_sb_prev": 8e-16, "e_sb__charge": -8e-16, "clkm_end": VDD, "cenl_end": VDD, "act_end": 0.0}
    v = mp.verdict_leak(m)                           # 8e-16 J over 8 ns is 100 nW; the charge gives 100 nA
    assert abs(v["standby_current_a"] - 1e-7) < 1e-22 and abs(v["standby_power_nw"] - 100.0) < 1e-9
    assert v["in_standby_state"]
    assert not mp.verdict_leak(dict(m, cenl_end=0.0))["in_standby_state"]        # the enable latch never took CEN
    assert mp.verdict_leak(dict(m, e_sb=None))["error"]
    unsettled = mp.verdict_leak(dict(m, e_sb_prev=8.1e-16))   # 1.25 % apart: still settling
    assert "not settled" in unsettled["error"] and unsettled["standby_power_nw"] is None and unsettled["in_standby_state"]
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "r.json"
        p.write_text(json.dumps(_envelope([_corner("mos_tt/1.200V/25C", {k: m[k] for k in ("vdd_check", "e_sb", "e_sb_prev", "clkm_end", "cenl_end", "act_end")},
                                                                      {"e_sb": {"net": 8e-16, "charge": -8e-16}}),
                                           _corner("mos_ff/1.320V/125C", {"vdd_check": None})])))
        out = mp.cmd_leak(str(p), "grid")
    assert out["corner_count"] == 2 and out["unmeasured_corners"] == ["mos_ff/1.320V/125C"]
    assert out["corners"][0]["standby_power_nw"] == 100.0 and out["corners"][1]["error"]


def test_energy_subtracts_the_same_corner_and_patterns_standby_power():
    base = {"vdd_check": VDD, "e_write1": 1e-12, "e_read1": 9e-13, "e_write0": 1.1e-12, "e_read0": 8e-13,
            "e_write1b": 1.05e-12, "e_read1b": 8.5e-13,
            # the access bench's own measurements (verdict_access) for six completed accesses
            "qend_read1": VDD, "qend_read0": 0.0, "qend_read1b": VDD, "cell_after_write1": VDD, "cell_after_write0": -VDD,
            "tq_read1b": 4.66e-8, "tq_read0": 3.02e-8, "tclk_read1b": 4.4e-8, "tclk_read0": 2.8e-8,
            "tflip_write1": 6.1e-9, "tflip_write0": 2.2e-8, "twl_rise_write1": 5.3e-9, "twl_rise_write0": 2.1e-8,
            "tclk_write1": 4.05e-9, "tclk_write0": 2.0e-8}
    access = {"pass": True, "checks": {"read1_valid": True}, "read1_access_ns": 1.0, "read0_access_ns": 0.9,
              "write1_flip_after_clk_ns": 1.5, "write0_flip_after_clk_ns": 1.4}
    sb = {"zeros": 1e-5, "one1": 2e-5}               # watts; 8 ns of it is 80 / 160 fJ
    v = mp.verdict_energy(base, access, sb)
    assert v["access_pass"] and v["per_access"]["write1"]["stored_pattern_before"] == "zeros"
    assert v["per_access"]["read1"]["stored_pattern_before"] == "one1" and v["per_access"]["read0"]["stored_pattern_before"] == "zeros"
    assert abs(v["per_access"]["read0"]["access_energy_j"] - (8e-13 - 80e-15)) < 1e-25
    assert abs(v["read_energy_j"] - ((8e-13 - 80e-15 + 8.5e-13 - 160e-15) / 2)) < 1e-25
    assert abs(v["write_energy_j"] - ((1.1e-12 - 160e-15 + 1.05e-12 - 80e-15) / 2)) < 1e-25
    failed = mp.verdict_energy(base, dict(access, **{"pass": False}), sb)
    assert not failed["access_pass"] and failed["read_energy_j"] is None and failed["write_energy_j"] is None
    missing = mp.verdict_energy(base, access, {"zeros": None, "one1": 2e-5})
    assert missing["per_access"]["read0"]["access_energy_j"] is None and missing["per_access"]["read1b"]["access_energy_j"] is not None
    assert missing["read_energy_j"] is None and missing["read_energy_j_cycles_measured"] == 1     # no one-polarity mean
    assert "read_energy_j" in missing["error"] and "read0" in missing["error"]
    assert mp.verdict_energy(base, access, {"zeros": None, "one1": None})["read_energy_j"] is None
    with tempfile.TemporaryDirectory() as d:
        def leak_report(name, p):
            path = Path(d) / name
            path.write_text(json.dumps(_envelope([_leak_corner(p * 8e-9)])))
            return str(path)
        rep = Path(d) / "e.json"
        rep.write_text(json.dumps(_envelope([_corner("mos_tt/1.200V/25C", base)])))
        out = mp.cmd_energy(str(rep), leak_report("z.json", 1e-8), leak_report("o.json", 2e-8), "grid")
    assert out["corners"][0]["access_pass"] and out["corner_count"] == 1 and out["unmeasured_corners"] == []
    # a report that does request half-select monitoring is not graded as a legacy one: missing values fail
    with tempfile.TemporaryDirectory() as d:
        rep = Path(d) / "e.json"
        rep.write_text(json.dumps(_envelope([_corner("mos_tt/1.200V/25C", dict(base, hs_after_write1=-1.0))])))
        leak = Path(d) / "z.json"
        leak.write_text(json.dumps(_envelope([_leak_corner(8e-17)])))
        out = mp.cmd_energy(str(rep), str(leak), str(leak), "grid")
    assert not out["corners"][0]["access_pass"] and out["corners"][0]["read_energy_j"] is None


def test_pulse_report_path_keeps_every_corner():
    m = _pulse_meas({1: 3, 0: 4})
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "r.json"
        p.write_text(json.dumps(_envelope([_corner("a", m), _corner("b", {"vdd_check": None}), _corner("c", {k: x for k, x in m.items() if k != "q7"})])))
        out = mp.cmd_pulse(str(p), "high", "grid")
    assert out["corner_count"] == 3 and out["unmeasured_corners"] == ["b", "c"]
    assert out["corners"][0]["min_pulse_ns"] == mp.PULSE_GRID_NS[5] and out["corners"][1]["min_pulse_ns"] is None
    assert out["grid_ns"] == mp.PULSE_GRID_NS and out["other_phase_ns"] == mp.HIGH_SWEEP_LOW_NS


def test_specs_cite_the_latest_macro_record():
    latest = _latest_record().name
    for filename in ("area-pulse-power-decision.md", "sram.md"):
        spec = REPO / "spec" / filename
        stamps = set(re.findall(r"sim/macro/records/(\d{8}T\d{6}Z)\b", spec.read_text()))
        assert stamps == {latest}, f"{filename} cites {sorted(stamps)}, expected {latest}"


def test_spec_clk_low_breakdown_matches_the_latest_record():
    latest = _latest_record()
    corners = json.loads((latest / "pulse_low.json").read_text())["corners"]
    expected = mp.clk_low_breakdown(corners)
    spec = (REPO / "spec/area-pulse-power-decision.md").read_text()
    assert expected in "\n".join(line.lstrip() for line in spec.splitlines()), (
        f"Regenerate the CLK-low breakdown with macro_post.py low-breakdown {latest}:\n{expected}"
    )


def test_spec_table_matches_the_latest_record():
    spec = REPO / "spec/area-pulse-power-decision.md"
    text = spec.read_text()
    latest = _latest_record()
    assert mp.TABLE_BEGIN in text and mp.TABLE_END in text
    block = text.split(mp.TABLE_BEGIN, 1)[1].split(mp.TABLE_END, 1)[0].strip("\n")
    assert block == mp.table(str(latest)), \
        f"spec/area-pulse-power-decision.md's table is stale against {latest.name} (regenerate: macro_post.py table {latest})"


def test_spec_fall_lag_range_covers_every_corner():
    """The wordline fall lag after the CLK fall at the reference cycle, as the spec quotes it."""
    latest = _latest_record()
    refs = [c["reference"] for c in json.loads((latest / "pulse_high.json").read_text())["corners"]]
    lags = [r["wl_width_ns"] + r["wl_rise_after_clk_ns"] - r["clk_high_ns"] for r in refs]
    text = " ".join((REPO / "spec/area-pulse-power-decision.md").read_text().split())
    quoted = f"fall lags the CLK fall by {min(lags):.3f}-{max(lags):.3f} ns over the {len(lags)} corners"
    assert quoted in text, f"spec does not quote: {quoted}"


def test_latest_record_ran_the_netlists_in_the_tree():
    """A report's netlist_closure names the bytes it simulated (bench, includes, macro netlist). If
    one has changed since, the latest record's figures no longer describe this tree: re-run that kind
    (run_macro.sh --only KIND --carry <record-dir>), or, only if the change cannot move a figure,
    say why in record.json `closure_exceptions`, which names both hashes."""
    latest = _latest_record()
    record = json.loads((latest / "record.json").read_text())
    excepted = {(e["report"], e["path"], e["recorded_sha256"], e["tree_sha256"])
                for e in record.get("closure_exceptions", [])}
    stale = []
    for kind in mp.KINDS:
        with gzip.open(latest / "reports" / f"{kind}.json.gz", "rt") as f:
            closure = json.load(f)["environment"]["netlist_closure"]
        assert closure, f"{latest.name}/{kind}: empty netlist_closure"
        for item in closure:
            if item["scope"] != "repo":
                continue
            now = hashlib.sha256((REPO / item["path"]).read_bytes()).hexdigest()
            if now != item["sha256"] and (kind, item["path"], item["sha256"], now) not in excepted:
                stale.append(f"{kind}: {item['path']}")
    assert not stale, f"{latest.name} is stale against the tree: {stale}"


def test_table_lists_every_corner_and_its_gaps():
    with tempfile.TemporaryDirectory() as d:
        m = _pulse_meas({1: 3, 0: 4})
        def w(name, obj):
            Path(d, name).write_text(json.dumps(obj))
        v = dict(mp.verdict_pulse(m, "high"), corner_id="mos_tt/1.200V/25C")
        v2 = dict(mp.verdict_pulse({k: x for k, x in m.items() if k != "q7"}, "low"), corner_id="mos_ff/1.320V/125C")
        w("pulse_high.json", {"corners": [v, v2]})
        w("pulse_low.json", {"corners": [dict(v, min_pulse_ns=mp.PULSE_GRID_NS[6]), v2]})
        w("energy.json", {"corners": [{"corner_id": "mos_tt/1.200V/25C", "read_energy_j": 1e-13, "write_energy_j": 2e-13},
                                      {"corner_id": "mos_ff/1.320V/125C", "read_energy_j": None, "write_energy_j": None, "error": "missing or non-numeric measurement"}]})
        for pt in ("zeros", "one1", "ones"):
            w(f"leak_{pt}.json", {"corners": [{"corner_id": "mos_tt/1.200V/25C", "standby_power_nw": 50.0},
                                              {"corner_id": "mos_ff/1.320V/125C", "standby_power_nw": None, "error": "missing or non-numeric measurement"}]})
        out = mp.table(d)
    lines = out.splitlines()
    assert lines[0].startswith("| Corner") and len(lines) == 14            # header, rule, two corners, blank, † footnote, blank, title, six gaps
    assert lines[2] == ("| `mos_tt/1.200V/25C` | 0.746 | 0.896 | 0.746 / 0.746 | 100.0 | 200.0 | 50.00 / 50.00 / 50.00 |"), lines[2]
    assert lines[3] == "| `mos_ff/1.320V/125C` | — | — | — / — | — | — | — / — / — |", lines[3]
    assert lines[5].startswith(mp.NOT_ESTABLISHED_MARK + " CLK low minimum not established"), lines[5]
    assert mp._low_cell(0.622, None) == "0.622 †" and mp._low_cell(1.858, None) == "1.858 †" and mp._low_cell(1.858, 3.0) == "1.858"
    assert lines[7] == "Corners without a figure, with the reason:"
    assert lines[8] == "- CLK high minimum at `mos_ff/1.320V/125C` (missing or non-numeric measurement)"
    assert "- read/write energy at `mos_ff/1.320V/125C` (missing or non-numeric measurement)" in lines
    assert "- standby power, ones pattern at `mos_ff/1.320V/125C` (missing or non-numeric measurement)" in lines
    assert not any("mos_tt/1.200V/25C" in l for l in lines[8:])


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
