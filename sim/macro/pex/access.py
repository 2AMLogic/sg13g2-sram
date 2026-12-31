"""Paired read access and write completion on the full-word port stimulus."""

import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "sim/array"))
import word_readback as word

# At wa_t the latch still holds neighbor 0x58. Q[0] falls on reading 0x5A,
# then rises on reading the other mux address (0x5B). Lane 1's cell flips on both writes.
CELL = "xs[1].xa0."
ROWS = {
    "read0_clk_to_q_ns": ("wa_t", "qm0", "thr1", "FALL", "V(Q[0])", 0),
    "read1_clk_to_q_ns": ("wa_n0", "qm0", "thr9", "RISE", "V(Q[0])", 1),
    "write1_completion_ns": ("wa", "cq", "cqb", "RISE", "V(cell Q) - V(cell QB)", 1),
    "write0_completion_ns": ("wb", "cq", "cqb", "FALL", "V(cell Q) - V(cell QB)", 0),
}
CELL_NODES = [f"{CELL}{node}[{word.TARGET_ADDR >> 1}]" for node in ("q", "qb")]


def prepare(netlist, directory, side, probes, typical):
    """Stage identical sources, input slews, output loads, and initial states on the two DUTs."""
    bench = word.gen_bench(str(ROOT / word.MACRO_SPICE))
    header = next(line.split()[2:] for line in word.ap._join_continuations(netlist.read_text())
                  if line.lower().startswith(".subckt macro "))
    ports = word.macro_hierarchy(str(ROOT / word.MACRO_SPICE))["ports"].split()
    if sorted(ports) != sorted(header) or len(set(header)) != len(ports):
        raise ValueError("macro boundary pins differ from the schematic")
    lines = word.ap._join_continuations(bench)
    result, initialized = [], set()
    for line in lines:
        if line.startswith(".include "):
            line = ".include dut.spice"
        elif line.startswith(word.MACRO_INSTANCE + " "):
            line = word.ap._wrap(f"{word.MACRO_INSTANCE} {' '.join(header)} macro")
        elif side == "extracted" and line.startswith(".ic "):
            def storage(match):
                path = match[1]
                initialized.add(path)
                return "v(xu." + probes[path]["storage"] + ")"
            line = re.sub(r"v\(xu\.([^)]+)\)", storage, line)
        result.append(line)
    if side == "extracted" and (len(initialized) != 16384 or initialized != probes.keys()):
        raise ValueError("the extracted preload does not bind both storage nodes of every cell")

    q, qb = [probes[n]["storage"] if side == "extracted" else n for n in CELL_NODES]
    result += [f"Ecq cq 0 xu.{q} 0 1", f"Ecqb cqb 0 xu.{qb} 0 1",
               "Bthr1 thr1 0 V = 0.1*v(vdd)", "Bthr9 thr9 0 V = 0.9*v(vdd)",
               "Bthr5 thr5 0 V = 0.5*v(vdd)"]
    directory.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(netlist, directory / "dut.spice")
    (directory / "access.cir").write_text("\n".join(result) + "\n")

    # Default tolerances, 50 ps maximum step. No extrapolation from #373's relaxed pilot.
    req = word.make_request(typical=typical, netlist="access.cir", max_step_ps=50, profile=word.SIMLONG)
    for name, (cycle, a, b, edge, _, _) in ROWS.items():
        start = word.EDGES_NS[cycle]
        for suffix, left, right, direction in (("clk", "clk", "thr5", "RISE"), ("event", a, b, edge)):
            crossing = word.ap._when(name + "_" + suffix, left, right, direction, f"{start:g}n")
            req["measurements"].append({**crossing, "on_unreached": "null"})
        signal = f"v({a})" if name.startswith("read") else "v(cq)-v(cqb)"
        for suffix, when in (("before", start), ("after", word.sample_ns(cycle))):
            req["measurements"].append(word.ap._meas(name + "_" + suffix, signal, f"{when:g}n"))
    return req


def timing(corner, name, vdd):
    cycle, _, _, _, _, polarity = ROWS[name]
    raw = word.ap._meas_dict(corner)
    clk, event, before, after = (raw.get(name + "_" + k) for k in ("clk", "event", "before", "after"))
    start = word.EDGES_NS[cycle] * 1e-9
    end = word.sample_ns(cycle) * 1e-9
    in_cycle = (all(word.ap._num(v) for v in (event, clk))
                and start <= clk <= start + 0.1e-9 and clk < event <= end)
    value = (event - clk) * 1e9 if in_cycle else None
    direction = 1 if polarity else -1
    # Check both held levels as well as the direction/time of the crossing.
    if name.startswith("read"):
        level, swing = vdd / 2, 0.4 * vdd
    else:
        level, swing = 0, 0.9 * vdd
    states_valid = all(word.ap._num(v) for v in (before, after))
    passed = states_valid and direction * (before - level) < -swing and direction * (after - level) > swing
    if not states_valid or not word.ap._num(raw.get("vdd_check")) or abs(raw["vdd_check"] - vdd) > word.VDD_TOLERANCE_V:
        value = None
        status = "error"
    elif not passed:
        status = "fail"
    elif value is None:
        status = "error"
    else:
        status = "pass"
    return {"name": name, "value": value, "status": status, "unit": "ns",
            "clock_s": clk, "crossing_s": event, "before_v": before, "after_v": after}
