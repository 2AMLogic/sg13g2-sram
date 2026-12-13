#!/usr/bin/env python3
"""Tests for sim/array/write_signoff.py (pure Python, no simulator).

Run: python3 -I sim/array/test_write_signoff.py
"""
from __future__ import annotations

import gzip
import json
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import write_signoff as ws

REPO = HERE.parent.parent
CAMPAIGN = HERE / "records/20261213T011450Z"
REPLAY = HERE / "records/20261213T023102Z"


def test_verify_extracted_bitcell_traces_pins_and_access_resistors():
    info = ws.verify_extracted_bitcell(
        str(REPO / ws.EXTRACTED_DUT_REL),
        str(REPO / ws.LVS_BITCELL_REL),
        str(REPO / ws.PEX_RECORD_REL),
        str(REPO / ws.BITCELL_GDS_REL),
    )
    assert info["subckt"] == "sg13g2_sram_bitcell_6t"
    assert info["pins"] == ["BL", "BLB", "Q", "QB", "VDD", "VSS", "WL"]
    assert info["lvs_status"] == "match"
    assert info["pin_mapping_verified"] is True
    bl = info["bitline_trace"]["BL"]
    blb = info["bitline_trace"]["BLB"]
    assert bl["resistor"] == "RBL_t0" and abs(bl["resistance_ohm"] - 1.9828) < 1e-6
    assert bl["access_node"] == "BL__t0" and bl["access_device"] == "X$1"
    assert bl["storage_port"] == "Q"
    assert blb["resistor"] == "RBLB_t0" and abs(blb["resistance_ohm"] - 1.9828) < 1e-6
    assert blb["access_node"] == "BLB__t0" and blb["access_device"] == "X$4"
    assert blb["storage_port"] == "QB"
    assert info["extraction_identity"]["pdk_bound_spice_sha256"]


def test_verify_extracted_bitcell_rejects_broken_pin_order():
    dut_text = (REPO / ws.EXTRACTED_DUT_REL).read_text().replace(
        ".SUBCKT sg13g2_sram_bitcell_6t BL BLB Q QB VDD VSS WL",
        ".SUBCKT sg13g2_sram_bitcell_6t BL BLB Q VDD VSS WL",
    )
    with tempfile.TemporaryDirectory() as d:
        bad = Path(d) / "bad.spice"
        bad.write_text(dut_text)
        try:
            ws.verify_extracted_bitcell(
                str(bad),
                str(REPO / ws.LVS_BITCELL_REL),
                str(REPO / ws.PEX_RECORD_REL),
                str(REPO / ws.BITCELL_GDS_REL),
            )
            raise AssertionError("expected ValueError on pin mismatch")
        except ValueError:
            pass


def test_gen_pex_column_substitutes_only_xc0_with_extracted_pin_order():
    col_text = ws.gen_pex_column(str(REPO / "design/column/column.spice"))
    assert "XC0 BL0 BLB0 Q0 QB0 VDD VSS WL sg13g2_sram_bitcell_6t" in col_text
    assert "XC0 BL0 BLB0 WL VDD VSS Q0 QB0 bitcell" not in col_text
    assert "XC1 BL1 BLB1 WL VDD VSS Q1 QB1 bitcell" in col_text
    assert col_text.count("sg13g2_sram_bitcell_6t") == 1
    assert col_text.count(" bitcell") >= 255


def test_gen_pex_write_bench_preserves_xc_xd_and_probes():
    bench = ws.gen_pex_write_bench(
        str(HERE / "bench_write.cir"),
        extracted_dut_inc="./extracted_dut.spice",
        column_pex_inc="./column_pex_xc0.spice",
    )
    assert ".include ./extracted_dut.spice" in bench
    assert ".include ./column_pex_xc0.spice" in bench
    assert "Xc pre0b pre1b sel0 sel0b sel1 sel1b sae we dinc wl wlu oc obc vdd 0 column" in bench
    assert "Xd pre0b pre1b sel0 sel0b sel1 sel1b sae we dind wl wlu od obd vdd 0 column" in bench
    assert ".ic v(xc.q0)=0.9 v(xc.qb0)=0.3" in bench
    assert ".ic v(xd.q0)=0.3 v(xd.qb0)=0.9" in bench
    assert "Xt0 " not in bench


