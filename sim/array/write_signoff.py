#!/usr/bin/env python3
"""Deterministic SRAM write signoff evidence generator and reducer (#358)."""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "lib" / "common"))

import array_post as ap
from post_common import OSDI, base_request, flip_within, load_report
from post_common import meas as _meas

EXTRACTED_SUBCKT = "sg13g2_sram_bitcell_6t"
EXTRACTED_PINS = ["BL", "BLB", "Q", "QB", "VDD", "VSS", "WL"]
SCHEMATIC_PINS = ["BL", "BLB", "WL", "VDD", "VSS", "Q", "QB"]
EXTRACTED_DUT_REL = "sim/bitcell/records/20261120T230551Z/measure/extracted-dut.spice"
EXTRACTED_RAW_REL = "sim/bitcell/records/20261120T230551Z/extract-parasitic-pdk.spice"
PEX_RECORD_REL = "sim/bitcell/records/20261120T230551Z/record.json"
LVS_BITCELL_REL = "layout/reports/lvs-bitcell.json"
BITCELL_GDS_REL = "layout/bitcell/sg13g2_sram_bitcell_6t.gds"
ISSUE43_WRITE_REL = "sim/column/records/20261027T211740Z/write.json"
ARCHIVED_ARRAY_WRITE_REL = "sim/array/records/20261028T144609Z/reports/write.json.gz"

PEX_CORNERS = [
    {"tag": "tt", "process": "mos_tt", "supply_v": 1.2, "temperature_c": 27, "corner_id": "mos_tt/1.200V/27C"},
    {"tag": "fs", "process": "mos_fs", "supply_v": 1.08, "temperature_c": -40, "corner_id": "mos_fs/1.080V/-40C"},
]

DIFF_BAR_V = 0.5
PRIMARY_LEVELS = [round(ap.BL_STEP_V * k, 6) for k in range(ap.N_LEVELS)]
FINE_STEP_V = 0.002


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _join_continuations(text: str) -> list[str]:
    out: list[str] = []
    for line in text.splitlines():
        if line.startswith("+") and out:
            out[-1] += " " + line[1:].strip()
        else:
            out.append(line)
    return out


def _num(v) -> bool:
    return ap._num(v)


def _delta(a, b, digits=6):
    return round(a - b, digits) if _num(a) and _num(b) else None


def _pdk_pin(repo: Path = REPO) -> dict:
    return json.loads((repo / "sim/pdk.json").read_text())


def verify_extracted_bitcell(dut_path: str, lvs_path: str, pex_record_path: str, gds_path: str) -> dict:
    dut_p, lvs_p, rec_p, gds_p = Path(dut_path), Path(lvs_path), Path(pex_record_path), Path(gds_path)
    lines = _join_continuations(dut_p.read_text())
    subckt_line = next((l for l in lines if l.upper().startswith(f".SUBCKT {EXTRACTED_SUBCKT.upper()} ")), None)
    if not subckt_line:
        raise ValueError(f"subckt {EXTRACTED_SUBCKT} not found in {dut_path}")
    tokens = subckt_line.split()
    pins = tokens[2:]
    if pins != EXTRACTED_PINS:
        raise ValueError(f"pin order mismatch: got {pins}, expected {EXTRACTED_PINS}")

    lvs = json.loads(lvs_p.read_text())
    if lvs.get("status") != "match":
        raise ValueError(f"LVS status is {lvs.get('status')!r}, expected 'match'")
    lvs_pins = {row["layout"]: row["reference"] for row in lvs.get("net_correspondence", []) if row.get("pin")}
    if sorted(lvs_pins) != sorted(EXTRACTED_PINS) or any(k != v for k, v in lvs_pins.items()):
        raise ValueError(f"LVS pin correspondence mismatch: {lvs_pins}")

    start = lines.index(subckt_line)
    end = next(i for i in range(start + 1, len(lines)) if lines[i].upper().startswith(".ENDS"))
    body = lines[start + 1 : end]

    resistors: list[tuple[str, str, str, float]] = []
    capacitors: list[tuple[str, str, str, float]] = []
    fets: list[tuple[str, str, str, str, str, str]] = []
    for line in body:
        t = line.split()
        if not t or t[0].startswith("*"):
            continue
        head = t[0].upper()
        if head.startswith("R") and len(t) >= 4:
            resistors.append((t[0], t[1], t[2], float(t[3])))
        elif head.startswith("C") and len(t) >= 4:
            capacitors.append((t[0], t[1], t[2], float(t[3])))
        elif head.startswith("X") and len(t) >= 6:
            fets.append((t[0], t[1], t[2], t[3], t[4], t[5]))

    def trace_bitline(pin: str, expected_storage: str) -> dict:
        r_hits = [r for r in resistors if pin in (r[1], r[2])]
        if len(r_hits) != 1:
            raise ValueError(f"expected 1 series resistor on {pin}, got {r_hits}")
        rname, n1, n2, rval = r_hits[0]
        acc_node = n1 if n2 == pin else n2
        c_hits = [c for c in capacitors if pin in (c[1], c[2])]
        c_ff = round(sum(c[3] for c in c_hits) * 1e15, 6)
        dev_hits = [f for f in fets if acc_node in (f[1], f[3]) and f[2] == "WL" and f[5] == "sg13_lv_nmos"]
        if len(dev_hits) != 1:
            raise ValueError(f"expected 1 WL-gated access NMOS on {acc_node}, got {dev_hits}")
        dname, sd1, gate, sd2, bulk, model = dev_hits[0]
        other_sd = sd1 if sd2 == acc_node else sd2
        q_r = [r for r in resistors if other_sd in (r[1], r[2])]
        if len(q_r) != 1:
            raise ValueError(f"expected 1 storage-side resistor on {other_sd}, got {q_r}")
        qr_name, qn1, qn2, qr_val = q_r[0]
        storage_port = qn1 if qn2 == other_sd else qn2
        if storage_port != expected_storage:
            raise ValueError(f"{pin} access device connects to {storage_port}, expected {expected_storage}")
        return {
            "pin": pin,
            "resistor": rname,
            "resistance_ohm": rval,
            "pin_c_to_vsubs_ff": c_ff,
            "access_node": acc_node,
            "access_device": dname,
            "access_device_model": model,
            "gate_net": gate,
            "bulk_node": bulk,
            "storage_internal_node": other_sd,
            "storage_resistor": qr_name,
            "storage_resistance_ohm": qr_val,
            "storage_port": storage_port,
        }

    pex_rec = json.loads(rec_p.read_text())
    return {
        "subckt": EXTRACTED_SUBCKT,
        "pins": pins,
        "schematic_pin_order": SCHEMATIC_PINS,
        "column_xc0_mapping": {
            "BL": "BL0", "BLB": "BLB0", "Q": "Q0", "QB": "QB0", "VDD": "VDD", "VSS": "VSS", "WL": "WL",
        },
        "lvs_status": lvs["status"],
        "lvs_counts": lvs["counts"],
        "lvs_report": LVS_BITCELL_REL,
        "pin_mapping_verified": True,
        "bitline_trace": {
            "BL": trace_bitline("BL", "Q"),
            "BLB": trace_bitline("BLB", "QB"),
        },
        "extraction_identity": {
            "layout_gds": BITCELL_GDS_REL,
            "layout_gds_sha256": _sha256(gds_p),
            "staged_dut_spice": EXTRACTED_DUT_REL,
            "staged_dut_spice_sha256": _sha256(dut_p),
            "pex_record": PEX_RECORD_REL,
            "pex_record_stamp": pex_rec.get("stamp"),
            "klt_pin": (pex_rec.get("tool") or {}).get("klt_pin"),
            "deck": (pex_rec.get("tool") or {}).get("deck"),
            "pdk_bound_spice_sha256": (pex_rec.get("extraction_digests") or {}).get("pdk_bound_spice_sha256"),
            "pdk_free_spice_sha256": (pex_rec.get("extraction_digests") or {}).get("pdk_free_spice_sha256"),
            "parasitic_settings": (pex_rec.get("tool") or {}).get("parasitic_settings"),
        },
        "parasitic_coverage": {
            "scope": "cell-local RC of selected 6T bitcell XC0 only; unselected 127 cells, half-selected XC1, precharge, column mux, sense amp, write driver and column/wordline interconnects remain schematic-level",
            "parasitics_per_net": pex_rec.get("parasitics_per_net"),
            "not_included": [
                "column bit-line distributed wire RC",
                "wordline distributed wire RC",
                "lateral same-layer coupling (--critical-net not used)",
                "macro periphery, control fan-out, and external pin routing PEX (#107, #108, #30)",
            ],
        },
    }


def gen_pex_column(column_spice_path: str) -> str:
    text = Path(column_spice_path).read_text()
    old = "XC0 BL0 BLB0 WL VDD VSS Q0 QB0 bitcell"
    new = f"XC0 BL0 BLB0 Q0 QB0 VDD VSS WL {EXTRACTED_SUBCKT}"
    count = text.count(old)
    if count != 1:
        raise ValueError(f"expected 1 occurrence of '{old}' in {column_spice_path}, found {count}")
    return text.replace(old, new, 1)


def gen_pex_write_bench(bench_write_path: str, extracted_dut_inc: str, column_pex_inc: str) -> str:
    lines = Path(bench_write_path).read_text().splitlines()
    cut = next(i for i, l in enumerate(lines) if l.startswith("* trip-level cells:"))
    head = lines[:cut]
    out = [
        "* Extracted-XC0 write-waveform bench (variant of sim/array/bench_write.cir; circuit body for `klt sim`).",
        "* Selected cell XC0 in Xc (write-0) and Xd (write-1) uses PDK-parasitic sg13g2_sram_bitcell_6t;",
        "* column driver, mux, precharge, half-selected XC1 and 127 unselected cells remain schematic.",
    ]
    replaced = False
    for line in head:
        if line.startswith("*"):
            continue
        if line.startswith(".include "):
            out.append(f".include {extracted_dut_inc}")
            out.append(f".include {column_pex_inc}")
            replaced = True
        else:
            out.append(line)
    if not replaced:
        raise ValueError(f"no .include line found in {bench_write_path}")
    return "\n".join(out) + "\n"


