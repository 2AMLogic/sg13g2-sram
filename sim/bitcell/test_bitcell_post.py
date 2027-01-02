#!/usr/bin/env python3
"""Tests for bitcell SNM, write-margin extraction and pilot cost accounting.

Run: python3 sim/bitcell/test_bitcell_post.py
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bitcell_post  # noqa: E402  (puts sim/lib/common on sys.path)
import post_common  # noqa: E402
import run_write_pilot  # noqa: E402


def step_vtc(vm: float, w: float, n: int = 201):
    """Near-ideal inverter on [0, 1]: 1 below vm, 0 above, linear across 2w."""
    pts = []
    for i in range(n):
        x = i / (n - 1)
        y = 1.0 if x <= vm - w else 0.0 if x >= vm + w else (vm + w - x) / (2 * w)
        pts.append((x, y))
    return pts


NOT_MEASURED = object()
ABSENT = object()


def write_report(path: Path, tflip, top: int | None = 3) -> None:
    """One-corner klt report: BL levels 0..top flip (d < 0 at both samples), the rest do not.
    tflip: seconds, ABSENT (klt status "absent": ran, no Q = QB crossing) or NOT_MEASURED
    (no tflip_0 entry, as in reports from before the probe existed)."""
    ms = []
    for k in range(bitcell_post.N_LEVELS):
        d = -0.5 if top is not None and k <= top else 0.5
        ms += [{"name": f"d_end_{k}", "value": d}, {"name": f"d_fin_{k}", "value": d}]
    if tflip is ABSENT:
        ms.append({"name": "tflip_0", "value": None, "status": "absent"})
    elif tflip is not NOT_MEASURED:
        ms.append({"name": "tflip_0", "value": tflip, "status": "pass"})
    path.write_text(json.dumps({"corners": [{"corner_id": "c", "status": "pass", "measurements": ms}]}))


def test_flip_time(tmp: Path) -> None:
    check = bitcell_post.flip_time_check
    assert check(0.2e-9, 1.0) == "within_pulse"
    assert check(None, 1.0) == "never_flips"
    assert check(1.2e-9, 1.0) == "after_pulse_end"  # flips, but only after the wordline fell
    assert check(0.6e-9, 0.5) == "after_pulse_end"
    rep = tmp / "r.json"
    # probe measured a crossing
    write_report(rep, 0.2e-9)
    c = bitcell_post.cmd_write(str(rep), "t")["corners"][0]
    assert c["write_margin_v"] == 0.075 and c["flip_time_check"] == "within_pulse" and c["flip_time_s"] == 0.2e-9, c
    # probe ran and saw no crossing, and the end/retention samples agree: no flip at any level
    write_report(rep, ABSENT, top=None)
    c = bitcell_post.cmd_write(str(rep), "t")["corners"][0]
    assert c["write_margin_v"] is None and c["flips"] == "0" * bitcell_post.N_LEVELS, c
    assert c["flip_time_check"] == "never_flips" and c["flip_time_s"] is None, c
    # replay of a report that has no probe: the cell flips, the timing was never measured
    write_report(rep, NOT_MEASURED)
    c = bitcell_post.cmd_write(str(rep), "t")["corners"][0]
    assert c["write_margin_v"] == 0.075 and c["flips"][0] == "1", c
    assert c["flip_time_check"] == "not_measured" and c["flip_time_s"] is None, c


def test_request_flags_probe_optional() -> None:
    """A cell that never crosses must grade `absent`, not error the corner: klt errors a
    value-less measurement unless it is optional. Only the timing probe may be optional."""
    here = Path(__file__).resolve().parent
    req = json.load(open(here / "request_write.json"))
    opt = {m["name"] for m in req["measurements"] if m.get("optional")}
    assert opt == {"tflip_0"}, opt


def test_sweep_request(tmp: Path) -> None:
    here = Path(__file__).resolve().parent
    cell = tmp / "cell.spice"
    cell.write_text("* cell\n")
    # 2.2 ns: t_end = 2.5n equals the base retention time; chained replaces would rewrite it again
    for pw, t_end, t_fin, stop in ((0.5, "0.8n", "2n", "2.5n"), (1.0, "1.3n", "2.5n", "3n"), (2.0, "2.3n", "3.5n", "4n"),
                                   (2.2, "2.5n", "3.7n", "4.2n")):
        out = tmp / f"pw{pw}"
        bitcell_post.cmd_sweep_request(str(here / "request_write.json"), str(here / "bench_write.cir"), str(out), pw, str(cell))
        req = json.load(open(out / "request.json"))
        by = {m["name"]: m["spice"] for m in req["measurements"]}
        assert f"AT={t_end}" in by["d_end_5"] and f"AT={t_fin}" in by["d_fin_5"], (by["d_end_5"], by["d_fin_5"])
        assert f"AT={t_fin}" not in by["d_end_5"] or t_end == t_fin
        assert req["analysis"]["args"] == f"5p {stop}", req["analysis"]
        assert "tflip_0" in by and req["corners"] == bitcell_post.SWEEP_CORNERS
        bench = (out / "bench_write.cir").read_text()
        assert f".param pw={pw:g}n" in bench and ".include ./cell.spice" in bench
        assert (out / "cell.spice").exists()
    # the 1 ns sweep point reproduces the 45-corner request's sampling
    base = json.load(open(here / "request_write.json"))
    one = json.load(open(tmp / "pw1.0" / "request.json"))
    assert base["measurements"] == one["measurements"] and base["analysis"] == one["analysis"]


def test_write_decision_is_absolute(tmp: Path) -> None:
    write_report(tmp / "d.json", 0.2e-9, 3)
    for pw, want in ((0.5, "(0.8n) and at 2n"), (1.0, "(1.3n) and at 2.5n"), (2.0, "(2.3n) and at 3.5n")):
        d = bitcell_post.cmd_write(str(tmp / "d.json"), "t", pw)["decision"]
        assert d == f"flipped iff Q<QB at end of pulse {want}", d


def test_write_sweep(tmp: Path) -> None:
    for ns, tf, top in ((0.5, ABSENT, None), (1.0, 0.2e-9, 3)):
        write_report(tmp / f"w{ns}.json", tf, top)
        (tmp / f"w{ns}.out").write_text(json.dumps(bitcell_post.cmd_write(str(tmp / f"w{ns}.json"), "t", ns)))
    s = bitcell_post.cmd_write_sweep("s", [(1.0, str(tmp / "w1.0.out")), (0.5, str(tmp / "w0.5.out"))])
    assert s["pulse_widths_ns"] == [0.5, 1.0]
    bp = s["corners"][0]["by_pulse"]
    assert bp["0.5n"]["flip_time_check"] == "never_flips" and bp["1n"]["flip_time_check"] == "within_pulse"


def main() -> int:
    ideal = step_vtc(0.5, 0.005)
    sq = post_common.signed_snm(ideal, ideal)[0]
    assert sq is not None and abs(sq - 0.5) < 0.02, sq  # two 0.5 x 0.5 eyes
    # the vertical-gap method of snm_extract.py over-reads the square
    import snm_extract
    vgap = min(snm_extract.snm(ideal, ideal))
    assert vgap > sq, (vgap, sq)
    # a gain < 1 inverter pair is monostable: no eyes, caller falls back
    flat = [(i / 100, 1.0 - 0.2 * (i / 100) - 0.4) for i in range(101)]
    assert post_common.signed_snm(flat, flat)[0] < 0
    # a weaker, skewed pair (switch point 0.4 / 0.6) shrinks the smaller eye
    skew = post_common.square_snm(step_vtc(0.4, 0.005), step_vtc(0.6, 0.005))
    assert skew is not None and skew < sq, skew
    with tempfile.TemporaryDirectory() as d:
        test_flip_time(Path(d))
        test_request_flags_probe_optional()
        test_sweep_request(Path(d))
        test_write_decision_is_absolute(Path(d))
        test_write_sweep(Path(d))
    test_search_margin()
    test_pilot_cost()
    print("ok")
    return 0


def test_search_margin():
    # klt returns the midpoint, but both endpoint outcomes also matter when
    # no threshold lies in [0, 0.8] V. A solver failure must stop the pilot.
    search = {"name": "write_margin_v", "value": 0.403125, "status": "pass",
              "search": {"lo": 0.4, "hi": 0.40625, "converged": True}}
    endpoint = {"name": "zero_score", "value": -1.2, "status": "pass"}
    corner = {"corner_id": "typical", "measurements": [search, endpoint],
              "status": "pass", "diagnostics": []}
    assert bitcell_post.searched_margin(corner) == 0.403125
    search.update(value=None, status="error", search={"converged": False})
    corner.update(status="error", diagnostics=[
        {"code": "measurement", "severity": "error", "message": "[search_bracket_invalid] same endpoints"}
    ])
    assert bitcell_post.searched_margin(corner) == 0.8
    endpoint["value"] = 0
    assert bitcell_post.searched_margin(corner) is None
    corner["diagnostics"][0]["message"] = "[search_probe_failed] missing vector"
    try:
        bitcell_post.searched_margin(corner)
    except ValueError:
        pass
    else:
        raise AssertionError("solver failure treated as a physical margin")


def test_pilot_cost():
    mc = {"n": 2, "vary": "mismatch", "seed": 42}
    point = {"process": "mos_tt_mismatch", "temperature_c": 27, "supply_v": {"vdd": 1.2}}
    corners = [
        {**point, "corner_id": f"mos_tt_mismatch/1.200V/27C/mc{i}", "status": "pass",
         "monte_carlo": {"sample_index": i}, "runtime_s": 3.6, "diagnostics": [],
         "measurements": [{"name": f"d_{instant}_{k}", "value": -1 if k < i else 1}
                          for instant in ("end", "fin") for k in range(33)]}
        for i in range(2)
    ]
    jobs = [{"job_id": str(i), "runner_klt_version": "0.9.2",
             "client_submitted_at": f"2026-11-20T12:00:0{i}Z",
             "client_collected_at": f"2026-11-20T12:00:1{i}Z"} for i in range(2)]
    report = {"corners": corners, "environment": {"remote": {"fleet": jobs},
              "monte_carlo": {**mc, "family_mismatch": [{"family": "mosfet", "active": True}]}}}
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "report.json"
        run_write_pilot.write(path, report)
        cost, sample_set = run_write_pilot.sample_cost(path, {"monte_carlo": mc}, "sweep")
        assert cost["wall_s"] == 11
        assert cost["unit_hours_per_sample"] == 0.001
        assert cost["unit_count"] == 2
        row = sample_set["measurements"][0]
        assert row["samples"] == [0.0] and row["failed_unmeasurable"] == 1
        assert row["limits"] == {"min": 0.0, "exclusive_min": True}


if __name__ == "__main__":
    raise SystemExit(main())
