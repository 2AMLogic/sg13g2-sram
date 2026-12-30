#!/usr/bin/env python3
"""Bench generation, request generation and post-processing for sim/macro/run_macro.sh: the three
figures spec/area-pulse-power-decision.md leaves open for the 256 x 32 macro (#345): minimum
clock pulse, read/write energy per access and standby leakage, all recorded with no pass threshold.

Subcommands (reports are `klt sim` envelopes, plain or .json.gz):

  gen pulse_high|pulse_low|energy|leak_zeros|leak_one1|leak_ones <design/macro/macro.spice> <out.cir> [--check]
      Write the bench's circuit body from the macro's own top-level connectivity (the DUT is
      array_post.dut_lines, the representative macro of sim/array/bench_access.cir); with --check,
      exit 1 if the committed file differs from what would be generated.
  request <kind> <out.json> [--typical] [--probe] [--netlist PATH]
      The `klt sim` request: the spec's 45-corner grid (5 process x 3 supply x 3 temperature,
      spec/sram.md), or with --typical the single point mos_tt / 1.20 V / 25 C. --probe writes a
      three-nanosecond deck-validation request (one corner, every measurement form of the kind).
  check <kind> <report> [--typical]
      Exit 1 unless the report holds exactly the expected corners, the kind's bench and measurements.
  pulse <report> high|low <label>
      Minimum clock pulse per corner from one sweep's report.
  energy <report> <leak_zeros report> <leak_one1 report> <label>
      Energy per access per corner, standby-subtracted with the same corner and stored pattern.
  leak <report> <label>
      Standby current and power per corner.
  low-breakdown <record-dir>
      Count corners by CLK-low sweep figure and by the number of write polarities with a measured
      wordline pulse at their own minimum. Requires a record with per-polarity pulse widths.
  table <record-dir>
      The per-corner table spec/area-pulse-power-decision.md carries (between its macro-figures
      markers); test_macro_post.py checks the spec still matches the latest record.

How the three figures are measured (each record repeats it):

- Minimum clock pulse. One CLK phase is swept over PULSE_GRID_NS while the other is held at a
  stated width (the high phase over CLK low = HIGH_SWEEP_LOW_NS; the low phase over CLK high =
  LOW_SWEEP_HIGH_NS, the 3 ns the access bench runs). CLK widths are 50 % to 50 %. Each grid
  width runs one write at the addressed cell followed by its readback in the next cycle at the
  same widths; the written value alternates 1, 0, 1, ... along the grid, so each width tests one
  write polarity and the read of it, and the state must change for both to pass (a stuck output
  or an unflipped cell cannot pass). The sweep opens with a reference read at CLK high 3 ns /
  low 2.5 ns that puts the start value on Q. A width passes when the cell flips and Q takes the
  written value; the corner's minimum is the smallest grid width at which both polarities are
  known to pass (the larger of the two per-polarity minima); the true minimum lies between it and
  the widest failing width below it. Monotone behaviour is assumed and checked per polarity.
- Energy per access. bench_energy.cir is bench_access.cir itself: the same six accesses at 8 ns.
  For each cycle the supply energy (`VDD x Isupply`, the current through the VDD source) is
  integrated over one clock period that opens 3.5 ns before the cycle's CLK edge, so it holds
  the cycle's own input transitions (3 ns before the edge), the access and the precharge
  recovery after the CLK fall. The settled standby power of the same corner and stored pattern
  (the `zeros` or `one1` leakage bench) times 8 ns is subtracted.
- Standby leakage, the record's procedure: the stated pattern is set, CLK is low with CEN high
  so the enable latch takes the inactive value, CLK rises once (2 ns) and stays high with all
  inputs static; the supply current is the charge through VDD over LEAK_WINDOW_NS divided by its
  duration, once the clock and latch transients have settled.

DUT scope of all three (bench_access.cir's representative macro): the real address latch, control,
row decoder, data latch and out latch, bit slice 0 (2 bit-line pairs x 128 cells with precharge,
mux, sense amp and write driver), and the other 31 I/O as load only (31 dummy slices on private
bit lines, 62 bitcells on the selected wordline). One rail; schematic level, no wire parasitics.
That is not the whole 256 x 32 array: the other 31 bit slices' cells are not in it.

A corner with a missing or non-numeric measurement is recorded as failing or unmeasured, never
dropped. Everything printed is labelled `simulated`. No pass threshold is applied anywhere.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "array"))
sys.path.insert(0, str(HERE.parent / "lib" / "common"))
import array_post as ap  # noqa: E402  (the access bench's constants, DUT block and verdicts)
from post_common import base_request, load_report  # noqa: E402

PROCESS = ap.PROCESS
SUPPLY_V = ap.SUPPLY_V
TEMP_C = ap.TEMP_C

EDGE_NS = 0.1            # CLK and input edge time (0 % to 100 %), as bench_access.cir
E_FIRST_NS = 2.0         # CLK rising 50 % point of the first cycle; CLK low before it
W_REF_NS = 3.0           # reference CLK high: the access bench's width, read in the sweep's first cycle
L_REF_NS = 2.5           # CLK low after the reference read and after every cycle of the high sweep
HIGH_SWEEP_LOW_NS = 2.5  # the high-phase sweep holds CLK low here
LOW_SWEEP_HIGH_NS = 3.0  # the low-phase sweep holds CLK high here
T_INPUT_NS = 0.3         # inputs switch this long after CLK has fully fallen (in the CLK-low phase)
T_SAMPLE_NS = 0.2        # Q and the cell are sampled this long before the next CLK edge
T_TAIL_NS = 0.5          # simulated time after the last cycle
PULSE_GRID_NS = [round(0.3 * 1.2 ** k, 3) for k in range(14)]   # 0.300 .. 3.210 ns, ratio 1.2

ENERGY_LEAD_NS = 3.5     # an access's energy window opens this long before its CLK edge
ENERGY_PERIOD_NS = ap.ACCESS_PERIOD_NS
ENERGY_PATTERN = {"write1": "zeros", "read1": "one1", "write0": "one1", "read0": "zeros",
                  "write1b": "zeros", "read1b": "one1"}   # stored pattern before each access
ENERGY_READ_CYCLES = ("read0", "read1b")
ENERGY_WRITE_CYCLES = ("write0", "write1b")               # the first write's window holds the start-up

REPO = Path(__file__).resolve().parents[2]

LEAK_CLK_RISE_NS = 2.0   # CLK rises once here (50 % point) and stays high
LEAK_T_END_NS = 38.0
# the standby figure is the last window; it counts only where the window before it agrees (supply power settled)
LEAK_PREV_WINDOW_NS = (22.0, 30.0)
LEAK_WINDOW_NS = (30.0, 38.0)
LEAK_SETTLE_REL_TOL = 0.01
PATTERNS = {
    "leak_zeros": "every cell holds 0",
    "leak_one1": "every cell holds 0 except the addressed cell (word 0x5A, bit 0), which holds 1",
    "leak_ones": "every cell holds 1",
}
KINDS = ("pulse_high", "pulse_low", "energy", *PATTERNS)


# --- schedule ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class Cycle:
    kind: str     # "init" (reference read of the start value), "write" or "read"
    value: int    # written value, or the value a read expects
    high: float   # CLK high, 50 % to 50 % (ns)
    low: float    # the following CLK low, 50 % to 50 % (ns)
    edge: float   # CLK rising 50 % point (ns)


def grid_times(cycles: list[Cycle]) -> tuple[list[float], list[float], list[float], float]:
    """(fall 50 % points, input-switch times, Q/cell sample times, end of the transient), all ns."""
    falls, inputs, samples = [], [], []
    for k, c in enumerate(cycles):
        falls.append(round(c.edge + c.high, 6))
        if k:
            inputs.append(round(falls[k - 1] + EDGE_NS / 2 + T_INPUT_NS, 6))
        samples.append(round(c.edge + c.high + c.low - T_SAMPLE_NS, 6))
    end = round(cycles[-1].edge + cycles[-1].high + cycles[-1].low + T_TAIL_NS, 6)
    return falls, inputs, samples, end


def sweep_schedule(sweep: str) -> list[Cycle]:
    """The cycles of one sweep, in order: the reference read, then (write, readback) per grid width."""
    cycles = [Cycle("init", 0, W_REF_NS, L_REF_NS, E_FIRST_NS)]
    edge = E_FIRST_NS + W_REF_NS + L_REF_NS
    for k, w in enumerate(PULSE_GRID_NS):
        value = 1 - (k % 2)
        for kind in ("write", "read"):
            high, low = (w, HIGH_SWEEP_LOW_NS) if sweep == "high" else (LOW_SWEEP_HIGH_NS, w)
            cycles.append(Cycle(kind, value, high, low, round(edge, 6)))
            edge += high + low
    return cycles


def _t(x: float) -> str:
    return f"{x:.4f}".rstrip("0").rstrip(".") + "n"


def _pwl(points: list[tuple[float, float]]) -> str:
    return "PWL(" + " ".join(f"{_t(t)} {v:g}" for t, v in points) + ")"


# --- bench generation ----------------------------------------------------------------------------

def _supply_lines() -> list[str]:
    return ["Vdd vdd 0 DC 1.2",
            "* the macro's VSS port is a net named VSS, not node 0",
            "Vvss VSS 0 DC 0",
            "* thresholds that follow the supply corner",
            "Bthr9 thr9 0 V = 0.9*v(vdd)",
            "Bthr5 thr5 0 V = 0.5*v(vdd)",
            "Bthr1 thr1 0 V = 0.1*v(vdd)"]


def _clk_lines(cycles: list[Cycle]) -> list[str]:
    pts: list[tuple[float, float]] = [(0.0, 0.0)]
    for c in cycles:
        pts += [(c.edge - EDGE_NS / 2, 0.0), (c.edge + EDGE_NS / 2, 1.0),
                (c.edge + c.high - EDGE_NS / 2, 1.0), (c.edge + c.high + EDGE_NS / 2, 0.0)]
    end = grid_times(cycles)[3]
    pts.append((end, 0.0))
    return ["* clock: unit pulse x VDD, widths 50 % to 50 %",
            f"Vpclk pclk 0 {_pwl(pts)}",
            "Bclk CLK 0 V = v(pclk)*v(vdd)",
            "Bclkm clkm 0 V = v(CLK)"]


def _input_lines(cycles: list[Cycle]) -> list[str]:
    _, inputs, _, end = grid_times(cycles)
    out = ["Bcen CEN 0 V = 0"]
    for name, initial, level in (("pgw", 1, lambda c: 0 if c.kind == "write" else 1),
                                 ("pd0", 0, lambda c: c.value if c.kind == "write" else None)):
        pts, prev = [(0.0, initial)], initial
        for k in range(1, len(cycles)):
            v = level(cycles[k])
            if v is not None and v != prev:
                pts += [(inputs[k - 1], prev), (inputs[k - 1] + EDGE_NS, v)]
                prev = v
        pts.append((end, prev))
        out.append(f"V{name} {name} 0 {_pwl(pts)}")
    out += ["Bgwen GWEN 0 V = v(pgw)*v(vdd)", "Bwen  WEN  0 V = v(pgw)*v(vdd)",
            "Bd0 D[0] 0 V = v(pd0)*v(vdd)"]
    out += [f"Bd{k} D[{k}] 0 V = 0" for k in range(1, 32)]
    out += [f"Ba{k} A[{k}] 0 V = {'v(vdd)' if ap._bit(ap.ACCESS_ADDRESS, k) else '0'}" for k in range(8)]
    return out


def _state_fn(kind: str):
    row, col = ap.ACCESS_ROW, 0
    if kind == "leak_ones":
        return lambda pair, index: 1
    if kind == "leak_one1":
        return lambda pair, index: 1 if (pair == "xa0" and index == row) else 0
    return None


def gen_bench(kind: str, macro_spice: str) -> str:
    top = ap.macro_top_lines(macro_spice)
    L: list[str] = []
    a = L.append
    a0 = ap.ACCESS_ADDRESS
    if kind == "energy":
        a("* Energy-per-access bench: the access-time bench itself, measured for supply energy (circuit body")
        a("* for `klt sim`; no .control/.end). GENERATED by `macro_post.py gen energy`; run_macro.sh fails if")
        a("* this file is stale.")
        a("*")
        a("* The circuit is sim/array/bench_access.cir verbatim: the representative macro (real address latch,")
        a("* control, row decoder, data latch and out latch, bit slice 0, the other 31 I/O as load) driven")
        a("* through its six accesses (write 1, read, write 0, read, write 1, read) at 0x%02X, 8 ns period, CLK" % a0)
        a("* high 3 ns, inputs changing 3 ns before each edge. The request adds one `energy` measurement per")
        a("* cycle (VDD source, window = one period opening %.1f ns before the cycle's CLK edge) beside the" % ENERGY_LEAD_NS)
        a("* access bench's own measurements; the standby subtraction is done by `macro_post.py energy`.")
        a(".include ../array/bench_access.cir")
        return "\n".join(L) + "\n"
    if kind in PATTERNS:
        n_cells = 2 * 128 + ap.N_DUMMY_WL_CELLS
        a("* Standby-leakage bench: the record's procedure (circuit body for `klt sim`; no .control/.end).")
        a("* GENERATED by `macro_post.py gen %s` from the top-level instances of design/macro/macro.spice;" % kind)
        a("* run_macro.sh fails if this file is stale.")
        a("*")
        a("* DUT: the representative macro of sim/array/bench_access.cir (same instances, loads and monitors):")
        a("* real address latch, control, row decoder, data latch and out latch (full 32-bit banks), bit slice 0")
        a("* (2 bit-line pairs x 128 cells, precharge, mux, sense amp, write driver), the other 31 I/O as load")
        a(f"* only ({ap.N_DUMMY_SLICES} dummy slices on private bit lines, {ap.N_DUMMY_WL_CELLS} bitcells on the selected wordline).")
        a("* One rail VDD/VSS; schematic level, no wire parasitics. Supply current = current through VDD.")
        a("*")
        a("* Stored pattern: %s. %d cells in all; the other 31 bit slices of the 256 x 32 macro are not" % (PATTERNS[kind], n_cells))
        a("* in the DUT, so this is not the whole macro's leakage.")
        a("*")
        a("* Procedure: CLK low with CEN high (GWEN = WEN high, D = 0, address 0x%02X static), so the enable latch" % a0)
        a(f"* takes the inactive value; CLK rises once at {_t(LEAK_CLK_RISE_NS)} and stays high; inputs never move. The")
        a("* request integrates the VDD source charge over the settled window and divides by its length.")
        a(".include ../../design/macro/macro.spice")
        a("")
        L += _supply_lines()
        a("* clock: one rising edge, then high")
        a(f"Vpclk pclk 0 PWL(0 0 {_t(LEAK_CLK_RISE_NS - EDGE_NS / 2)} 0 {_t(LEAK_CLK_RISE_NS + EDGE_NS / 2)} 1 {_t(LEAK_T_END_NS)} 1)")
        a("Bclk CLK 0 V = v(pclk)*v(vdd)")
        a("Bclkm clkm 0 V = v(CLK)")
        a("* CEN high (inactive) from the start; GWEN = WEN high, D = 0")
        a("Bcen CEN 0 V = v(vdd)")
        a("Bgwen GWEN 0 V = v(vdd)")
        a("Bwen  WEN  0 V = v(vdd)")
        out = [f"Bd{k} D[{k}] 0 V = 0" for k in range(32)]
        out += [f"Ba{k} A[{k}] 0 V = {'v(vdd)' if ap._bit(a0, k) else '0'}" for k in range(8)]
        L += out
        L += ap.dut_lines(top, _state_fn(kind), PATTERNS[kind])
        a("* monitors (VCVS, no load) for the standby state: the latched enable and the control's ACT")
        a("Ecenl cenlm 0 CENL 0 1")
        a("Eact actm 0 xctl.act 0 1")
        return "\n".join(L) + "\n"
    sweep = "high" if kind == "pulse_high" else "low"
    cycles = sweep_schedule(sweep)
    end = grid_times(cycles)[3]
    swept, held = ("high", f"low held at {HIGH_SWEEP_LOW_NS:g} ns") if sweep == "high" else ("low", f"high held at {LOW_SWEEP_HIGH_NS:g} ns")
    a(f"* Minimum-clock-pulse bench, CLK {swept} phase sweep (circuit body for `klt sim`; no .control/.end).")
    a("* GENERATED by `macro_post.py gen %s` from the top-level instances of design/macro/macro.spice;" % kind)
    a("* run_macro.sh fails if this file is stale.")
    a("*")
    a("* DUT: the representative macro of sim/array/bench_access.cir (same instances, loads, monitors and start")
    a("* state): real address latch, control, row decoder, data latch and out latch (full 32-bit banks), bit")
    a("* slice 0 (2 bit-line pairs x 128 cells, precharge, mux, sense amp, write driver), the other 31 I/O as")
    a(f"* load only ({ap.N_DUMMY_SLICES} dummy slices on private bit lines, {ap.N_DUMMY_WL_CELLS} bitcells on the selected wordline).")
    a("* One rail VDD/VSS; schematic level, no wire parasitics. Every cell starts holding 0.")
    a("*")
    a(f"* CLK {swept} width is swept over {len(PULSE_GRID_NS)} grid points, {PULSE_GRID_NS[0]:g} to {PULSE_GRID_NS[-1]:g} ns in ratio-1.2")
    a(f"* steps, {held}. Widths are 50 % to 50 %; edges {EDGE_NS:g} ns. The sweep opens with a reference read of")
    a(f"* the start value at CLK high {W_REF_NS:g} ns / low {L_REF_NS:g} ns, then runs per grid width, ascending: one write at")
    a("* 0x%02X and its readback in the next cycle, at that width. The written value alternates 1, 0, 1, ... along" % a0)
    a("* the grid, so each width tests one write polarity and the read of it. CEN low; GWEN = WEN low in write")
    a("* cycles; D[0], GWEN and WEN switch %.1f ns after CLK has fully fallen, in the CLK-low phase; the address" % T_INPUT_NS)
    a("* never moves. The request samples Q[0] and the cell at the end of every cycle and the wordline edges in")
    a("* every write cycle (%d cycles, %.1f ns)." % (len(cycles), end))
    a(".include ../../design/macro/macro.spice")
    a("")
    L += _supply_lines()
    L += _clk_lines(cycles)
    L += _input_lines(cycles)
    a("")
    L += ap.dut_lines(top)
    return "\n".join(L) + "\n"


# --- requests ---------------------------------------------------------------------------------------

def _corners(typical: bool) -> dict:
    return ap._corners(typical)


def _meas(name: str, expr: str, at: float, unit: str = "V") -> dict:
    return ap._meas(name, expr, _t(at), unit)


def _when(name: str, a: str, b: str, edge: str, td: float) -> dict:
    return {"name": name, "unit": "s", "on_unreached": "null",
            "spice": f".meas tran {name} WHEN v({a})=v({b}) {edge}=1 TD={_t(td)}"}


def pulse_measurements(sweep: str) -> list[dict]:
    cycles = sweep_schedule(sweep)
    _, _, samples, _ = grid_times(cycles)
    m = [{"name": "vdd_check", "unit": "V", "spice": ".meas tran vdd_check FIND par('v(vdd)') AT=1n"}]
    for k, c in enumerate(cycles):
        m.append(_meas(f"q{k}", "v(q0m)", samples[k]))
        m.append(_meas(f"c{k}", "v(cq)-v(cqb)", samples[k]))
        if c.kind != "read":
            m += [_when(f"wr{k}", "wl45m", "thr5", "RISE", c.edge - 0.5),
                  _when(f"wf{k}", "wl45m", "thr5", "FALL", c.edge - 0.5)]
    return m


def energy_measurements() -> list[dict]:
    m = list(ap.access_measurements())
    for cyc in ap.ACCESS_CYCLES:
        e = ap.ACCESS_EDGES_NS[cyc]
        m.append({"name": f"e_{cyc}", "unit": "J",
                  "energy": {"source": "vdd", "voltage": "v(vdd)",
                             "from": _t(e - ENERGY_LEAD_NS), "to": _t(e - ENERGY_LEAD_NS + ENERGY_PERIOD_NS)}})
    return m


def leak_measurements() -> list[dict]:
    a, b = LEAK_WINDOW_NS
    return [{"name": "vdd_check", "unit": "V", "spice": ".meas tran vdd_check FIND par('v(vdd)') AT=1n"},
            _meas("clkm_end", "v(clkm)", LEAK_T_END_NS - 1.0),
            _meas("cenl_end", "v(cenlm)", LEAK_T_END_NS - 1.0),
            _meas("act_end", "v(actm)", LEAK_T_END_NS - 1.0),
            {"name": "e_sb", "unit": "J",
             "energy": {"source": "vdd", "voltage": "v(vdd)", "from": _t(a), "to": _t(b)}},
            {"name": "e_sb_prev", "unit": "J",
             "energy": {"source": "vdd", "voltage": "v(vdd)",
                        "from": _t(LEAK_PREV_WINDOW_NS[0]), "to": _t(LEAK_PREV_WINDOW_NS[1])}}]


def _analysis(kind: str) -> dict:
    if kind in ("pulse_high", "pulse_low"):
        return {"kind": "tran", "args": f"50p {_t(grid_times(sweep_schedule(kind[6:]))[3])} 0 50p"}
    if kind == "energy":
        return {"kind": "tran", "args": f"50p {_t(ap.ACCESS_T_STOP_NS)} 0 50p"}
    return {"kind": "tran", "args": f"50p {_t(LEAK_T_END_NS)} 0 50p"}


def _measurements(kind: str) -> list[dict]:
    if kind in ("pulse_high", "pulse_low"):
        return pulse_measurements(kind[6:])
    if kind == "energy":
        return energy_measurements()
    return leak_measurements()


def _retime(measurements: list[dict]) -> list[dict]:
    """The real measurement list retimed into the 3 ns probe transient: every AT and TD at 1.5 ns
    (after the first CLK edge at 2 ns less the card's lead), every energy window 0.5 to 2.5 ns. The
    cards keep their nodes, sources and forms, so a node a card cannot read fails the probe too."""
    out = []
    for m in measurements:
        m = json.loads(json.dumps(m))
        if "spice" in m:
            m["spice"] = re.sub(r"\b(AT|TD)=\S+", r"\1=1.5n", m["spice"])
        if "energy" in m:
            m["energy"]["from"], m["energy"]["to"] = "0.5n", "2.5n"
        out.append(m)
    return out


def make_request(kind: str, typical: bool = False, probe: bool = False) -> dict:
    # 3400 s: the sweep unit is the longest (about 115 ns of transient); the fleet's whole-job ceiling is
    # 3600 s and a single unit's serial bound (timeout + 120 s) must fit under it.
    timeout = 3400 if kind in ("pulse_high", "pulse_low") else 1800
    units = 15   # 45 corners as 3 jobs: every unit of a job runs at once on a 16-or-more-worker instance
    if probe:
        req = base_request({"process": ["mos_tt"], "supply_v": {"vdd": [1.2]}, "temperature_c": [25]},
                          f"bench_{kind}.cir", {"kind": "tran", "args": "50p 3n 0 50p"},
                          _retime(_measurements(kind)), timeout_s=300)
        return req
    req = base_request(_corners(typical), f"bench_{kind}.cir", _analysis(kind), _measurements(kind), timeout_s=timeout)
    # batch.capacity_wait_s is the in-request form of `--wait-for-capacity` (run_macro.sh passes both);
    # max_units_per_job keeps a sharded job's units concurrently runnable and well inside the fleet's
    # whole-job ceiling.
    req["batch"] = {"capacity_wait_s": 600, "max_units_per_job": units}
    return req


# --- verdicts -------------------------------------------------------------------------------------------

def _meas_dict(corner: dict) -> dict:
    """{measurement: value}; an `energy` entry also exposes its sibling as <name>__net / __gross /
    __recovered / __charge (joules, joules, joules, coulombs)."""
    out = {}
    for x in corner.get("measurements", []):
        out[x["name"]] = x["value"]
        for k in ("net", "gross", "recovered", "charge"):
            if isinstance(x.get("energy"), dict):
                out[f"{x['name']}__{k}"] = x["energy"].get(k)
    return out


def _err(corner: dict) -> str:
    return "; ".join(d["message"] for d in corner.get("diagnostics", []))[:300] or "missing or non-numeric measurement"


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf")


def _level(v, vdd: float) -> int:
    """+1 above 90 % of VDD, -1 below 10 %, 0 in between or not a number."""
    if not _num(v):
        return 0
    return 1 if v > 0.9 * vdd else -1 if v < 0.1 * vdd else 0


def _diff_level(v, vdd: float) -> int:
    """A cell differential Q - QB: +1 above +90 % of VDD, -1 below -90 %, 0 otherwise."""
    if not _num(v):
        return 0
    return 1 if v > 0.9 * vdd else -1 if v < -0.9 * vdd else 0


def _edge_in_cycle(t_s, edge_ns: float, sample_ns: float):
    """A WHEN crossing (s) counts only inside its own cycle, from 0.5 ns before the CLK edge to the
    Q/cell sample; a cycle whose wordline never reached 50 % reports the next cycle's crossing
    instead (the card has no upper bound), which is None here."""
    if not _num(t_s):
        return None
    return t_s if edge_ns - 0.5 <= t_s * 1e9 <= sample_ns else None


# The shortest CLK-low phase in which an input transition (starting EDGE_NS / 2 + T_INPUT_NS after the
# CLK fall's 50 % point, EDGE_NS long) has finished before the next CLK edge starts to rise.
MIN_STIMULUS_LOW_NS = EDGE_NS + T_INPUT_NS + EDGE_NS


def stimulus_valid(sweep: str, k: int) -> bool:
    """Whether grid point k of a sweep had both operations' inputs in place before their sampling edge.
    The write's inputs switch in the low phase before it (the previous point's width), the read's in
    the write's own low phase."""
    cycles = sweep_schedule(sweep)
    return all(cycles[c - 1].low >= MIN_STIMULUS_LOW_NS - 1e-9 for c in (1 + 2 * k, 2 + 2 * k))