def pex_waveform_measurements() -> list[dict]:
    m = []
    for c, x, low_bl, low_acc, comp_bl, comp_acc in (
        ("c", "xc", "bl0", "xc0.bl__t0", "blb0", "xc0.blb__t0"),
        ("d", "xd", "blb0", "xc0.blb__t0", "bl0", "xc0.bl__t0"),
    ):
        m += [
            _meas(f"fl_{c}", f"v({x}.q0)-v({x}.qb0)", f"{ap.T_END_NS}n"),
            _meas(f"ff_{c}", f"v({x}.q0)-v({x}.qb0)", f"{ap.T_FINAL_NS}n"),
            _meas(f"hs_{c}", f"v({x}.q1)-v({x}.qb1)", f"{ap.T_FINAL_NS}n"),
            {"name": f"ldrv_pin_{c}", "unit": "V", "spice": f".meas tran ldrv_pin_{c} FIND v({x}.{low_bl}) AT={ap.T_END_NS}n"},
            {"name": f"ldrv_acc_{c}", "unit": "V", "spice": f".meas tran ldrv_acc_{c} FIND v({x}.{low_acc}) AT={ap.T_END_NS}n"},
            {"name": f"comp_pin_{c}_end", "unit": "V", "spice": f".meas tran comp_pin_{c}_end FIND v({x}.{comp_bl}) AT={ap.T_END_NS}n"},
            {"name": f"comp_acc_{c}_end", "unit": "V", "spice": f".meas tran comp_acc_{c}_end FIND v({x}.{comp_acc}) AT={ap.T_END_NS}n"},
            {"name": f"comp_pin_{c}_min", "unit": "V", "spice": f".meas tran comp_pin_{c}_min MIN v({x}.{comp_bl}) FROM=1.0n TO=2.04n"},
            {"name": f"comp_acc_{c}_min", "unit": "V", "spice": f".meas tran comp_acc_{c}_min MIN v({x}.{comp_acc}) FROM=1.0n TO=2.04n"},
            {"name": f"tf_{c}", "unit": "s", "on_unreached": "null",
             "spice": f".meas tran tf_{c} WHEN v({x}.q0)=v({x}.qb0) CROSS=1 TD=0.9n"},
        ]
    return m


def _stage_options(pdk_rev: str) -> dict:
    return {"stage_model_inputs": True, "pdk_revision": pdk_rev}


def make_pex_waveform_request(netlist: str, pdk_rev: str) -> dict:
    units = [
        {"process": c["process"], "temperature_c": c["temperature_c"], "supply_v": {"vdd": c["supply_v"]}}
        for c in PEX_CORNERS
    ]
    req = base_request(
        {"units": units},
        netlist,
        {"kind": "tran", "args": "5p 3.6n 0 5p"},
        pex_waveform_measurements(),
        timeout_s=600,
        waveforms=True,
        keep_artifacts=True,
        waveform_vectors=[
            "v(wl)",
            "v(xc.bl0)", "v(xc.blb0)", "v(xc.xc0.bl__t0)", "v(xc.xc0.blb__t0)", "v(xc.q0)", "v(xc.qb0)",
            "v(xd.bl0)", "v(xd.blb0)", "v(xd.xc0.bl__t0)", "v(xd.xc0.blb__t0)", "v(xd.q0)", "v(xd.qb0)",
        ],
        **_stage_options(pdk_rev),
    )
    req["batch"] = {"capacity_wait_s": 600}
    return req


def _interp_at(times: list[float], vals: list[float], t: float) -> float | None:
    if not times or t < times[0] or t > times[-1]:
        return None
    lo, hi = 0, len(times) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if times[mid] <= t:
            lo = mid
        else:
            hi = mid
    t0, t1 = times[lo], times[hi]
    if t1 == t0:
        return vals[lo]
    return vals[lo] + (vals[hi] - vals[lo]) * (t - t0) / (t1 - t0)


def summarize_pex_waveform_corner(corner_id: str, vdd_v: float, meas: dict, wf: dict) -> dict:
    names = [v["name"].lower() for v in wf["variables"]]
    idx = {n: i for i, n in enumerate(names)}
    pts = []
    for r in wf["points"]:
        if not pts or r[0] > pts[-1][0]:
            pts.append(r)
    times = [r[0] for r in pts]

    def col(name: str) -> list[float]:
        return [r[idx[name.lower()]] for r in pts]

    wl = col("v(wl)")
    out: dict = {"corner_id": corner_id, "vdd_v": vdd_v}
    for pol_name, c, x, written, low_side, comp_side in (
        ("write0", "c", "xc", 0, "bl", "blb"),
        ("write1", "d", "xd", 1, "blb", "bl"),
    ):
        w = -1 if written == 0 else 1
        tf = meas.get(f"tf_{c}")
        missing_crossing = not _num(tf)
        within, delay_ns = (False, None) if missing_crossing else flip_within(tf, ap.T_WL_RISE_NS, ap.PULSE_NS)
        t_cross_s = None if missing_crossing else float(tf)
        t_cross_ns = None if t_cross_s is None else round(t_cross_s * 1e9, 6)
        sample_rel_ns = None if t_cross_s is None else round(ap.T_END_NS - t_cross_s * 1e9, 6)

        bl_pin = col(f"v({x}.bl0)")
        blb_pin = col(f"v({x}.blb0)")
        bl_acc = col(f"v({x}.xc0.bl__t0)")
        blb_acc = col(f"v({x}.xc0.blb__t0)")
        q_v = col(f"v({x}.q0)")
        qb_v = col(f"v({x}.qb0)")
        q_diff = [a - b for a, b in zip(q_v, qb_v)]

        low_pin_vec = bl_pin if low_side == "bl" else blb_pin
        low_acc_vec = bl_acc if low_side == "bl" else blb_acc
        comp_pin_vec = blb_pin if comp_side == "blb" else bl_pin
        comp_acc_vec = blb_acc if comp_side == "blb" else bl_acc

        aligned_rows = []
        for i, t in enumerate(times):
            aligned_rows.append({
                "time_ns": round(t * 1e9, 6),
                "t_rel_cross_ns": None if t_cross_s is None else round((t - t_cross_s) * 1e9, 6),
                "wl_v": wl[i],
                "bl_pin_v": bl_pin[i],
                "blb_pin_v": blb_pin[i],
                "bl_acc_v": bl_acc[i],
                "blb_acc_v": blb_acc[i],
                "q_v": q_v[i],
                "qb_v": qb_v[i],
                "q_minus_qb_v": q_diff[i],
            })

        at_cross = None
        if t_cross_s is not None:
            at_cross = {
                "t_cross_ns": t_cross_ns,
                "wl_v": _interp_at(times, wl, t_cross_s),
                "bl_pin_v": _interp_at(times, bl_pin, t_cross_s),
                "blb_pin_v": _interp_at(times, blb_pin, t_cross_s),
                "bl_acc_v": _interp_at(times, bl_acc, t_cross_s),
                "blb_acc_v": _interp_at(times, blb_acc, t_cross_s),
                "low_pin_v": _interp_at(times, low_pin_vec, t_cross_s),
                "low_acc_v": _interp_at(times, low_acc_vec, t_cross_s),
                "comp_pin_v": _interp_at(times, comp_pin_vec, t_cross_s),
                "comp_acc_v": _interp_at(times, comp_acc_vec, t_cross_s),
            }
            at_cross["low_ir_drop_v"] = _delta(at_cross["low_acc_v"], at_cross["low_pin_v"], 9)
            at_cross["comp_ir_drop_v"] = _delta(at_cross["comp_pin_v"], at_cross["comp_acc_v"], 9)

        wl_idx = [i for i, t in enumerate(times) if 1.0e-9 <= t <= 2.04e-9]
        max_low_ir = max((abs(low_acc_vec[i] - low_pin_vec[i]) for i in wl_idx), default=None)
        max_comp_ir = max((abs(comp_pin_vec[i] - comp_acc_vec[i]) for i in wl_idx), default=None)

        fl, ff, hs = meas.get(f"fl_{c}"), meas.get(f"ff_{c}"), meas.get(f"hs_{c}")
        ldrv_pin, ldrv_acc = meas.get(f"ldrv_pin_{c}"), meas.get(f"ldrv_acc_{c}")
        comp_pin_min, comp_acc_min = meas.get(f"comp_pin_{c}_min"), meas.get(f"comp_acc_{c}_min")

        flipped_ok = (not missing_crossing) and within and _num(fl) and (w * fl > DIFF_BAR_V)
        holds_ok = _num(ff) and (w * ff > DIFF_BAR_V)
        hs_ok = _num(hs) and ((1 if written == 1 else -1) * hs > DIFF_BAR_V)

        out[pol_name] = {
            "written": written,
            "missing_crossing": missing_crossing,
            "t_cross_ns": t_cross_ns,
            "flip_time_ns": delay_ns,
            "driver_sample_time_ns": ap.T_END_NS,
            "driver_sample_after_crossing_ns": sample_rel_ns,
            "q_minus_qb_at_pulse_end_v": fl,
            "q_minus_qb_final_v": ff,
            "half_selected_cell_after_v": hs,
            "ldrv_pin_v": ldrv_pin,
            "ldrv_acc_v": ldrv_acc,
            "ldrv_ir_drop_at_sample_v": round(ldrv_acc - ldrv_pin, 9) if _num(ldrv_pin) and _num(ldrv_acc) else None,
            "comp_pin_min_during_wl_v": comp_pin_min,
            "comp_acc_min_during_wl_v": comp_acc_min,
            "comp_pin_droop_v": round(vdd_v - comp_pin_min, 6) if _num(comp_pin_min) else None,
            "comp_acc_droop_v": round(vdd_v - comp_acc_min, 6) if _num(comp_acc_min) else None,
            "peak_low_ir_drop_during_wl_v": round(max_low_ir, 9) if max_low_ir is not None else None,
            "peak_comp_ir_drop_during_wl_v": round(max_comp_ir, 9) if max_comp_ir is not None else None,
            "at_crossing": at_cross,
            "checks": {
                "crossing_observed": not missing_crossing,
                "flipped_within_pulse_0p5v": bool(flipped_ok),
                "value_holds_0p5v": bool(holds_ok),
                "half_selected_retained": bool(hs_ok),
            },
            "pass": bool(flipped_ok and holds_ok and hs_ok),
            "aligned_rows": aligned_rows,
        }
    return out


def _pwl_source_lines(src_name: str, node: str, tv_pairs: list[tuple[float, float]]) -> list[str]:
    clean: list[tuple[float, float]] = []
    for t, v in tv_pairs:
        if not clean or t > clean[-1][0]:
            clean.append((t, v))
    pairs = [f"{t:.9g} {v:.7g}" for t, v in clean]
    out = [f"{src_name} {node} 0 PWL(" + " ".join(pairs[:6])]
    for i in range(6, len(pairs), 6):
        out.append("+ " + " ".join(pairs[i : i + 6]))
    out[-1] += ")"
    return out


