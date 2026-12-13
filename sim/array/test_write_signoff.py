#!/usr/bin/env python3
"""Tests for sim/array/write_signoff.py (pure Python, no simulator).

Run: python3 -I sim/array/test_write_signoff.py
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import write_signoff as ws

REPO = HERE.parent.parent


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


def test_extract_provenance_verifies_pdk_models_and_worker_build():
    pdk_json = json.loads((REPO / "sim/pdk.json").read_text())
    rep = {
        "provenance": {
            "klt_version": "0.10.3",
            "pdk": {"name": "ihp-sg13g2", "version": "fetched:0.3.0", "install": {"version": "0.3.0", "sha256": "aaa"}},
        },
        "environment": {
            "engine_version": "47",
            "models_lib_sha256": "03d50584",
            "staged_model_inputs": [
                {"name": "cornerMOSlv.lib", "kind": "library", "sha256": "111", "source_sha256": "03d50584"},
                {"name": "sg13g2_moslv_mod.lib", "kind": "dependency", "sha256": "222", "source_sha256": "333"},
            ],
            "pdk_revision_asserted": {"value": "v0.3.0", "scope": "caller-asserted"},
            "remote": {
                "fleet": [{
                    "job_id": "klt-sim-abc",
                    "runner_klt_version": "0.10.0",
                    "runner_model_inputs": [
                        {"name": "cornerMOSlv.lib", "sha256": "111"},
                        {"name": "sg13g2_moslv_mod.lib", "sha256": "222"},
                    ],
                    "runner_osdi_preload": [{"name": "psp103.osdi", "sha256": "999"}],
                    "worker_environment": {
                        "capture": "ok",
                        "simulator": {"version_banner": "** ngspice-47 **", "binary_sha256": "bbb"},
                        "pdk": {"variant": "ihp-sg13g2", "models_staged": True, "install": {"version": "0.3.0", "sha256": "ccc"}},
                        "pdk_stamp_comparison": {"basis": "staged_model_inputs", "status": "match"},
                        "engine_build_comparison": {"status": "match"},
                    },
                }],
            },
        },
        "corners": [
            {"corner_id": "mos_tt/1.200V/25C", "process": "mos_tt"},
            {"corner_id": "mos_fs/1.080V/-40C", "process": "mos_fs"},
        ],
    }
    prov = ws.extract_provenance(rep, pdk_json)
    assert prov["pdk_matches_pin"] is True
    assert prov["all_shards_staged_models_match"] is True
    assert prov["all_shards_engine_banner_match"] is True
    assert prov["sections_loaded"] == ["mos_fs", "mos_tt"]
    assert prov["job_ids"] == ["klt-sim-abc"]
    assert len(prov["staged_model_files"]) == 2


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
    rec_dir = REPO / "sim/array/records/20261213T011450Z"
    record = json.loads((rec_dir / "record.json").read_text())
    text = json.dumps(record, allow_nan=False)
    assert "Infinity" not in text and "NaN" not in text
    assert record["deterministic_write_grid"]["corner_count"] == 45
    assert record["deterministic_write_grid"]["all_pass"] is True
    assert record["deterministic_write_grid"]["provenance"]["pdk_matches_pin"] is True
    assert record["deterministic_write_grid"]["provenance"]["all_shards_staged_models_match"] is True
    assert record["deterministic_write_grid"]["provenance"]["all_shards_engine_banner_match"] is True
    assert record["weak_driver_negative_control"]["detected"] is True
    assert record["shared_preb_access_half_select"]["corner_count"] == 45
    assert record["shared_preb_access_half_select"]["all_pass"] is True
    assert record["macro_port_coverage"]["claimed"] is False
    for tag in ("tt", "fs"):
        for pol in ("write0", "write1"):
            csv_path = rec_dir / record["extracted_xc0_waveforms"]["corners"][tag][pol]["aligned_csv"]
            assert csv_path.exists() and csv_path.stat().st_size > 0, csv_path


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