def demonstrated_failure(row: dict, vdd: float) -> bool:
    """True when a per-width row shows a failure, not merely no pass: the cell does not hold the written value, or
    Q[0] is not on the expected value. An "unverified" read is unknown, and `write_ok` False alone is not enough:
    a cell that already held the value (after an earlier failed write) is not shown to have failed."""
    s = 1 if row["polarity"] == 1 else -1
    return _diff_level(row["cell_after_write_v"], vdd) != s or row["read"] == "fail"


def verdict_pulse(m: dict, sweep: str) -> dict:
    """Per-corner minimum clock pulse from a {measurement: value} dict of one sweep."""
    cycles = sweep_schedule(sweep)
    samples = grid_times(cycles)[2]
    error = {"error": "missing or non-numeric measurement", "min_pulse_ns": None, "pass_at_reference": False}
    try:
        vdd = m["vdd_check"]
        if not _num(vdd):
            return error
        # every voltage sample is mandatory: a missing one is an unmeasured corner, never a failing width
        # (only the wordline crossings wr*/wf* may be unreached)
        bad = [f"{p}{k}" for k in range(len(cycles)) for p in ("q", "c") if not _num(m[f"{p}{k}"])]
        if bad:
            return dict(error, error=f"missing or non-numeric voltage sample: {', '.join(bad[:6])}")
        per_width = []
        for k, w in enumerate(PULSE_GRID_NS):
            wk, rk = 1 + 2 * k, 2 + 2 * k
            p = cycles[wk].value
            s = 1 if p == 1 else -1
            before = m[f"c{wk - 1}"]
            write_ok = _diff_level(before, vdd) == -s and _diff_level(m[f"c{wk}"], vdd) == s
            q_before, q_after = _level(m[f"q{wk}"], vdd), _level(m[f"q{rk}"], vdd)
            # the read is verified only when Q took the value it did not hold before; Q already on the
            # expected value (after an earlier failed read left it there) cannot be told from a stuck output
            read = "verified" if q_before == -s and q_after == s else "unverified" if q_after == s else "fail"
            read_ok = read == "verified"
            row = {"clk_ns": w, "polarity": p, "cell_before_v": before, "cell_after_write_v": m[f"c{wk}"],
                   "q_before_read_v": m[f"q{wk}"], "q_after_read_v": m[f"q{rk}"], "read": read,
                   "write_ok": bool(write_ok), "read_ok": bool(read_ok), "pass": bool(write_ok and read_ok),
                   "stimulus_valid": stimulus_valid(sweep, k)}
            wr = _edge_in_cycle(m.get(f"wr{wk}"), cycles[wk].edge, samples[wk])
            wf = _edge_in_cycle(m.get(f"wf{wk}"), cycles[wk].edge, samples[wk])
            row["wl_rise_after_clk_ns"] = round((wr - cycles[wk].edge * 1e-9) * 1e9, 4) if _num(wr) else None
            row["wl_width_ns"] = round((wf - wr) * 1e9, 4) if _num(wr) and _num(wf) and wf > wr else None
            per_width.append(row)
    except (KeyError, TypeError):
        return error
    wr0 = _edge_in_cycle(m.get("wr0"), E_FIRST_NS, samples[0])
    wf0 = _edge_in_cycle(m.get("wf0"), E_FIRST_NS, samples[0])
    ref = {"clk_high_ns": W_REF_NS, "clk_low_ns": L_REF_NS,
           "read_ok": _level(m["q0"], vdd) == -1 and _diff_level(m["c0"], vdd) == -1,
           "wl_rise_after_clk_ns": round((wr0 - E_FIRST_NS * 1e-9) * 1e9, 4) if _num(wr0) else None,
           "wl_width_ns": round((wf0 - wr0) * 1e9, 4) if _num(wr0) and _num(wf0) else None}
    mins, nonmono = {}, []
    for p in (1, 0):
        idx = [k for k, row in enumerate(per_width) if row["polarity"] == p]
        idx = [k for k in idx if per_width[k]["stimulus_valid"]]     # an invalid point bounds nothing
        fails = [k for k in idx if not per_width[k]["pass"]]
        if len(fails) == len(idx):
            mins[p] = None
            continue
        if fails and any(per_width[k]["pass"] for k in idx if k < max(fails)):
            nonmono.append(p)          # a tested width passed below a later failure
        above = [k for k in idx if k > max(fails)] if fails else idx
        mins[p] = min(above) if above else None   # None: the widest tested width fails
    both = [mins[p] for p in (1, 0) if mins[p] is not None]
    out = {"clk_phase_swept": sweep, "other_phase_ns": HIGH_SWEEP_LOW_NS if sweep == "high" else LOW_SWEEP_HIGH_NS,
           "grid_ns": list(PULSE_GRID_NS), "reference": ref, "pass_at_reference": bool(ref["read_ok"]),
           "per_width": per_width,
           "min_pulse_write1_read1_ns": PULSE_GRID_NS[mins[1]] if mins[1] is not None else None,
           "min_pulse_write0_read0_ns": PULSE_GRID_NS[mins[0]] if mins[0] is not None else None,
           "non_monotonic_polarities": nonmono}
    if len(both) == 2:
        k = max(mins[1], mins[0])
        usable = [i for i in range(k) if per_width[i]["stimulus_valid"]]
        failing_below = [i for i in usable if not per_width[i]["pass"]]
        shown = [i for i in usable if demonstrated_failure(per_width[i], vdd)]
        # each polarity needs its own in-cycle wordline rise and fall at its own minimum: a measured pulse on one
        # polarity says nothing about the other
        wl_at = {p: per_width[mins[p]]["wl_width_ns"] for p in (1, 0)}
        out.update(min_pulse_ns=PULSE_GRID_NS[k],
                   # the lower bound the sweep supports (either polarity: both must pass); the next field also counts
                   # widths that are only unverified
                   largest_demonstrated_failure_ns=PULSE_GRID_NS[max(shown)] if shown else None,
                   largest_failing_below_min_ns=PULSE_GRID_NS[max(failing_below)] if failing_below else None,
                   at_grid_lower_end=not failing_below,   # nothing fails below it among the valid points
                   wl_width_at_min_ns=per_width[k]["wl_width_ns"] if all(_num(v) for v in wl_at.values()) else None,
                   wl_width_at_min_write1_ns=wl_at[1], wl_width_at_min_write0_ns=wl_at[0],
                   wl_rise_after_clk_at_min_ns=per_width[k]["wl_rise_after_clk_ns"])
    else:
        why = []
        for p, name in ((1, "write-1"), (0, "write-0")):
            if mins[p] is not None:
                continue
            rows = [r for r in per_width if r["polarity"] == p and r["stimulus_valid"]]
            if not rows[-1]["pass"] and any(r["pass"] for r in rows):
                why.append(f"{name} passes at a narrower width but fails at the widest tested one, {rows[-1]['clk_ns']} ns")
            elif any(r["write_ok"] and r["read"] == "unverified" for r in rows):
                why.append(f"{name} with readback is not verified at any grid width: its readback cannot be told "
                           "from a stuck output because Q already held the read value after the earlier failed reads "
                           f"(the write itself passes from {min(r['clk_ns'] for r in rows if r['write_ok'])} ns)")
            else:
                why.append(f"{name} does not complete at any grid width")
        out.update(min_pulse_ns=None, note="no grid width verifies both polarities at this corner: " + "; ".join(why))
    return out