def gen_paired_trip_bench(
    extracted_dut_inc: str,
    comp_wave_pts: list[tuple[float, float, float]],
    levels_v: list[float],
    tag: str,
) -> str:
    w0_pts = [(t, v0) for t, v0, _ in comp_wave_pts]
    w1_pts = [(t, v1) for t, _, v1 in comp_wave_pts]
    lines = [
        f"* Paired stiff- vs loaded-complement trip sweep ({tag}; circuit body for `klt sim`).",
        f"* Same extracted {EXTRACTED_SUBCKT}, initial state, WL stimulus, and low-side levels across stiff/loaded.",
        f".include {extracted_dut_inc}",
        "Vdd vdd 0 DC 1.2",
        "Vpwl pwl 0 PULSE(0 1 1.0n 20p 20p 1n 100n)",
        "Bwl wl 0 V = v(pwl)*v(vdd)",
    ]
    lines += _pwl_source_lines("Vcomp_w0", "comp_w0", w0_pts)
    lines += _pwl_source_lines("Vcomp_w1", "comp_w1", w1_pts)
    for k, lv in enumerate(levels_v):
        lines.append(f"Vlk{k} lk{k} 0 DC {lv:.6f}")
    for leg, pol, comp in (("sw0", 0, "vdd"), ("lw0", 0, "comp_w0"), ("sw1", 1, "vdd"), ("lw1", 1, "comp_w1")):
        qic, qbic = ("0.9", "0.3") if pol == 0 else ("0.3", "0.9")
        for k in range(len(levels_v)):
            bl, blb = (f"lk{k}", comp) if pol == 0 else (comp, f"lk{k}")
            lines.append(f"X{leg}_{k} {bl} {blb} q_{leg}_{k} qb_{leg}_{k} vdd 0 wl {EXTRACTED_SUBCKT}")
            lines.append(f".ic v(q_{leg}_{k})={qic} v(qb_{leg}_{k})={qbic}")
            lines.append(f"Bd_{leg}_{k} d_{leg}_{k} 0 V = v(q_{leg}_{k})-v(qb_{leg}_{k})")
    return "\n".join(lines) + "\n"


def paired_trip_measurements(n_levels: int) -> list[dict]:
    m = [
        {"name": "comp_w0_min", "unit": "V", "spice": ".meas tran comp_w0_min MIN v(comp_w0) FROM=1.0n TO=2.04n"},
        {"name": "comp_w1_min", "unit": "V", "spice": ".meas tran comp_w1_min MIN v(comp_w1) FROM=1.0n TO=2.04n"},
    ]
    for leg in ("sw0", "lw0", "sw1", "lw1"):
        m.append({"name": f"pre_{leg}_0", "unit": "V", "spice": f".meas tran pre_{leg}_0 FIND v(d_{leg}_0) AT=0.95n"})
        for k in range(n_levels):
            m.append({"name": f"e_{leg}_{k}", "unit": "V", "spice": f".meas tran e_{leg}_{k} FIND v(d_{leg}_{k}) AT={ap.T_END_NS}n"})
            m.append({"name": f"f_{leg}_{k}", "unit": "V", "spice": f".meas tran f_{leg}_{k} FIND v(d_{leg}_{k}) AT={ap.T_FINAL_NS}n"})
    return m


def make_paired_trip_request(corner: dict, netlist: str, n_levels: int, pdk_rev: str) -> dict:
    req = base_request(
        {"process": [corner["process"]], "supply_v": {"vdd": [corner["supply_v"]]}, "temperature_c": [corner["temperature_c"]]},
        netlist,
        {"kind": "tran", "args": "5p 3.6n"},
        paired_trip_measurements(n_levels),
        timeout_s=600,
        **_stage_options(pdk_rev),
    )
    req["batch"] = {"capacity_wait_s": 600}
    return req


def _grade_trip_leg(meas: dict, leg: str, sign: int, levels_v: list[float], bar_v: float, ldrv_pin_v: float | None) -> dict:
    n = len(levels_v)
    ends, fins = [], []
    for k in range(n):
        ev, fv = meas.get(f"e_{leg}_{k}"), meas.get(f"f_{leg}_{k}")
        if not (_num(ev) and _num(fv)):
            return {"error": f"missing or non-numeric measurement at level {k}", "bracket_v": [None, None],
                    "trip_lo_v": None, "trip_hi_v": None, "margin_lo_v": None, "margin_hi_v": None}
        ends.append(float(ev))
        fins.append(float(fv))
    flips = [sign * ends[k] > bar_v and sign * fins[k] > bar_v for k in range(n)]
    top = max((k for k, f in enumerate(flips) if f), default=None)
    monotonic = top is None or all(flips[: top + 1])
    saturated = top == n - 1
    trip_lo = None if top is None else levels_v[top]
    trip_hi = levels_v[0] if top is None else (None if saturated else levels_v[top + 1])
    margin_lo = round(trip_lo - ldrv_pin_v, 6) if trip_lo is not None and _num(ldrv_pin_v) else None
    margin_hi = round(trip_hi - ldrv_pin_v, 6) if trip_hi is not None and _num(ldrv_pin_v) else None
    boundary = []
    if top is not None:
        lo_i, hi_i = max(0, top - 1), min(n, top + 3)
    else:
        lo_i, hi_i = 0, min(n, 3)
    for k in range(lo_i, hi_i):
        boundary.append({
            "index": k, "level_v": levels_v[k], "end_q_minus_qb_v": ends[k], "fin_q_minus_qb_v": fins[k],
            "flipped": flips[k],
        })
    return {
        "criterion_signed_diff_gt_v": bar_v,
        "flips": "".join("1" if f else "0" for f in flips),
        "monotonic": monotonic,
        "saturated": saturated,
        "trip_lo_v": trip_lo,
        "trip_hi_v": trip_hi,
        "bracket_v": [trip_lo, trip_hi],
        "margin_lo_v": margin_lo,
        "margin_hi_v": margin_hi,
        "boundary_samples": boundary,
    }


def reduce_paired_trip(meas: dict, levels_v: list[float], ldrv_pin: dict[str, float | None]) -> dict:
    out: dict = {
        "levels_v": levels_v,
        "step_v": round(levels_v[1] - levels_v[0], 6) if len(levels_v) > 1 else None,
        "replay_check": {
            "comp_w0_min_v": meas.get("comp_w0_min"),
            "comp_w1_min_v": meas.get("comp_w1_min"),
            "pre_pulse_q_minus_qb_v": {leg: meas.get(f"pre_{leg}_0") for leg in ("sw0", "lw0", "sw1", "lw1")},
        },
    }
    for pol, sign, s_leg, l_leg in (("write0", -1, "sw0", "lw0"), ("write1", 1, "sw1", "lw1")):
        ld = ldrv_pin.get(pol)
        stiff_05 = _grade_trip_leg(meas, s_leg, sign, levels_v, DIFF_BAR_V, ld)
        stiff_00 = _grade_trip_leg(meas, s_leg, sign, levels_v, 0.0, ld)
        loaded_05 = _grade_trip_leg(meas, l_leg, sign, levels_v, DIFF_BAR_V, ld)
        loaded_00 = _grade_trip_leg(meas, l_leg, sign, levels_v, 0.0, ld)

        out[pol] = {
            "ldrv_pin_v": ld,
            "stiff": {"diff_0p5v": stiff_05, "zero_cross": stiff_00},
            "loaded": {"diff_0p5v": loaded_05, "zero_cross": loaded_00},
            # For monotonic responses, the threshold is between the last pass and first fail.
            "continuous_delta_bounds_v": [
                _delta(loaded_05["trip_lo_v"], stiff_05["trip_hi_v"]),
                _delta(loaded_05["trip_hi_v"], stiff_05["trip_lo_v"]),
            ] if stiff_05.get("monotonic") and loaded_05.get("monotonic") else [None, None],
            "delta_trip_lo_v": _delta(loaded_05.get("trip_lo_v"), stiff_05.get("trip_lo_v")),
            "delta_margin_lo_v": _delta(loaded_05.get("margin_lo_v"), stiff_05.get("margin_lo_v")),
            "delta_trip_lo_zero_cross_v": _delta(loaded_00.get("trip_lo_v"), stiff_00.get("trip_lo_v")),
            "grading_shift_stiff_v": _delta(stiff_05.get("trip_lo_v"), stiff_00.get("trip_lo_v")),
            "grading_shift_loaded_v": _delta(loaded_05.get("trip_lo_v"), loaded_00.get("trip_lo_v")),
        }
    return out


def _file_digests(files: list[dict], digest_key: str) -> dict:
    hashes = {}
    for f in files:
        name, digest = f.get("name"), f.get(digest_key)
        if not name or name in hashes or not re.fullmatch(r"[0-9a-f]{64}", digest or ""):
            return {}
        hashes[name] = digest
    return hashes