def test_align_waveform_to_crossing_and_missing_crossing_fails():
    wf = {
        "variables": [
            {"name": "time"}, {"name": "v(wl)"},
            {"name": "v(xc.bl0)"}, {"name": "v(xc.blb0)"},
            {"name": "v(xc.xc0.bl__t0)"}, {"name": "v(xc.xc0.blb__t0)"},
            {"name": "v(xc.q0)"}, {"name": "v(xc.qb0)"},
            {"name": "v(xd.bl0)"}, {"name": "v(xd.blb0)"},
            {"name": "v(xd.xc0.bl__t0)"}, {"name": "v(xd.xc0.blb__t0)"},
            {"name": "v(xd.q0)"}, {"name": "v(xd.qb0)"},
        ],
        "points": [
            [1.0e-9, 0.0, 0.2, 1.2, 0.21, 1.19, 1.2, 0.0, 1.2, 0.2, 1.19, 0.21, 0.0, 1.2],
            [1.1e-9, 1.2, 0.05, 1.12, 0.052, 1.118, 0.6, 0.6, 1.14, 0.04, 1.138, 0.042, 0.6, 0.6],
            [1.95e-9, 1.2, 0.0002, 1.199, 0.000201, 1.199, 0.0, 1.2, 1.199, 0.00018, 1.199, 0.000181, 1.2, 0.0],
        ],
    }
    meas_ok = {
        "tf_c": 1.1e-9, "tf_d": 1.1e-9,
        "fl_c": -1.199, "ff_c": -1.2, "hs_c": -1.2,
        "fl_d": 1.199, "ff_d": 1.2, "hs_d": 1.2,
        "ldrv_pin_c": 0.0002, "ldrv_acc_c": 0.000201,
        "ldrv_pin_d": 0.00018, "ldrv_acc_d": 0.000181,
        "comp_pin_c_min": 1.12, "comp_acc_c_min": 1.118,
        "comp_pin_d_min": 1.14, "comp_acc_d_min": 1.138,
    }
    res = ws.summarize_pex_waveform_corner("mos_tt/1.200V/27C", 1.2, meas_ok, wf)
    assert res["write0"]["pass"] is True and res["write1"]["pass"] is True
    assert abs(res["write0"]["driver_sample_after_crossing_ns"] - 0.85) < 1e-6
    assert abs(res["write0"]["ldrv_pin_v"] - 0.0002) < 1e-9
    assert abs(res["write0"]["ldrv_acc_v"] - 0.000201) < 1e-9
    assert abs(res["write0"]["aligned_rows"][1]["t_rel_cross_ns"]) < 1e-9
    assert abs(res["write0"]["aligned_rows"][1]["bl_acc_v"] - 0.052) < 1e-9

    meas_no_cross = dict(meas_ok, tf_c=None)
    res_fail = ws.summarize_pex_waveform_corner("mos_tt/1.200V/27C", 1.2, meas_no_cross, wf)
    assert res_fail["write0"]["pass"] is False
    assert res_fail["write0"]["missing_crossing"] is True
    assert res_fail["write0"]["driver_sample_after_crossing_ns"] is None