def expected_corner_ids(typical: bool = False) -> set[str]:
    c = _corners(typical)
    return {f"{p}/{v:.3f}V/{t:g}C" for p in c["process"] for v in c["supply_v"]["vdd"] for t in c["temperature_c"]}


def check_report(rep: dict, kind: str, typical: bool = False) -> list[str]:
    """Why `rep` cannot be used as the `kind` report of a grid (or --typical) record; [] if it can:
    it must hold exactly the expected corner IDs, once each, have simulated bench_<kind>.cir, and
    carry every measurement the kind's request asks for."""
    problems = []
    ids = [c.get("corner_id") for c in rep.get("corners", [])]
    want = expected_corner_ids(typical)
    if set(ids) != want or len(ids) != len(want):
        missing, extra = sorted(want - set(ids)), sorted(str(i) for i in set(ids) - want)
        problems.append(f"{kind}: {len(ids)} corners, expected {len(want)} "
                        f"(missing {missing[:5]}, unexpected {extra[:5]}, duplicates {len(ids) - len(set(ids))})")
    paths = [i.get("path", "") for i in rep.get("environment", {}).get("netlist_closure", [])]
    if f"sim/macro/bench_{kind}.cir" not in paths:
        problems.append(f"{kind}: the report did not simulate sim/macro/bench_{kind}.cir")
    names = {x["name"] for c in rep.get("corners", []) for x in c.get("measurements", [])}
    lacking = sorted({m["name"] for m in _measurements(kind)} - names)
    if kind == "energy":     # reports made before the half-select monitors carry none (see cmd_energy)
        lacking = [n for n in lacking if not n.startswith(("hs_", "twl_fall_"))]
    if lacking:
        problems.append(f"{kind}: the report has no measurement {lacking[:5]}")
    return problems