def extract_provenance(report: dict, pdk_pin: dict) -> dict:
    env = report.get("environment") or {}
    prov = report.get("provenance") or {}
    remote = env.get("remote") or {}
    fleet = remote.get("fleet", [remote] if remote else [])
    sources = pdk_pin["ngspice_model_sources"]
    staged = env.get("staged_model_inputs") or []
    source_match = bool(staged) and _file_digests(staged, "source_sha256") == sources["sha256"]
    staged_hashes = _file_digests(staged, "sha256")
    client = env.get("client_engine_build") or {}
    client_banner = (client.get("version_banner") or "").strip()
    client_digest = client.get("binary_sha256")
    osdi = [{"name": Path(f["entry"]).name, "sha256": f.get("sha256")}
            for f in env.get("osdi_preload_runner_resolved") or []]
    osdi_hashes = _file_digests(osdi, "sha256")
    shards = []
    for f in fleet:
        worker = f.get("worker_environment") or {}
        sim = worker.get("simulator") or {}
        banner = (sim.get("version_banner") or "").strip()
        digest = sim.get("binary_sha256")
        models = f.get("runner_model_inputs") or []
        preload = f.get("runner_osdi_preload") or []
        shards.append({
            "job_id": f.get("job_id"),
            "worker_pdk": worker.get("pdk"),
            "worker_model_inputs": models,
            "staged_models_match": bool(staged_hashes) and (
                _file_digests(models, "sha256") == staged_hashes
                and _file_digests(worker.get("model_inputs") or [], "sha256") == staged_hashes
            ),
            "worker_osdi_preload": preload,
            "osdi_preload_matches": (set(osdi_hashes) == {f"{n}.osdi" for n in OSDI}
                                     and _file_digests(preload, "sha256") == osdi_hashes),
            "worker_engine_build": {"version_banner": banner, "binary_sha256": digest},
            "banner_matches_client": bool(banner) and banner == client_banner,
            "binary_matches_client": bool(re.fullmatch(r"[0-9a-f]{64}", digest or "")) and digest == client_digest,
        })
    return {
        "job_ids": [f["job_id"] for f in shards],
        "shard_count": len(shards),
        "client_klt_version": prov.get("klt_version"),
        "runner_klt_versions": sorted({f["runner_klt_version"] for f in fleet if f.get("runner_klt_version")}),
        "pdk_pin": {k: pdk_pin[k] for k in ("source", "release_tag", "tarball_sha256", "variant", "ngspice_model_sources")},
        "client_pdk": prov.get("pdk"),
        "pdk_revision_asserted": env.get("pdk_revision_asserted"),
        "pdk_revision_comparison": env.get("pdk_revision_comparison"),
        "model_sources_match_pin": source_match,
        "all_shards_staged_models_match": bool(shards) and all(s["staged_models_match"] for s in shards),
        "all_shards_osdi_preload_match": bool(shards) and all(s["osdi_preload_matches"] for s in shards),
        "client_engine_build": client,
        "all_shards_engine_banner_match": bool(shards) and all(s["banner_matches_client"] for s in shards),
        "all_shards_engine_binary_match": bool(shards) and all(s["binary_matches_client"] for s in shards),
        "shards": shards,
        "sections_loaded": sorted({c["corner_id"].split("/")[0] for c in report.get("corners", [])}),
        "models_lib_sha256": env.get("models_lib_sha256"),
        "staged_model_files": staged,
        "osdi_preload_runner_resolved": osdi,
        "netlist_closure": env.get("netlist_closure"),
        "netlist_identity": env.get("netlist_identity"),
    }


def write_grid_0p5v_audit(corners: list[dict]) -> dict:
    shifts = []
    worst_05 = None
    for c in corners:
        cid = c["corner_id"]
        m = {x["name"]: x["value"] for x in c.get("measurements", [])}
        try:
            f0 = [m[f"d_end_{k}"] < 0 and m[f"d_fin_{k}"] < 0 for k in range(ap.N_LEVELS)]
            f5 = [-m[f"d_end_{k}"] > DIFF_BAR_V and -m[f"d_fin_{k}"] > DIFF_BAR_V for k in range(ap.N_LEVELS)]
        except (KeyError, TypeError):
            continue
        t0 = max((k for k, f in enumerate(f0) if f), default=None)
        t5 = max((k for k, f in enumerate(f5) if f), default=None)
        v0 = None if t0 is None else round(t0 * ap.BL_STEP_V, 6)
        v5 = None if t5 is None else round(t5 * ap.BL_STEP_V, 6)
        ld = max(m["ldrv_c"], m["ldrv_d"]) if _num(m.get("ldrv_c")) and _num(m.get("ldrv_d")) else None
        m5 = round(v5 - ld, 6) if v5 is not None and ld is not None else None
        if m5 is not None and (worst_05 is None or m5 < worst_05[0]):
            worst_05 = [m5, cid]
        if v0 != v5:
            shifts.append({
                "corner_id": cid,
                "trip_zero_cross_v": v0,
                "trip_diff_0p5v_v": v5,
                "delta_v": None if v0 is None or v5 is None else round(v5 - v0, 6),
                "d_end_at_top_zero_cross_v": None if t0 is None else m.get(f"d_end_{t0}"),
                "d_fin_at_top_zero_cross_v": None if t0 is None else m.get(f"d_fin_{t0}"),
            })
    return {
        "corners_with_trip_shift_under_0p5v_bar": shifts,
        "shift_count": len(shifts),
        "worst_margin_under_0p5v_bar_v": worst_05,
    }


def compare_shared_preb_with_issue43(access_res: dict, ref43: dict) -> dict:
    corners = access_res.get("corners", [])
    valid = [c for c in corners if "error" not in c and c.get("klt_status", "pass") == "pass"]
    nominal = next((c for c in valid if c["corner_id"] == "mos_tt/1.200V/25C"), None)
    retained_all = bool(corners) and len(valid) == len(corners) and all(
        c.get("checks", {}).get("hs_retained_write1") and c.get("checks", {}).get("hs_retained_write0")
        for c in corners
    )
    bl_mins_w1 = [(c["hs_unselected_bl_min_write1_v"], c["corner_id"]) for c in valid if _num(c.get("hs_unselected_bl_min_write1_v"))]
    bl_mins_w0 = [(c["hs_unselected_bl_min_write0_v"], c["corner_id"]) for c in valid if _num(c.get("hs_unselected_bl_min_write0_v"))]
    hs_dur_w1 = [(c["hs_q_minus_qb_during_max_write1_v"], c["corner_id"]) for c in valid if _num(c.get("hs_q_minus_qb_during_max_write1_v"))]
    hs_dur_w0 = [(c["hs_q_minus_qb_during_max_write0_v"], c["corner_id"]) for c in valid if _num(c.get("hs_q_minus_qb_during_max_write0_v"))]
    below_06 = sorted(
        c["corner_id"] for c in valid
        if not (c.get("hs_unselected_bl_holds_0p6v_write1") and c.get("hs_unselected_bl_holds_0p6v_write0"))
    )
    c43 = (ref43.get("cases") or {}).get("c") or {}
    d43 = (ref43.get("cases") or {}).get("d") or {}
    return {
        "issue_43_reference": {
            "record": ISSUE43_WRITE_REL,
            "corner_id": ref43.get("corner_id"),
            "bench": "sim/column/bench_write.cir (pre-#43 shared PRE_B, 1.0 ns WL pulse, 128 cells/BL, schematic)",
            "hs_bl_min_bar_v": ap.HS_BL_MIN_V,
            "half_selected_bl_min_v": min(c43.get("half_selected_bl_min_v"), d43.get("half_selected_bl_min_v")),
            "half_selected_cell_retained": bool(
                (c43.get("checks") or {}).get("half_selected_cell_retained")
                and (d43.get("checks") or {}).get("half_selected_cell_retained")
            ),
            "unselected_column_bit_lines_hold": bool(
                (c43.get("checks") or {}).get("unselected_column_bit_lines_hold")
                and (d43.get("checks") or {}).get("unselected_column_bit_lines_hold")
            ),
        },
        "bench_conditions_comparison": {
            "this_bench": "sim/array/bench_access.cir (shared PRE_B from macro control, 1 real bit slice XS[0] + 31 dummy load slices, CLK high 3.0 ns -> ~3.08 ns WL pulse at nominal, preloaded bit 0 in xa1[45], 45 corners)",
            "key_differences_from_issue_43": [
                "WL pulse duration is governed by macro control (~3.08 ns at nominal vs fixed 1.0 ns in #43), giving the half-selected cell ~3x longer to discharge the floating unselected bit line",
                "nominal grid temperature is 25 C (spec/sram.md) vs 27 C in #43",
                "precharge deassertion and re-assertion follow real macro control (XCTL) rather than an ideal Vpre source",
                "half-selected cell starts preloaded at 0 in both write1 and write0 cycles; in #43, xc and xd held opposite half-selected bits",
            ],
        },
        "nominal_corner": None if nominal is None else {
            "corner_id": nominal["corner_id"],
            "write1_wl_pulse_ns": nominal.get("write1_wl_pulse_ns"),
            "write0_wl_pulse_ns": nominal.get("write0_wl_pulse_ns"),
            "hs_q_minus_qb_during_max_write1_v": nominal.get("hs_q_minus_qb_during_max_write1_v"),
            "hs_q_minus_qb_after_write1_v": nominal.get("hs_q_minus_qb_after_write1_v"),
            "hs_unselected_bl_min_write1_v": nominal.get("hs_unselected_bl_min_write1_v"),
            "hs_q_minus_qb_during_max_write0_v": nominal.get("hs_q_minus_qb_during_max_write0_v"),
            "hs_q_minus_qb_after_write0_v": nominal.get("hs_q_minus_qb_after_write0_v"),
            "hs_unselected_bl_min_write0_v": nominal.get("hs_unselected_bl_min_write0_v"),
            "hs_retained_write1": (nominal.get("checks") or {}).get("hs_retained_write1"),
            "hs_retained_write0": (nominal.get("checks") or {}).get("hs_retained_write0"),
        },
        "summary": {
            "corners_total": len(corners),
            "corners_measured": len(valid),
            "hs_retained_all_corners": retained_all,
            "hs_retention_failing_corners": sorted(
                c["corner_id"] for c in corners
                if not (c.get("checks", {}).get("hs_retained_write1") and c.get("checks", {}).get("hs_retained_write0"))
            ),
            "worst_during_write1_q_minus_qb_v": max(hs_dur_w1) if hs_dur_w1 else None,
            "worst_during_write0_q_minus_qb_v": max(hs_dur_w0) if hs_dur_w0 else None,
            "min_unselected_bl_write1_v": min(bl_mins_w1) if bl_mins_w1 else None,
            "max_unselected_bl_write1_v": max(bl_mins_w1) if bl_mins_w1 else None,
            "min_unselected_bl_write0_v": min(bl_mins_w0) if bl_mins_w0 else None,
            "max_unselected_bl_write0_v": max(bl_mins_w0) if bl_mins_w0 else None,
            "corners_below_0p6v_bl_bar": len(below_06),
            "corners_below_0p6v_bl_bar_list": below_06,
        },
    }


def _write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    cols = list(rows[0].keys())
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


def cmd_gen_pex_bench(rec_dir: str) -> None:
    rec = Path(rec_dir)
    bdir, rdir = rec / "benches", rec / "requests"
    bdir.mkdir(parents=True, exist_ok=True)
    rdir.mkdir(parents=True, exist_ok=True)
    pdk_rev = _pdk_pin()["release_tag"]

    verify = verify_extracted_bitcell(
        str(REPO / EXTRACTED_DUT_REL),
        str(REPO / LVS_BITCELL_REL),
        str(REPO / PEX_RECORD_REL),
        str(REPO / BITCELL_GDS_REL),
    )
    (bdir / "extracted_dut.spice").write_text((REPO / EXTRACTED_DUT_REL).read_text())
    (bdir / "column_pex_xc0.spice").write_text(gen_pex_column(str(REPO / "design/column/column.spice")))
    (bdir / "bench_write_pex_xc0.cir").write_text(
        gen_pex_write_bench(str(HERE / "bench_write.cir"), "./extracted_dut.spice", "./column_pex_xc0.spice")
    )
    req = make_pex_waveform_request("../benches/bench_write_pex_xc0.cir", pdk_rev)
    (rdir / "request_pex_waveforms.json").write_text(json.dumps(req, indent=2) + "\n")
    (rec / "pex_verification.json").write_text(json.dumps(verify, indent=2) + "\n")