def test_gen_paired_trip_bench_and_reduce_with_0p5v_criterion():
    pts = [(0.0, 0.3, 0.3), (0.5e-9, 1.08, 1.08), (1.1e-9, 0.97, 0.99), (3.6e-9, 1.08, 1.08)]
    levels = [round(0.025 * k, 6) for k in range(33)]
    deck = ws.gen_paired_trip_bench("./extracted_dut.spice", pts, levels, tag="fs")
    assert "Vcomp_w0 comp_w0 0 PWL(" in deck
    assert "Vcomp_w1 comp_w1 0 PWL(" in deck
    assert "Xsw0_0 lk0 vdd q_sw0_0 qb_sw0_0 vdd 0 wl sg13g2_sram_bitcell_6t" in deck
    assert "Xlw0_0 lk0 comp_w0 q_lw0_0 qb_lw0_0 vdd 0 wl sg13g2_sram_bitcell_6t" in deck
    assert "Xsw1_0 vdd lk0 q_sw1_0 qb_sw1_0 vdd 0 wl sg13g2_sram_bitcell_6t" in deck
    assert "Xlw1_0 comp_w1 lk0 q_lw1_0 qb_lw1_0 vdd 0 wl sg13g2_sram_bitcell_6t" in deck
    assert ".ic v(q_sw0_0)=0.9 v(qb_sw0_0)=0.3" in deck
    assert ".ic v(q_sw1_0)=0.3 v(qb_sw1_0)=0.9" in deck

    # Synthetic measurements mirroring the FS grading shift:
    # sw0 flips >0.5 at k<=14 (350mV), borderline -0.26 at k=15 (375mV) (>0 flips, >0.5 fails)
    # lw0 flips >0.5 at k<=13 (325mV), fails at k=14 (+0.6)
    meas = {}
    for k in range(33):
        if k <= 14:
            meas[f"e_sw0_{k}"], meas[f"f_sw0_{k}"] = -0.96, -1.08
        elif k == 15:
            meas[f"e_sw0_{k}"], meas[f"f_sw0_{k}"] = -0.26, -1.08
        else:
            meas[f"e_sw0_{k}"], meas[f"f_sw0_{k}"] = 0.80, 1.08
        if k <= 13:
            meas[f"e_lw0_{k}"], meas[f"f_lw0_{k}"] = -0.96, -1.08
        else:
            meas[f"e_lw0_{k}"], meas[f"f_lw0_{k}"] = 0.62, 1.08
        if k <= 14:
            meas[f"e_sw1_{k}"], meas[f"f_sw1_{k}"] = 0.96, 1.08
            meas[f"e_lw1_{k}"], meas[f"f_lw1_{k}"] = 0.96, 1.08
        else:
            meas[f"e_sw1_{k}"], meas[f"f_sw1_{k}"] = -0.78, -1.08
            meas[f"e_lw1_{k}"], meas[f"f_lw1_{k}"] = -0.78, -1.08

    out = ws.reduce_paired_trip(meas, levels, ldrv_pin={"write0": 0.000107, "write1": 0.000116})
    w0 = out["write0"]
    assert w0["stiff"]["diff_0p5v"]["trip_lo_v"] == 0.35
    assert w0["stiff"]["diff_0p5v"]["trip_hi_v"] == 0.375
    assert w0["stiff"]["zero_cross"]["trip_lo_v"] == 0.375
    assert w0["loaded"]["diff_0p5v"]["trip_lo_v"] == 0.325
    assert w0["loaded"]["diff_0p5v"]["trip_hi_v"] == 0.35
    assert abs(w0["delta_margin_lo_v"] - (-0.025)) < 1e-9
    assert abs(w0["stiff"]["diff_0p5v"]["margin_lo_v"] - (0.35 - 0.000107)) < 1e-9
    assert abs(w0["loaded"]["diff_0p5v"]["margin_lo_v"] - (0.325 - 0.000107)) < 1e-9
    assert out["write1"]["delta_margin_lo_v"] == 0.0


def test_provenance_checks_independent_digests_on_every_shard():
    rep = ws.load_report(str(CAMPAIGN / "reports/write_grid.json.gz"))
    pin = ws._pdk_pin()
    pv = ws.extract_provenance(rep, pin)
    assert pv["model_sources_match_pin"] and pv["all_shards_staged_models_match"]
    assert pv["all_shards_engine_banner_match"] and not pv["all_shards_engine_binary_match"]
    assert pv["pdk_revision_comparison"]["reason"] == "worker_stamp_unavailable"

    env = rep["environment"]
    env["staged_model_inputs"][0]["source_sha256"] = "0" * 64
    last = env["remote"]["fleet"][-1]
    last["runner_model_inputs"].pop()
    last["runner_osdi_preload"][1]["sha256"] = "1" * 64
    last["worker_environment"]["simulator"].pop("version_banner")
    pv = ws.extract_provenance(rep, pin)
    assert not pv["model_sources_match_pin"] and not pv["all_shards_staged_models_match"]
    assert not pv["all_shards_engine_banner_match"] and not pv["all_shards_osdi_preload_match"]