def _corner_values(corner: dict) -> tuple[dict, str | None]:
    """The corner's measurements, or why none of them may be graded: a simulator error is honored."""
    if corner.get("status") == "error":
        return {}, "simulator reported an error: " + _err(corner)
    m = _meas_dict(corner)
    return m, None if m else _err(corner)


def cmd_pulse(report: str, sweep: str, label: str) -> dict:
    rep = load_report(report)
    out = {"label": label, "kind": "simulated", "clk_phase_swept": sweep, "grid_ns": list(PULSE_GRID_NS),
           "other_phase_ns": HIGH_SWEEP_LOW_NS if sweep == "high" else LOW_SWEEP_HIGH_NS,
           "definition": "smallest grid CLK width at which a write at the addressed cell and its readback in the "
                         "next cycle (same widths) both pass, for both write polarities; a width passes when the "
                         "cell flips to the written value and Q[0] takes it (90 % / 10 % of VDD, state must change)",
           "corners": []}
    for c in rep["corners"]:
        entry = {"corner_id": c["corner_id"], "klt_status": c["status"]}
        m, why = _corner_values(c)
        if why:
            entry.update(error=why, min_pulse_ns=None, pass_at_reference=False)
        else:
            entry.update(verdict_pulse(m, sweep))
        out["corners"].append(entry)
    return _finish(out)