def cmd_process_pex_waveforms(report_path: str, rec_dir: str) -> None:
    rec = Path(rec_dir)
    bdir, rdir, wdir = rec / "benches", rec / "requests", rec / "waveforms"
    wdir.mkdir(parents=True, exist_ok=True)
    pdk_pin = _pdk_pin()
    pdk_rev = pdk_pin["release_tag"]
    rep = load_report(report_path)
    verify = json.loads((rec / "pex_verification.json").read_text())

    by_cid = {c["corner_id"]: c for c in rep["corners"]}
    corners_out = {}
    for cspec in PEX_CORNERS:
        cid, tag = cspec["corner_id"], cspec["tag"]
        c = by_cid[cid]
        meas = {x["name"]: x["value"] for x in c.get("measurements", [])}
        wf_path = (c.get("artifacts") or {}).get("waveform")
        if not wf_path:
            raise SystemExit(f"missing waveform artifact for {cid}")
        wf = json.loads(Path(wf_path).read_text())
        summary = summarize_pex_waveform_corner(cid, cspec["supply_v"], meas, wf)
        for pol in ("write0", "write1"):
            rows = summary[pol].pop("aligned_rows")
            csv_rel = f"waveforms/{tag}_{pol}_aligned.csv"
            _write_csv(rec / csv_rel, rows)
            summary[pol]["aligned_csv"] = csv_rel
            summary[pol]["sample_count"] = len(rows)
        corners_out[tag] = summary

        # Build paired stiff vs loaded trip benches (primary 25 mV grid + 2 mV fine diagnostic grid)
        names = [v["name"].lower() for v in wf["variables"]]
        idx = {n: i for i, n in enumerate(names)}
        comp_pts = [(r[0], r[idx["v(xc.blb0)"]], r[idx["v(xd.bl0)"]]) for r in wf["points"]]

        prim_bench = bdir / f"bench_paired_trip_{tag}.cir"
        prim_bench.write_text(gen_paired_trip_bench("./extracted_dut.spice", comp_pts, PRIMARY_LEVELS, f"{tag} 25mV"))
        prim_req = make_paired_trip_request(cspec, f"../benches/{prim_bench.name}", len(PRIMARY_LEVELS), pdk_rev)
        (rdir / f"request_paired_trip_{tag}.json").write_text(json.dumps(prim_req, indent=2) + "\n")

        fine_lo = 0.340 if tag == "fs" else 0.390
        fine_levels = [round(fine_lo + FINE_STEP_V * k, 6) for k in range(21)]
        fine_bench = bdir / f"bench_paired_fine_{tag}.cir"
        fine_bench.write_text(gen_paired_trip_bench("./extracted_dut.spice", comp_pts, fine_levels, f"{tag} 2mV"))
        fine_req = make_paired_trip_request(cspec, f"../benches/{fine_bench.name}", len(fine_levels), pdk_rev)
        (rdir / f"request_paired_fine_{tag}.json").write_text(json.dumps(fine_req, indent=2) + "\n")

    doc = {
        "kind": "simulated",
        "verification": verify,
        "provenance": extract_provenance(rep, pdk_pin),
        "corners": corners_out,
    }
    (rec / "pex_waveforms.json").write_text(json.dumps(doc, indent=2) + "\n")


def cmd_make_grid_requests(rec_dir: str) -> None:
    rec = Path(rec_dir)
    bdir, rdir = rec / "benches", rec / "requests"
    bdir.mkdir(parents=True, exist_ok=True)
    rdir.mkdir(parents=True, exist_ok=True)
    pdk_rev = _pdk_pin()["release_tag"]

    # Deterministic 45-corner write grid (reusing committed sim/array/bench_write.cir)
    req_w = ap.make_request("write", typical=False, netlist="../../../bench_write.cir")
    req_w["options"].update(_stage_options(pdk_rev))
    req_w["batch"] = {"max_units_per_job": 15, "max_concurrent_jobs": 3, "capacity_wait_s": 600}
    (rdir / "request_write_grid.json").write_text(json.dumps(req_w, indent=2) + "\n")

    # Weak-driver negative control (0.15 um write-driver stacks, same setup as run_array.sh)
    rc = ap.cmd_weaken(["weaken", str(REPO / "design/column/column.spice"), str(bdir / "column_weakdrv.spice"), "write"])
    if rc != 0:
        raise SystemExit(f"weaken failed with rc={rc}")
    ap.negctl_bench(str(HERE / "bench_write.cir"), str(bdir / "bench_write_negctl.cir"), {"column.spice": "./column_weakdrv.spice"})
    req_nc = ap.make_request("write", typical=True, netlist="../benches/bench_write_negctl.cir")
    for measurement in req_nc["measurements"]:
        if measurement["name"] in ("tf_c", "tf_d"):
            measurement["on_unreached"] = "null"
    req_nc["options"].update(_stage_options(pdk_rev))
    req_nc["batch"] = {"capacity_wait_s": 600}
    (rdir / "request_negctl_write.json").write_text(json.dumps(req_nc, indent=2) + "\n")

    # 45-corner shared-PRE_B access bench (reusing committed sim/array/bench_access.cir)
    req_a = ap.make_request("access", typical=False, netlist="../../../bench_access.cir")
    req_a["options"].update(_stage_options(pdk_rev))
    req_a["options"]["timeout_s"] = 900
    req_a["batch"] = {"max_units_per_job": 15, "max_concurrent_jobs": 3, "capacity_wait_s": 600}
    (rdir / "request_access_grid.json").write_text(json.dumps(req_a, indent=2) + "\n")


def _worst_write_polarity(write_res: dict) -> dict:
    w0, w1, overall = [], [], []
    for c in write_res.get("corners", []):
        cid = c["corner_id"]
        if c["klt_status"] != "pass":
            continue
        cases = c.get("cases") or {}
        m0 = (cases.get("c") or {}).get("margin_v")
        m1 = (cases.get("d") or {}).get("margin_v")
        mo = c.get("write_margin_v")
        if _num(m0):
            w0.append((m0, cid))
        if _num(m1):
            w1.append((m1, cid))
        if _num(mo):
            overall.append((mo, cid))
    return {
        "worst_overall_v": list(min(overall)) if overall else None,
        "worst_write0_v": list(min(w0)) if w0 else None,
        "worst_write1_v": list(min(w1)) if w1 else None,
    }


def _requested_ids(request_path: Path) -> set[str]:
    return requested_corner_ids(json.loads(request_path.read_text())["corners"])


def requested_corner_ids(axes: dict) -> set[str]:
    return {f"{p}/{v:.3f}V/{t}C" for p in axes["process"]
            for v in axes["supply_v"]["vdd"] for t in axes["temperature_c"]}


def reconcile_grid(result: dict, report: dict, expected: set[str]) -> dict:
    """Keep one grade per requested ID. A duplicate supplies no unambiguous grade."""
    rows = result["corners"]
    counts = Counter(c["corner_id"] for c in rows)
    by_id = {c["corner_id"]: c for c in rows}
    raw = {c["corner_id"]: c for c in report["corners"]}
    graded, issues = [], []
    for cid in sorted(expected | counts.keys()):
        reason = None
        if cid not in expected:
            reason = "unrequested corner"
        elif not counts[cid]:
            reason = "missing requested corner"
        elif counts[cid] > 1:
            reason = f"duplicate corner ({counts[cid]} rows)"
        if reason:
            row = {"corner_id": cid, "klt_status": None, "error": reason, "pass": False}
            if not counts[cid]:
                row["unobserved"] = True
        else:
            row = by_id[cid]
            if row["klt_status"] != "pass":
                row["pass"] = False
                reason = "; ".join(d["message"] for d in raw[cid].get("diagnostics", [])) or f"klt status {row['klt_status']}"
            elif not row["pass"]:
                bad = [k for k, ok in row.get("checks", {}).items() if not ok]
                bad += [f"{k}: {v.get('error', 'failed write')}" for k, v in row.get("cases", {}).items() if not v["pass"]]
                reason = row.get("error") or ", ".join(bad) or "failed measurement"
        if reason:
            issues.append({"corner_id": cid, "klt_status": row["klt_status"], "reason": reason})
        graded.append(row)
    all_pass = bool(expected) and not issues and report.get("status") == "pass"
    result.update(corners=graded, corner_count=len(rows), expected_corner_count=len(expected),
                  passing_corner_count=sum(c["pass"] for c in graded), report_status=report.get("status"),
                  failing_corners=[i["corner_id"] for i in issues], missing_errored_or_failing=issues,
                  all_pass=all_pass, any_fail=not all_pass)
    return result