def test_assembly_reconciles_requested_corners_and_preserves_unknowns():
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "input"
        shutil.copytree(CAMPAIGN, source)
        missing = "mos_fs/1.080V/-40C"
        duplicate = "mos_tt/1.200V/25C"
        for grid in ("access_grid", "write_grid", "negctl_write", "paired_fine_fs"):
            path = source / "reports" / f"{grid}.json.gz"
            report = ws.load_report(str(path))
            if grid in ("access_grid", "write_grid"):
                report["corners"] = [c for c in report["corners"] if c["corner_id"] != missing]
                report["corners"].append(next(c for c in report["corners"] if c["corner_id"] == duplicate))
            else:
                report["corners"][0]["measurements"] = []
            with gzip.open(path, "wt") as f:
                json.dump(report, f)
        ws.cmd_assemble_record(str(source), "test")
        record = json.loads((source / "record.json").read_text())
        for grid in ("deterministic_write_grid", "shared_preb_access_half_select"):
            out = record[grid]
            assert out["all_pass"] is False and out["passing_corner_count"] == 43
            issues = {i["corner_id"]: i["reason"] for i in out["missing_errored_or_failing"]}
            assert issues == {missing: "missing requested corner", duplicate: "duplicate corner (2 rows)"}
        control = record["weak_driver_negative_control"]
        assert control["status"] == "inconclusive" and control["detected"] is False
        assert control["write_margin_v"] is None
        assessment = record["provisional_25mv_band_assessment"]
        assert "43/45" in assessment and "unknown on the 2 mV grid" in assessment
        assert record["paired_trip_sweeps"]["corners"]["fs"]["grid_2mV_summary"]["write0"]["delta_margin_lo_v"] is None


def test_control_requires_electrical_failure_and_successful_execution():
    path = str(CAMPAIGN / "reports/negctl_write.json.gz")
    req = ws._requested_ids(CAMPAIGN / "requests/request_negctl_write.json")
    result = ws.ap.cmd_write(path, "weak driver")
    report = ws.load_report(path)
    row = report["corners"][0]
    assert ws.grade_weak_driver(report, result, req)["detected"]
    row["diagnostics"].append({"severity": "error", "code": "engine", "message": "worker error"})
    assert ws.grade_weak_driver(report, result, req)["status"] == "inconclusive"
    row["diagnostics"] = []
    assert ws.grade_weak_driver(report, result, req)["status"] == "inconclusive"
    row["status"] = report["status"] = "pass"
    for m in row["measurements"]:
        if m["name"] in ("tf_c", "tf_d"):
            m["status"] = "not_reached"
    assert ws.grade_weak_driver(report, result, req)["status"] == "inconclusive"
    report["environment"]["remote"].update(state="done", exit_code="0")
    assert ws.grade_weak_driver(report, result, req)["detected"]
    row["engine_exit_code"] = 124
    assert ws.grade_weak_driver(report, result, req)["status"] == "inconclusive"

    with tempfile.TemporaryDirectory() as tmp:
        ws.cmd_make_grid_requests(tmp)
        for name, nullable in (("negctl_write", {"tf_c", "tf_d"}), ("write_grid", set())):
            request = json.loads((Path(tmp) / "requests" / f"request_{name}.json").read_text())
            assert {m["name"] for m in request["measurements"] if m.get("on_unreached") == "null"} == nullable