def verdict_leak(m: dict) -> dict:
    error = {"error": "missing or non-numeric measurement", "standby_power_nw": None, "in_standby_state": False}
    try:
        vdd = m["vdd_check"]
        e = m["e_sb"]
        if not all(_num(m[k]) for k in ("vdd_check", "e_sb", "e_sb_prev", "e_sb__charge", "clkm_end", "cenl_end", "act_end")):
            return error
    except (KeyError, TypeError):
        return error
    dur = LEAK_WINDOW_NS[1] - LEAK_WINDOW_NS[0]
    p_w, i_a = e / (dur * 1e-9), -m["e_sb__charge"] / (dur * 1e-9)   # SPICE current is positive into VDD
    state = (_level(m["clkm_end"], vdd) == 1 and _level(m["cenl_end"], vdd) == 1 and _level(m["act_end"], vdd) == -1)
    p_prev = m["e_sb_prev"] / ((LEAK_PREV_WINDOW_NS[1] - LEAK_PREV_WINDOW_NS[0]) * 1e-9)
    if abs(p_prev - p_w) > LEAK_SETTLE_REL_TOL * abs(p_w):
        # the standby state is still reported: an unsettled corner is not a corner outside standby
        return dict(error, in_standby_state=bool(state),
                    error=f"supply power not settled: {p_prev * 1e9:.4f} nW then {p_w * 1e9:.4f} nW in successive windows")
    return {"standby_current_a": i_a, "standby_power_w": p_w, "standby_power_nw": p_w * 1e9,
            "previous_window_power_nw": p_prev * 1e9,
            "clkm_end_v": m["clkm_end"], "cenl_end_v": m["cenl_end"], "act_end_v": m["act_end"],
            "in_standby_state": bool(state)}