def grade_weak_driver(report: dict, result: dict, expected: set[str]) -> dict:
    """Distinguish a measured write failure from a missing result or execution error."""
    raw = report["corners"]
    if len(raw) != 1 or {c["corner_id"] for c in raw} != expected:
        return {"status": "inconclusive", "detected": False, "reason": "expected one requested control corner"}
    c = raw[0]
    ms = c.get("measurements", [])
    expected_names = {m["name"] for m in ap.write_measurements()}
    if len(ms) != len(expected_names) or {m["name"] for m in ms} != expected_names:
        return {"status": "inconclusive", "detected": False, "reason": "incomplete or duplicate control measurements"}

    # Before the crossing probes were nullable, klt classified an out-of-interval
    # crossing as a measurement error despite a successful simulator exit.
    legacy = set()
    for m in ms:
        name = m["name"]
        if name in ("tf_c", "tf_d") and m.get("value") is None:
            if m.get("status") == "not_reached":
                continue
            if m.get("status") == "error":
                legacy.add(name)
                continue
        if not _num(m.get("value")) or m.get("status") != "pass":
            return {"status": "inconclusive", "detected": False, "reason": f"invalid measurement {name}"}
    explained = set()
    for d in c.get("diagnostics", []):
        if d.get("severity") != "error":
            continue
        match = re.match(r"measurement '(tf_[cd])' produced no value -- ngspice reported: out of interval\b", d.get("message", ""))
        if d.get("code") != "measurement" or not match:
            return {"status": "inconclusive", "detected": False, "reason": d.get("message", "execution error")}
        explained.add(match[1])
    status = "error" if legacy else "pass"
    if (explained != legacy or c.get("status") != status or report.get("status") != status
            or c.get("engine_exit_code") != 0 or c.get("engine_killed_by_signal")):
        return {"status": "inconclusive", "detected": False, "reason": "unexplained simulator or report status"}

    remote = report.get("environment", {}).get("remote", {})
    for job in remote.get("fleet", [remote] if remote else []):
        expected_state, expected_code = ("failed", "4") if legacy else ("done", "0")
        if job.get("state") != expected_state or str(job.get("exit_code")) != expected_code:
            return {"status": "inconclusive", "detected": False, "reason": "unexpected worker exit"}

    cases = result["corners"][0]["cases"]
    detected = len(cases) == 2 and all(
        _num(cs.get("margin_v")) and cs["margin_v"] < 0
        and not cs["flipped_within_pulse"] and not cs["value_holds"]
        and cs["half_selected_retained"] for cs in cases.values()
    )
    return {"status": "detected" if detected else "not_detected", "detected": detected,
            "reason": ("both polarities have negative margin and fail to write" if detected
                       else "measured control did not reproduce the weak-driver failure"),
            "legacy_unreached_crossing_errors": sorted(legacy)}


def _archived_fs_comparison(fresh_grid_rep: dict, paired_fs: dict, fine_fs: dict) -> dict:
    arch_rep = load_report(str(REPO / ARCHIVED_ARRAY_WRITE_REL))

    def _fs_row(rep: dict) -> dict:
        rows = [c for c in rep["corners"] if c["corner_id"] == "mos_fs/1.080V/-40C"]
        m = ap._meas_dict(rows[0]) if len(rows) == 1 and rows[0]["status"] == "pass" else {}
        if not all(_num(m.get(f"d_{sample}_{k}")) for sample in ("end", "fin") for k in range(ap.N_LEVELS)):
            return {"trip_zero_cross_v": None, "trip_diff_0p5v_v": None}
        f0 = [m[f"d_end_{k}"] < 0 and m[f"d_fin_{k}"] < 0 for k in range(ap.N_LEVELS)]
        f5 = [-m[f"d_end_{k}"] > DIFF_BAR_V and -m[f"d_fin_{k}"] > DIFF_BAR_V for k in range(ap.N_LEVELS)]
        t0 = max((k for k, f in enumerate(f0) if f), default=None)
        t5 = max((k for k, f in enumerate(f5) if f), default=None)
        return {
            "trip_zero_cross_v": None if t0 is None else round(t0 * ap.BL_STEP_V, 6),
            "trip_diff_0p5v_v": None if t5 is None else round(t5 * ap.BL_STEP_V, 6),
            "d_end_350mV_v": m.get("d_end_14"),
            "d_fin_350mV_v": m.get("d_fin_14"),
            "d_end_375mV_v": m.get("d_end_15"),
            "d_fin_375mV_v": m.get("d_fin_15"),
            "ldrv_c_v": m.get("ldrv_c"),
            "ldrv_d_v": m.get("ldrv_d"),
        }

    arch = _fs_row(arch_rep)
    fresh_sch = _fs_row(fresh_grid_rep)
    w0_25 = paired_fs["write0"]
    w1_25 = paired_fs["write1"]
    w0_2 = fine_fs["write0"]
    w1_2 = fine_fs["write1"]
    return {
        "corner_id": "mos_fs/1.080V/-40C",
        "archived_20261028_schematic_stiff": arch,
        "fresh_schematic_stiff": fresh_sch,
        "fresh_extracted_25mV": {
            "write0_stiff_zero_cross_v": w0_25["stiff"]["zero_cross"]["trip_lo_v"],
            "write0_stiff_0p5v_v": w0_25["stiff"]["diff_0p5v"]["trip_lo_v"],
            "write0_loaded_0p5v_v": w0_25["loaded"]["diff_0p5v"]["trip_lo_v"],
            "write0_delta_margin_lo_v": w0_25["delta_margin_lo_v"],
            "write1_stiff_zero_cross_v": w1_25["stiff"]["zero_cross"]["trip_lo_v"],
            "write1_stiff_0p5v_v": w1_25["stiff"]["diff_0p5v"]["trip_lo_v"],
            "write1_loaded_0p5v_v": w1_25["loaded"]["diff_0p5v"]["trip_lo_v"],
            "write1_delta_margin_lo_v": w1_25["delta_margin_lo_v"],
        },
        "fresh_extracted_2mV_diagnostic": {
            "write0_stiff_0p5v_bracket_v": w0_2["stiff"]["diff_0p5v"]["bracket_v"],
            "write0_loaded_0p5v_bracket_v": w0_2["loaded"]["diff_0p5v"]["bracket_v"],
            "write0_delta_margin_lo_v": w0_2["delta_margin_lo_v"],
            "write0_stiff_zero_cross_bracket_v": w0_2["stiff"]["zero_cross"]["bracket_v"],
            "write0_grading_shift_stiff_v": w0_2["grading_shift_stiff_v"],
            "write1_stiff_0p5v_bracket_v": w1_2["stiff"]["diff_0p5v"]["bracket_v"],
            "write1_loaded_0p5v_bracket_v": w1_2["loaded"]["diff_0p5v"]["bracket_v"],
            "write1_delta_margin_lo_v": w1_2["delta_margin_lo_v"],
            "write1_stiff_zero_cross_bracket_v": w1_2["stiff"]["zero_cross"]["bracket_v"],
            "write1_grading_shift_stiff_v": w1_2["grading_shift_stiff_v"],
        },
        "two_effects_separated": {
            "effect_1_grading_criterion_shift": (
                f"Applying signed |Q-QB| > 0.5 V instead of > 0 V on the schematic stiff sweep moves the highest passing FS sample from "
                f"{arch['trip_zero_cross_v']} V to {arch['trip_diff_0p5v_v']} V (archived) and "
                f"{fresh_sch['trip_zero_cross_v']} V to {fresh_sch['trip_diff_0p5v_v']} V (fresh ngspice-47). "
                f"On the 2 mV extracted stiff sweep, the highest passing sampled level changes by "
                f"{w0_2['grading_shift_stiff_v']} V (write-0) / {w1_2['grading_shift_stiff_v']} V (write-1)."
            ),
            "effect_2_complement_loading_bias": (
                f"Replacing stiff VDD with the loaded cell-pin complement waveform on the same extracted cell under "
                f"the > 0.5 V criterion changes the highest passing sampled level by {w0_25['delta_trip_lo_v']} V (write-0) and "
                f"{w1_25['delta_trip_lo_v']} V (write-1) on the 25 mV grid, and by "
                f"{w0_2['delta_trip_lo_v']} V (write-0) / {w1_2['delta_trip_lo_v']} V (write-1) on the 2 mV diagnostic grid."
            ),
        },
    }