def test_compare_shared_preb_with_issue43():
    ref43 = json.loads((REPO / ws.ISSUE43_WRITE_REL).read_text())
    access_res = {
        "corners": [
            {
                "corner_id": "mos_tt/1.200V/25C",
                "pass": True,
                "write1_wl_pulse_ns": 3.08,
                "write0_wl_pulse_ns": 3.08,
                "hs_q_minus_qb_during_max_write1_v": -1.012,
                "hs_q_minus_qb_after_write1_v": -1.2,
                "hs_unselected_bl_min_write1_v": -0.0025,
                "hs_unselected_bl_holds_0p6v_write1": False,
                "hs_q_minus_qb_during_max_write0_v": -1.012,
                "hs_q_minus_qb_after_write0_v": -1.2,
                "hs_unselected_bl_min_write0_v": -0.0025,
                "hs_unselected_bl_holds_0p6v_write0": False,
                "checks": {"hs_retained_write1": True, "hs_retained_write0": True},
            },
        ],
    }
    cmp = ws.compare_shared_preb_with_issue43(access_res, ref43)
    assert abs(cmp["issue_43_reference"]["half_selected_bl_min_v"] - 0.0711553) < 1e-7
    assert cmp["nominal_corner"]["corner_id"] == "mos_tt/1.200V/25C"
    assert cmp["summary"]["corners_total"] == 1
    assert cmp["summary"]["hs_retained_all_corners"] is True
    assert cmp["summary"]["corners_below_0p6v_bl_bar"] == 1


def test_committed_write_signoff_record_integrity():
    rec_dir = REPLAY
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / CAMPAIGN.name
        source.symlink_to(CAMPAIGN, target_is_directory=True)
        output = Path(tmp) / REPLAY.name
        ws.cmd_assemble_record(str(source), REPLAY.name, str(output))
        assert {p.name for p in output.iterdir()} == {p.name for p in REPLAY.iterdir()}
        for artifact in output.iterdir():
            archived = REPLAY / artifact.name
            if artifact.name in {"write_grid.json", "negctl_write.json"}:
                # These archived reductions predate trip validation and the fixed-sample wording.
                replay = json.loads(artifact.read_text())
                expected = json.loads(archived.read_text())
                assert "1.95 ns" in replay.pop("margin_definition")
                expected.pop("margin_definition")
                for corner in replay["corners"]:
                    assert corner.pop("trip_monotonic") is True, corner
                    assert corner.pop("trip_resolved") is True, corner
                assert replay == expected, artifact.name
            else:
                assert artifact.read_bytes() == archived.read_bytes(), artifact.name
    record = json.loads((rec_dir / "record.json").read_text())
    text = json.dumps(record, allow_nan=False)
    assert "Infinity" not in text and "NaN" not in text
    assert record["deterministic_write_grid"]["corner_count"] == 45
    assert record["deterministic_write_grid"]["all_pass"] is True
    assert record["deterministic_write_grid"]["provenance"]["model_sources_match_pin"] is True
    assert record["deterministic_write_grid"]["provenance"]["all_shards_staged_models_match"] is True
    assert record["deterministic_write_grid"]["provenance"]["all_shards_engine_banner_match"] is True
    assert record["weak_driver_negative_control"]["detected"] is True
    assert record["shared_preb_access_half_select"]["corner_count"] == 45
    assert record["shared_preb_access_half_select"]["all_pass"] is True
    assert record["macro_port_coverage"]["claimed"] is False
    paired = json.loads((rec_dir / "paired_trip.json").read_text())
    provenances = [record[key]["provenance"] for key in ("deterministic_write_grid", "weak_driver_negative_control",
                                                         "shared_preb_access_half_select", "extracted_xc0_waveforms")]
    provenances.extend(paired["provenance"].values())
    assert sum(p["shard_count"] for p in provenances) == 12
    for p in provenances:
        assert p["model_sources_match_pin"] and p["all_shards_staged_models_match"] and p["all_shards_osdi_preload_match"]
        assert p["all_shards_engine_banner_match"] and not p["all_shards_engine_binary_match"]
        assert p["pdk_revision_comparison"]["reason"] == "worker_stamp_unavailable"
    for pol in ("write0", "write1"):
        assert paired["corners"]["fs"]["grid_2mV_diagnostic"][pol]["continuous_delta_bounds_v"] == [-0.004, 0.0]
    for tag in ("tt", "fs"):
        for pol in ("write0", "write1"):
            csv_path = rec_dir / record["extracted_xc0_waveforms"]["corners"][tag][pol]["aligned_csv"]
            assert csv_path.exists() and csv_path.stat().st_size > 0, csv_path


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