def cmd_leak(report: str, label: str) -> dict:
    rep = load_report(report)
    out = {"label": label, "kind": "simulated", "window_ns": list(LEAK_WINDOW_NS),
           "definition": "Istandby = charge through the VDD source over the settled window / window; "
                         "Pstandby = VDD x Istandby (net energy / window)",
           "corners": []}
    for c in rep["corners"]:
        entry = {"corner_id": c["corner_id"], "klt_status": c["status"]}
        m, why = _corner_values(c)
        if why:
            entry.update(error=why, standby_power_nw=None, in_standby_state=False)
        else:
            entry.update(verdict_leak(m))
        out["corners"].append(entry)
    return _finish(out)


def cmd_energy(report: str, leak_zeros: str, leak_one1: str, label: str) -> dict:
    rep = load_report(report)
    sb = {}
    for path in (leak_zeros, leak_one1):
        for c in load_report(path)["corners"]:
            m, why = _corner_values(c)
            # the subtracted term is held to the same settling check as the leakage figure
            sb[(c["corner_id"], "zeros" if path == leak_zeros else "one1")] = \
                None if why else verdict_leak(m).get("standby_power_w")
    # records made before the access bench monitored the half-selected cell carry no hs_* cards
    measured = [x["name"] for x in rep.get("measurements", [])]
    measured += [x["name"] for c in rep["corners"] for x in c.get("measurements", [])]
    half_select = any(n.startswith(("hs_", "twl_fall_")) for n in measured)
    out = {"label": label, "kind": "simulated", "window_ns": ENERGY_PERIOD_NS, "lead_ns": ENERGY_LEAD_NS,
           "definition": "E = integral of VDD x Isupply over one clock period opening 3.5 ns before the access's CLK edge "
                         "(input transitions, access, precharge recovery) minus the settled standby power of the same "
                         "corner and stored pattern x 8 ns; read = mean of read0 and read1b, write = mean of write0 and write1b",
           "corners": []}
    for c in rep["corners"]:
        entry = {"corner_id": c["corner_id"], "klt_status": c["status"]}
        m, why = _corner_values(c)
        if why:
            entry.update(error=why, read_energy_j=None, write_energy_j=None)
        else:
            entry.update(verdict_energy(m, ap.verdict_access(m, half_select=half_select), {p: sb.get((c["corner_id"], p)) for p in ("zeros", "one1")}))
        out["corners"].append(entry)
    return _finish(out)