def _render_summary_md(record: dict, paired: dict, access_cmp: dict) -> str:
    pw = record["extracted_xc0_waveforms"]
    wg = record["deterministic_write_grid"]
    nc = record["weak_driver_negative_control"]
    ac = record["shared_preb_access_half_select"]
    fs_cmp = paired["fs_archived_comparison"]
    lines = [
        f"# Deterministic SRAM Write Signoff Evidence ({record['stamp']})",
        "",
        f"Simulated. Input requests, benches and fleet reports are in the [source record]({record['source_record']}/).",
        "",
        "## 1. Extracted 6T Cell Substitution and Cell-End Waveforms",
        "",
        (
            f"- Extracted subcircuit: `{pw['subckt']}` (`{pw['layout_gds']}`, LVS `{pw['lvs_status']}`, "
            f"pdk-bound SPICE SHA-256 `{pw['pdk_bound_spice_sha256'][:16]}…`)."
        ),
        (
            f"- Access-device bit-line trace: `BL` → `RBL_t0` ({pw['rbl_ohm']} Ω) → `BL__t0` (`X$1`, Q side); "
            f"`BLB` → `RBLB_t0` ({pw['rblb_ohm']} Ω) → `BLB__t0` (`X$4`, QB side)."
        ),
        (
            "- Boundary: cell-local parasitics of selected `XC0` inside schematic `design/column/column.spice`. "
            "Column wire RC, wordline RC, and full macro PEX remain out of scope pending #107, #108, and #30."
        ),
        "",
        "| Corner | Polarity | Crossing (ns) | Flip delay (ns) | Sample after cross (ns) | L_drv pin (mV) | L_drv access (mV) | Comp droop pin (mV) | Pass |",
        "|---|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    def bracket(bounds):
        lo, hi = bounds
        return f"[{lo}, {hi})" if _num(lo) and _num(hi) else f"{lo} to {hi}"

    def _fmt_mv(v, digits: int = 4) -> str:
        return "null" if not _num(v) else f"{v * 1e3:.{digits}f}"

    def _fmt_v(v, digits: int = 6) -> str:
        return "null" if not _num(v) else f"{v:.{digits}f}"

    for tag in ("tt", "fs"):
        c = pw["corners"][tag]
        for pol in ("write0", "write1"):
            p = c[pol]
            lines.append(
                f"| `{c['corner_id']}` | {pol} | {p['t_cross_ns']} | {p['flip_time_ns']} | "
                f"{p['driver_sample_after_crossing_ns']} | "
                f"{_fmt_mv(p['ldrv_pin_v'], 4)} | {_fmt_mv(p['ldrv_acc_v'], 4)} | "
                f"{_fmt_mv(p['comp_pin_droop_v'], 2)} | {p['pass']} |"
            )

    lines += [
        "",
        "## 2. Paired Stiff vs Loaded-Complement Trip Sweeps (> 0.5 V Criterion)",
        "",
        "Each bracket runs from the highest passing sampled level (inclusive) to the next failing level (exclusive).",
        "",
        "| Corner | Polarity | Grid | Stiff bracket (V) | Loaded bracket (V) | Stiff margin_lo (V) | Loaded margin_lo (V) | Delta margin_lo (mV) |",
        "|---|---|---|---|---|---:|---:|---:|",
    ]
    for tag in ("tt", "fs"):
        cid = paired["corners"][tag]["corner_id"]
        for grid_label, key in (("25 mV", "grid_25mV"), ("2 mV diag", "grid_2mV_diagnostic")):
            g = paired["corners"][tag][key]
            for pol in ("write0", "write1"):
                p = g[pol]
                sb = bracket(p["stiff"]["diff_0p5v"]["bracket_v"])
                lb = bracket(p["loaded"]["diff_0p5v"]["bracket_v"])
                sm = p["stiff"]["diff_0p5v"]["margin_lo_v"]
                lm = p["loaded"]["diff_0p5v"]["margin_lo_v"]
                dm = p["delta_margin_lo_v"]
                dm_str = "null" if not _num(dm) else f"{dm * 1e3:+.1f}"
                lines.append(
                    f"| `{cid}` | {pol} | {grid_label} | `{sb}` | `{lb}` | "
                    f"{_fmt_v(sm)} | {_fmt_v(lm)} | {dm_str} |"
                )

    def coverage(grid):
        return (f"- {grid['passing_corner_count']}/{grid['expected_corner_count']} requested corners passed "
                f"({grid['corner_count']} returned rows, report status `{grid['report_status']}`, all_pass={grid['all_pass']}).")

    provenance = []
    for name, dataset in (("Write grid", wg), ("Weak-driver control", nc)):
        pv = dataset["provenance"]
        rev = pv["pdk_revision_comparison"] or {}
        workers = sorted({s["worker_engine_build"]["binary_sha256"] or "unknown" for s in pv["shards"]})
        provenance.extend([
            (f"- {name} model sources match the {pv['pdk_pin']['release_tag']} pin: {pv['model_sources_match_pin']}. "
            f"All {pv['shard_count']} shards match the staged model hashes: {pv['all_shards_staged_models_match']}. "
            f"OSDI preload hashes match: {pv['all_shards_osdi_preload_match']}. "
            f"Worker image revision comparison: `{rev.get('status', 'unknown')}` (`{rev.get('reason', 'reason unavailable')}`)."),
            (f"- {name} ngspice client SHA-256 `{pv['client_engine_build'].get('binary_sha256', 'unknown')}`, "
            f"worker SHA-256 `{', '.join(workers)}`. Banners match: {pv['all_shards_engine_banner_match']}. "
            f"Binary digests match: {pv['all_shards_engine_binary_match']}."),
        ])

    nominal = access_cmp["nominal_corner"] or {}
    comparison = (f"At nominal, the write-1 pulse lasted {nominal.get('write1_wl_pulse_ns')} ns "
                  f"and the unselected line reached {_fmt_mv(nominal.get('hs_unselected_bl_min_write1_v'), 2)} mV."
                  if nominal else "The nominal corner is unavailable.")
    lines += [
        "",
        "### Separation of FS (1.08 V, −40 °C) Grading Shift vs Complement Loading",
        "",
        f"- **Effect 1 (grading criterion > 0 V → > 0.5 V)**: {fs_cmp['two_effects_separated']['effect_1_grading_criterion_shift']}",
        f"- **Effect 2 (loaded complement vs stiff VDD)**: {fs_cmp['two_effects_separated']['effect_2_complement_loading_bias']}",
        "",
        "## 3. Deterministic Write Grid & Weak-Driver Control",
        "",
        coverage(wg),
        f"- Worst overall margin: `{wg['worst_overall_v']}`; worst write-0: `{wg['worst_write0_v']}`; worst write-1: `{wg['worst_write1_v']}`.",
        (
            f"- 0.5 V differential bar audit across measured corners: {wg['audit_0p5v']['shift_count']} corner(s) shifted "
            f"(worst under 0.5 V bar: `{wg['audit_0p5v']['worst_margin_under_0p5v_bar_v']}`)."
        ),
        (
            f"- Weak-driver negative control (`0.15 um` stacks, `mos_tt/1.200V/25C`): {nc['status']} ({nc['reason']}). Report status `{nc['report_status']}`, corner status `{nc['corner_status']}`, "
            f"margin=`{nc['write_margin_v']}` V (write-0 L_drv=`{nc['write0_ldrv_v']}` V, write-1 L_drv=`{nc['write1_ldrv_v']}` V)."
        ),
        *provenance,
        "",
        "## 4. Shared-`PRE_B` Access Bench Half-Select Retention & Unselected BL Min",
        "",
        coverage(ac),
        (
            f"- Half-selected retention (preloaded bit 0): `hs_retained_all_corners={access_cmp['summary']['hs_retained_all_corners']}`; "
            f"worst `Q-QB` while WL high: write-1 `{access_cmp['summary']['worst_during_write1_q_minus_qb_v']}`, "
            f"write-0 `{access_cmp['summary']['worst_during_write0_q_minus_qb_v']}`."
        ),
        (
            f"- Minimum unselected BL/BLB while WL high: write-1 `{access_cmp['summary']['min_unselected_bl_write1_v']}` .. "
            f"`{access_cmp['summary']['max_unselected_bl_write1_v']}`; write-0 `{access_cmp['summary']['min_unselected_bl_write0_v']}` .. "
            f"`{access_cmp['summary']['max_unselected_bl_write0_v']}`."
        ),
        (
            f"- Comparison with #43 (`71.1553 mV` vs `0.6 V` bar on 1.0 ns WL column bench): "
            f"{access_cmp['summary']['corners_below_0p6v_bl_bar']}/{access_cmp['summary']['corners_measured']} measured corners fall below 0.6 V. {comparison}"
        ),
        "",
        "## 5. Assessment of the Provisional 25 mV Band & Macro-Port Coverage",
        "",
        f"- **Provisional 25 mV deterministic guard band**: {record['provisional_25mv_band_assessment']}",
        f"- **Macro-port coverage boundary**: {record['macro_port_coverage']['statement']}",
        "",
    ]
    return "\n".join(lines)


def cmd_assemble_record(rec_dir: str, stamp: str, output_dir: str | None = None) -> None:
    source = Path(rec_dir)
    rec = source if output_dir is None else Path(output_dir)
    if output_dir is not None:
        rec.mkdir()  # Replays append a new reduction alongside the original fleet evidence.
    pdk_pin = _pdk_pin()
    rdir = source / "reports"
    requests = source / "requests"
    pex_wf = json.loads((source / "pex_waveforms.json").read_text())
    pex_wf["provenance"] = extract_provenance(load_report(str(rdir / "pex_waveforms.json.gz")), pdk_pin)
    if output_dir is not None:
        for corner in pex_wf["corners"].values():
            for pol in ("write0", "write1"):
                path = source / corner[pol]["aligned_csv"]
                corner[pol]["aligned_csv"] = os.path.relpath(path, rec)
        (rec / "pex_waveforms.json").write_text(json.dumps(pex_wf, indent=2) + "\n")
    paired_corners = {}
    paired_provs = {}
    def paired_result(report, cid, levels, ldrv_pin):
        rows = report.get("corners", [])
        if len(rows) == 1 and rows[0]["corner_id"] == cid and rows[0]["status"] == report["status"] == "pass":
            return reduce_paired_trip(ap._meas_dict(rows[0]), levels, ldrv_pin)
        result = reduce_paired_trip({}, levels, ldrv_pin)
        result["error"] = f"expected one passing corner {cid}, received {[c['corner_id'] for c in rows]}"
        return result

    for cspec in PEX_CORNERS:
        tag, cid = cspec["tag"], cspec["corner_id"]
        ldrv_pin = {
            "write0": pex_wf["corners"][tag]["write0"]["ldrv_pin_v"],
            "write1": pex_wf["corners"][tag]["write1"]["ldrv_pin_v"],
        }
        rep25 = load_report(str(rdir / f"paired_trip_{tag}.json.gz"))
        res25 = paired_result(rep25, cid, PRIMARY_LEVELS, ldrv_pin)

        fine_lo = 0.340 if tag == "fs" else 0.390
        fine_levels = [round(fine_lo + FINE_STEP_V * k, 6) for k in range(21)]
        rep2 = load_report(str(rdir / f"paired_fine_{tag}.json.gz"))
        res2 = paired_result(rep2, cid, fine_levels, ldrv_pin)

        paired_corners[tag] = {
            "corner_id": cid,
            "grid_25mV": res25,
            "grid_2mV_diagnostic": res2,
        }
        paired_provs[f"paired_trip_{tag}"] = extract_provenance(rep25, pdk_pin)
        paired_provs[f"paired_fine_{tag}"] = extract_provenance(rep2, pdk_pin)

    rep_wg = load_report(str(rdir / "write_grid.json.gz"))
    wg_res = ap.cmd_write(str(rdir / "write_grid.json.gz"), "grid")
    wg_prov = extract_provenance(rep_wg, pdk_pin)
    reconcile_grid(wg_res, rep_wg, _requested_ids(requests / "request_write_grid.json"))
    measured = {row["corner_id"] for row in wg_res["corners"] if row["klt_status"] == "pass" and not row.get("error")}
    wg_audit = write_grid_0p5v_audit([c for c in rep_wg["corners"] if c["corner_id"] in measured])
    wg_worst = _worst_write_polarity(wg_res)
    (rec / "write_grid.json").write_text(json.dumps({**wg_res, "provenance": wg_prov, "audit_0p5v": wg_audit}, indent=2) + "\n")

    rep_nc = load_report(str(rdir / "negctl_write.json.gz"))
    nc_res = ap.cmd_write(str(rdir / "negctl_write.json.gz"), "negctl_weak_driver")
    nc_prov = extract_provenance(rep_nc, pdk_pin)
    control = grade_weak_driver(rep_nc, nc_res, _requested_ids(requests / "request_negctl_write.json"))
    nc_c0 = nc_res["corners"][0] if len(nc_res["corners"]) == 1 else {}
    nc_cases = nc_c0.get("cases") or {}
    (rec / "negctl_write.json").write_text(json.dumps({**nc_res, **control, "report_status": rep_nc["status"], "provenance": nc_prov}, indent=2) + "\n")

    rep_ac = load_report(str(rdir / "access_grid.json.gz"))
    ac_res = ap.cmd_access(str(rdir / "access_grid.json.gz"), "grid", half_select=True)
    reconcile_grid(ac_res, rep_ac, _requested_ids(requests / "request_access_grid.json"))
    ac_prov = extract_provenance(rep_ac, pdk_pin)
    ref43 = json.loads((REPO / ISSUE43_WRITE_REL).read_text())
    ac_cmp = compare_shared_preb_with_issue43(ac_res, ref43)
    (rec / "access_shared_preb.json").write_text(
        json.dumps({**ac_res, "provenance": ac_prov, "issue_43_comparison": ac_cmp}, indent=2) + "\n"
    )

    fs_cmp = _archived_fs_comparison(rep_wg, paired_corners["fs"]["grid_25mV"], paired_corners["fs"]["grid_2mV_diagnostic"])
    paired_doc = {
        "kind": "simulated",
        "provenance": paired_provs,
        "corners": paired_corners,
        "fs_archived_comparison": fs_cmp,
    }
    (rec / "paired_trip.json").write_text(json.dumps(paired_doc, indent=2) + "\n")

    def sampled_delta(grid: str) -> str:
        deltas = [c[grid][p]["delta_trip_lo_v"] for c in paired_corners.values() for p in ("write0", "write1")]
        return f"{max(abs(v) for v in deltas) * 1e3:.1f} mV" if all(_num(v) for v in deltas) else "unknown"

    fs_bounds = [paired_corners["fs"]["grid_2mV_diagnostic"][p]["continuous_delta_bounds_v"]
                 for p in ("write0", "write1")]
    if all(_num(v) for bounds in fs_bounds for v in bounds):
        fs_range = f"({min(lo for lo, _ in fs_bounds)*1e3:g}, {max(hi for _, hi in fs_bounds)*1e3:g}) mV"
    else:
        fs_range = "unknown"
    worst_grid_mv = wg_worst["worst_overall_v"][0] * 1e3 if wg_worst["worst_overall_v"] else None
    sample_lags = [
        pex_wf["corners"][t][p]["driver_sample_after_crossing_ns"]
        for t in ("tt", "fs") for p in ("write0", "write1")
        if _num(pex_wf["corners"][t][p].get("driver_sample_after_crossing_ns"))
    ]
    lag_str = f"{min(sample_lags):.3f}-{max(sample_lags):.3f} ns" if sample_lags else "unmeasured"
    worst_str = f"{worst_grid_mv:.2f} mV (worst at {wg_worst['worst_overall_v'][1]})" if worst_grid_mv is not None else "unmeasured"
    assessment = (
        f"The deterministic write grid passed {wg_res['passing_corner_count']}/{wg_res['expected_corner_count']} requested corners "
        f"(all_pass={wg_res['all_pass']}). The minimum reported margin is {worst_str}. "
        f"The weak-driver result is {control['status']} (measured margin {nc_c0.get('write_margin_v')} V). "
        f"Across TT and FS, the maximum absolute difference between highest passing sampled levels is "
        f"{sampled_delta('grid_25mV')} on the 25 mV grid and {sampled_delta('grid_2mV_diagnostic')} on the 2 mV grid. "
        f"At FS the fine brackets bound the continuous loaded-minus-stiff threshold difference to {fs_range}. "
        f"The driver-low sample follows the cell crossing by {lag_str}. "
        f"The 25 mV guard band remains provisional. The archived schematic FS grading change spans one 25 mV step. "
        f"The extracted cell covers XC0 in a schematic column. Macro routing and LVS are tracked in #107, #108 and #30. "
        f"The access grid passed {ac_res['passing_corner_count']}/{ac_res['expected_corner_count']} requested corners "
        f"(all_pass={ac_res['all_pass']}). At {ac_cmp['summary']['corners_below_0p6v_bl_bar']} measured corners the unselected "
        f"bit line discharged below 0.6 V. Statistical mismatch across PVT is tracked in #359."
    )

    ver = pex_wf["verification"]
    record = {
        "stamp": stamp,
        "source_record": os.path.relpath(source, rec),
        "kind": "simulated",
        "issue": "2AMLogic/sg13g2-sram#358",
        "pdk_release_tag": pdk_pin["release_tag"],
        "extracted_xc0_waveforms": {
            "subckt": ver["subckt"],
            "layout_gds": ver["extraction_identity"]["layout_gds"],
            "lvs_status": ver["lvs_status"],
            "pdk_bound_spice_sha256": ver["extraction_identity"]["pdk_bound_spice_sha256"],
            "rbl_ohm": ver["bitline_trace"]["BL"]["resistance_ohm"],
            "rblb_ohm": ver["bitline_trace"]["BLB"]["resistance_ohm"],
            "parasitic_boundary": ver["parasitic_coverage"]["scope"],
            "provenance": pex_wf["provenance"],
            "corners": pex_wf["corners"],
            "detail_file": "pex_waveforms.json",
        },
        "paired_trip_sweeps": {
            "corners": {
                tag: {
                    "corner_id": paired_corners[tag]["corner_id"],
                    "grid_25mV_summary": {
                        pol: {
                            "stiff_bracket_v": paired_corners[tag]["grid_25mV"][pol]["stiff"]["diff_0p5v"]["bracket_v"],
                            "loaded_bracket_v": paired_corners[tag]["grid_25mV"][pol]["loaded"]["diff_0p5v"]["bracket_v"],
                            "stiff_margin_lo_v": paired_corners[tag]["grid_25mV"][pol]["stiff"]["diff_0p5v"]["margin_lo_v"],
                            "loaded_margin_lo_v": paired_corners[tag]["grid_25mV"][pol]["loaded"]["diff_0p5v"]["margin_lo_v"],
                            "delta_margin_lo_v": paired_corners[tag]["grid_25mV"][pol]["delta_margin_lo_v"],
                        }
                        for pol in ("write0", "write1")
                    },
                    "grid_2mV_summary": {
                        pol: {
                            "stiff_bracket_v": paired_corners[tag]["grid_2mV_diagnostic"][pol]["stiff"]["diff_0p5v"]["bracket_v"],
                            "loaded_bracket_v": paired_corners[tag]["grid_2mV_diagnostic"][pol]["loaded"]["diff_0p5v"]["bracket_v"],
                            "delta_margin_lo_v": paired_corners[tag]["grid_2mV_diagnostic"][pol]["delta_margin_lo_v"],
                            "grading_shift_stiff_v": paired_corners[tag]["grid_2mV_diagnostic"][pol]["grading_shift_stiff_v"],
                        }
                        for pol in ("write0", "write1")
                    },
                }
                for tag in ("tt", "fs")
            },
            "fs_archived_comparison": fs_cmp,
            "detail_file": "paired_trip.json",
        },
        "deterministic_write_grid": {
            "corner_count": wg_res["corner_count"],
            "all_pass": wg_res["all_pass"],
            "failing_corners": wg_res["failing_corners"],
            **{k: wg_res[k] for k in ("expected_corner_count", "passing_corner_count", "report_status", "missing_errored_or_failing")},
            **wg_worst,
            "audit_0p5v": wg_audit,
            "provenance": wg_prov,
            "detail_file": "write_grid.json",
        },
        "weak_driver_negative_control": {
            "corner_id": nc_c0.get("corner_id"),
            **control,
            "report_status": rep_nc["status"],
            "corner_status": nc_c0.get("klt_status"),
            "pass": nc_c0.get("pass"),
            "trip_level_v": nc_c0.get("trip_level_v"),
            "write_margin_v": nc_c0.get("write_margin_v"),
            "write0_ldrv_v": (nc_cases.get("c") or {}).get("driver_bit_line_low_v"),
            "write1_ldrv_v": (nc_cases.get("d") or {}).get("driver_bit_line_low_v"),
            "write0_flipped_within_pulse": (nc_cases.get("c") or {}).get("flipped_within_pulse"),
            "write1_flipped_within_pulse": (nc_cases.get("d") or {}).get("flipped_within_pulse"),
            "provenance": nc_prov,
            "detail_file": "negctl_write.json",
        },
        "shared_preb_access_half_select": {
            "corner_count": ac_res["corner_count"],
            "all_pass": ac_res["all_pass"],
            "failing_corners": ac_res["failing_corners"],
            **{k: ac_res[k] for k in ("expected_corner_count", "passing_corner_count", "report_status", "missing_errored_or_failing")},
            "issue_43_comparison": ac_cmp,
            "provenance": ac_prov,
            "detail_file": "access_shared_preb.json",
        },
        "provisional_25mv_band_assessment": assessment,
        "macro_port_coverage": {
            "claimed": False,
            "current_bench_scope": "sim/array/bench_access.cir exercises 1 real bit slice (XS[0]) with 31 dummy load slices at schematic level",
            "requirement": "Any macro-port coverage claim requires complementary 32-bit writes through the macro ports (design/macro/macro.spice) and readback of both the addressed word and preloaded neighbors after each write at every claimed corner",
            "statement": (
                "No macro-port coverage is claimed by this record. sim/array/bench_access.cir exercises one real data slice "
                "(XS[0]) plus dummy loads for slices 1..31; any macro-port coverage claim requires complementary 32-bit writes "
                "through design/macro/macro.spice and readback of both the addressed word and preloaded neighbors after each "
                "write at every claimed corner."
            ),
        },
        "not_established": [
            "end-to-end extracted macro write-path PEX (follows #107 control/data routing, #108 external pin routing, and #30 full macro LVS)",
            "macro-port full-word complementary 32-bit write and neighbor readback across claimed corners",
            "per-pair precharge hold >= 0.6 V on the shared-PRE_B macro access bench (unselected BL collapses to ~0 V during ~3 ns WL)",
            "statistical mismatch write-margin signoff across PVT (#359)",
        ],
    }
    (rec / "record.json").write_text(json.dumps(record, indent=2) + "\n")
    (rec / "SUMMARY.md").write_text(_render_summary_md(record, paired_doc, ac_cmp))


def main() -> int:
    a = sys.argv[1:]
    if not a:
        print("usage: write_signoff.py verify-pex | gen-pex-bench <rec> | process-pex-waveforms <rep> <rec> | make-grid-requests <rec> | assemble-record <rec> <stamp> [new-output-dir]", file=sys.stderr)
        return 2
    if a[0] == "verify-pex":
        print(json.dumps(verify_extracted_bitcell(
            str(REPO / EXTRACTED_DUT_REL), str(REPO / LVS_BITCELL_REL),
            str(REPO / PEX_RECORD_REL), str(REPO / BITCELL_GDS_REL),
        ), indent=2))
    elif a[0] == "gen-pex-bench" and len(a) == 2:
        cmd_gen_pex_bench(a[1])
    elif a[0] == "process-pex-waveforms" and len(a) == 3:
        cmd_process_pex_waveforms(a[1], a[2])
    elif a[0] == "make-grid-requests" and len(a) == 2:
        cmd_make_grid_requests(a[1])
    elif a[0] == "assemble-record" and len(a) in (3, 4):
        cmd_assemble_record(*a[1:])
    else:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