def verdict_energy(m: dict, access: dict, standby_w: dict) -> dict:
    row: dict = {"access_pass": bool(access.get("pass")), "per_access": {}}
    for cyc in ap.ACCESS_CYCLES:
        e = m.get(f"e_{cyc}")
        pat = ENERGY_PATTERN[cyc]
        p = standby_w.get(pat)
        net = e if _num(e) else None
        acc = None if net is None or not _num(p) else net - p * ENERGY_PERIOD_NS * 1e-9
        row["per_access"][cyc] = {"kind": "write" if cyc.startswith("write") else "read", "stored_pattern_before": pat,
                                  "net_energy_j": net, "standby_j": p * ENERGY_PERIOD_NS * 1e-9 if _num(p) else None,
                                  "access_energy_j": acc}
    row["access_checks"] = access.get("checks", {})
    row["read1_access_ns"], row["read0_access_ns"] = access.get("read1_access_ns"), access.get("read0_access_ns")
    row["write1_flip_after_clk_ns"], row["write0_flip_after_clk_ns"] = access.get("write1_flip_after_clk_ns"), access.get("write0_flip_after_clk_ns")
    for key, cycles in (("read_energy_j", ENERGY_READ_CYCLES), ("write_energy_j", ENERGY_WRITE_CYCLES)):
        vals = [row["per_access"][c]["access_energy_j"] for c in cycles if _num(row["per_access"][c].get("access_energy_j"))]
        row[key] = sum(vals) / len(vals) if vals and row["access_pass"] else None
        row[key + "_cycles_measured"] = len(vals)
        if len(vals) != len(cycles):     # a mean of one polarity is not the figure: both named cycles or none
            row[key] = None
            gap = [c for c in cycles if not _num(row["per_access"][c].get("access_energy_j"))]
            row["error"] = (row.get("error", "") + f"{key}: no standby-subtracted energy for {', '.join(gap)}; ").lstrip()
    return row


# --- the spec's per-corner table ------------------------------------------------------------------------

TABLE_BEGIN = "<!-- macro-figures:begin (sim/macro/macro_post.py table sim/macro/records/<UTC>) -->"
TABLE_END = "<!-- macro-figures:end -->"
CANDIDATE_LEAK_CORNER = "mos_ff/1.320V/125C"


def _f(v, scale: float = 1.0, nd: int = 3) -> str:
    return "—" if not _num(v) else f"{v * scale:.{nd}f}"


# A CLK-low minimum is a pulse width only where that corner's own record holds, for each write polarity, a
# wordline pulse measured inside the write cycle at that polarity's minimum (wl_width_at_min_ns is null
# otherwise: a rise and a later fall, both before the sample). Every other corner with a figure is marked.
NOT_ESTABLISHED_MARK = "†"


def _low_cell(v, wl_width_ns) -> str:
    t = _f(v)
    return f"{t} {NOT_ESTABLISHED_MARK}" if _num(v) and not _num(wl_width_ns) else t


def clk_low_breakdown(corners: list[dict]) -> str:
    """Count only corners with a CLK-low sweep figure, including figures without pulse evidence."""
    by_width = defaultdict(Counter)
    total = Counter()
    for corner in corners:
        width = corner["min_pulse_ns"]
        if not _num(width):
            continue
        polarities = sum(_num(corner[f"wl_width_at_min_write{p}_ns"]) for p in (0, 1))
        by_width[width][polarities] += 1
        total[polarities] += 1

    rows = ["| CLK-low sweep figure | Measured on both polarities | Measured on one polarity only | Measured on neither polarity |",
            "|---|---:|---:|---:|"]
    for width, counts in sorted(by_width.items()):
        rows.append(f"| {width:.3f} ns | {counts[2]} | {counts[1]} | {counts[0]} |")
    rows.append(f"| All corners with a figure | {total[2]} | {total[1]} | {total[0]} |")
    return "\n".join(rows)


def table(record_dir: str) -> str:
    """The per-corner table spec/area-pulse-power-decision.md carries, from one record directory; the
    same text test_macro_post.py checks the spec still matches (the latest record wins)."""
    L = lambda n: json.load(open(f"{record_dir}/{n}.json"))
    hi, lo, en = L("pulse_high"), L("pulse_low"), L("energy")
    lk = {p: L(f"leak_{p}") for p in ("zeros", "one1", "ones")}
    by = lambda d: {c["corner_id"]: c for c in d["corners"]}
    blo, ben, blk = by(lo), by(en), {p: by(d) for p, d in lk.items()}
    out = ["| Corner (process / VDD / temperature) | CLK high minimum | CLK low minimum | Wordline width at the minimum, high / low sweep | Read energy | Write energy | Standby power, zeros / one1 / ones |",
           "|---|---|---|---|---|---|---|"]
    for c in hi["corners"]:
        cid = c["corner_id"]
        a, b, e = c, blo.get(cid, {}), ben.get(cid, {})
        sb = " / ".join(_f((blk[p].get(cid) or {}).get("standby_power_nw"), 1.0, 2) for p in ("zeros", "one1", "ones"))
        out.append(f"| `{cid}` | {_f(a.get('min_pulse_ns'))} | {_low_cell(b.get('min_pulse_ns'), b.get('wl_width_at_min_ns'))} | "
                   f"{_f(a.get('wl_width_at_min_ns'))} / {_f(b.get('wl_width_at_min_ns'))} | "
                   f"{_f(e.get('read_energy_j'), 1e15, 1)} | {_f(e.get('write_energy_j'), 1e15, 1)} | {sb} |")
    missing = []
    for name, d, key in (("CLK high minimum", hi, "min_pulse_ns"), ("CLK low minimum", lo, "min_pulse_ns"),
                         ("read/write energy", en, "read_energy_j"), *((f"standby power, {p} pattern", d, "standby_power_nw") for p, d in lk.items())):
        for c in d["corners"]:
            if not _num(c.get(key)):
                missing.append(f"{name} at `{c['corner_id']}` ({c.get('error') or c.get('note') or 'not measured'})")
    out += ["", f"{NOT_ESTABLISHED_MARK} CLK low minimum not established as a pulse width: for at least one write polarity, no wordline rise and fall were both measured inside the write cycle at that polarity's own minimum (see the decision record, item 4)."]
    if missing:
        out += ["", "Corners without a figure, with the reason:", *[f"- {m}" for m in missing]]
    return "\n".join(out)


def closure_exceptions(record_dir: str, carry_dir: str, carried: list[str], repo: Path = REPO) -> list[dict]:
    """The carried record's `closure_exceptions` that still describe record_dir's reports: the report was carried,
    and both recorded hashes (simulated bytes, tree bytes) still hold. ValueError if any report names a repo file
    that differs from the tree and no kept exception explains it."""
    old = []
    if carry_dir and (Path(carry_dir) / "record.json").is_file():
        old = json.loads((Path(carry_dir) / "record.json").read_text()).get("closure_exceptions", [])
    kept, unexplained = [], []
    for kind in KINDS:
        for item in load_report(f"{record_dir}/reports/{kind}.json.gz")["environment"]["netlist_closure"]:
            if item["scope"] != "repo":
                continue
            now = hashlib.sha256((repo / item["path"]).read_bytes()).hexdigest()
            if now == item["sha256"]:
                continue
            want = (kind, item["path"], item["sha256"], now)
            match = [e for e in old if kind in carried
                     and (e["report"], e["path"], e["recorded_sha256"], e["tree_sha256"]) == want]
            if match:
                kept += match[:1]
            else:
                unexplained.append(f"{kind}: {item['path']}")
    if unexplained:
        raise ValueError(f"reports differ from the tree with no matching closure_exceptions: {unexplained}")
    return kept


def _finish(out: dict) -> dict:
    cs = out["corners"]
    out["corner_count"] = len(cs)
    out["unmeasured_corners"] = sorted(c["corner_id"] for c in cs if c.get("error"))
    return out


def main() -> int:
    a = sys.argv[1:]
    if not a:
        print(__doc__, file=sys.stderr)
        return 2
    if a[0] == "gen" and len(a) >= 4:
        text = gen_bench(a[1], a[2])
        if "--check" in a[4:]:
            if Path(a[3]).read_text() != text:
                print(f"macro_post.py: {a[3]} is stale against {a[2]} (regenerate: macro_post.py gen {a[1]})", file=sys.stderr)
                return 1
        else:
            Path(a[3]).write_text(text)
    elif a[0] == "request" and len(a) >= 3:
        parser = argparse.ArgumentParser(prog="macro_post.py request")
        parser.add_argument("--typical", action="store_true")
        parser.add_argument("--probe", action="store_true")
        parser.add_argument("--netlist")
        opts = parser.parse_args(a[3:])
        req = make_request(a[1], opts.typical, opts.probe)
        out = Path(a[2])
        if opts.netlist:
            # klt includes this spelling in the receipt used by --resume.
            bench = Path(opts.netlist)
            req["netlist"] = (os.path.relpath(bench.resolve(), out.parent.resolve())
                              if bench.is_absolute() else opts.netlist)
        out.write_text(json.dumps(req, indent=2) + "\n")
    elif a[0] == "pulse" and len(a) == 4:
        print(json.dumps(cmd_pulse(a[1], a[2], a[3]), indent=1))
    elif a[0] == "check" and len(a) >= 3:
        problems = check_report(load_report(a[2]), a[1], "--typical" in a[3:])
        for p in problems:
            print(f"macro_post.py: {p}", file=sys.stderr)
        return 1 if problems else 0
    elif a[0] == "leak" and len(a) == 3:
        print(json.dumps(cmd_leak(a[1], a[2]), indent=1))
    elif a[0] == "exceptions" and len(a) >= 3:
        try:
            print(json.dumps(closure_exceptions(a[1], a[2], a[3:])))
        except ValueError as exc:
            print(f"macro_post.py: {exc}", file=sys.stderr)
            return 1
    elif a[0] == "low-breakdown" and len(a) == 2:
        pulse_low = json.loads((Path(a[1]) / "pulse_low.json").read_text())
        try:
            print(clk_low_breakdown(pulse_low["corners"]))
        except KeyError as exc:
            print(f"Cannot report per-polarity pulse widths: {a[1]}/pulse_low.json lacks {exc}", file=sys.stderr)
            return 1
    elif a[0] == "table" and len(a) == 2:
        print(table(a[1]))
    elif a[0] == "energy" and len(a) == 5:
        print(json.dumps(cmd_energy(a[1], a[2], a[3], a[4]), indent=1))
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
