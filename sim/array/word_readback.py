#!/usr/bin/env python3
"""Full-word write and neighbor readback through the macro port (#373).

Subcommands (reports are `klt sim` envelopes, plain or .json.gz):

  gen-bench <design/macro/macro.spice> <out.cir> [--check]
      Write bench_word.cir from the macro's own hierarchy: the whole macro (32 real slices, one
      shared PRE_B) at the port, every cell started from a known state (.ic), two neighboring
      words preloaded, the target written with a mixed 32-bit pattern and then its complement,
      and all 32 Q pins sampled after every read. With --check, exit 1 if the committed file
      differs from what would be generated.
  request <out.json> [--netlist PATH] [--typical]
      The `klt sim` request: the spec's 45-corner grid, or the single point mos_tt / 1.20 V / 25 C.
      Also writes <out>.submission.json: the revision and the hash of the netlist and every file it
      includes, the request digest and the submitted stimulus. Refuses a tracked file that differs from HEAD.
  reduce <report> <label>
      Per corner, the expected and observed word of every read, named by its address.
  assemble-record <record-dir> <stamp>
      word_readback.json, negctl_word.json, record.json and SUMMARY.md from the record's reports.
      The revision comes from the submission files, and each report's netlist closure must match them.
      Archive the synchronous klt batch-receipt*.json files under receipts/word_grid/ and
      receipts/negctl_word/ to link each request to its reported jobs. Without receipts for
      every job, the integration cap is recorded as requested and its execution is unverified.

A word is read back through all 32 Q pins; bit k is Q[k] above half the supply. During every read D
is driven to the complement of the expected word, so a D-to-Q feedthrough cannot pass. Every read is graded
on its own: a word that differs from the expected one, or a pin short of 90 % of its rail, fails and
names the lanes; an absent sample never passes and stays distinct from a mismatch. Functional
readback alone establishes no analog margin.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "lib" / "common"))

import array_post as ap  # noqa: E402
import write_signoff as ws  # noqa: E402
from post_common import base_request, load_report, negctl_bench, parse_negctl_args, weaken  # noqa: E402

# bench_word.cir: cycles of 8 ns, CLK high 3 ns (the control timing bench_access.cir verified).
# Address, data and write controls change in the CLK-low phase (latches transparent), 3 ns before an edge.
PERIOD_NS = 8.0
HIGH_NS = 3.0
FIRST_EDGE_NS = 4.0
SETUP_NS = 3.0
SETUP_EDGE_NS = 0.1
SAMPLE_BEFORE_NEXT_NS = 1.0
# Integration cap. Functional readback only: no timing is measured. Not yet validated against a
# tighter cap: the campaign has not run.
MAX_STEP_PS = 500
N_BITS = 32
N_ROWS = 128
N_SLICES = 32
# A[7:1] selects the row, A[0] the column pair (0: SEL0 high).
TARGET_ADDR = 0x5A
PATTERN_A = 0xA5A55A5A
PATTERN_B = PATTERN_A ^ 0xFFFF_FFFF
# The other column-mux address on the selected row, and the row below it in the same column.
NEIGHBORS = ((0x5B, 0x3C3CC3C3), (0x58, 0x96966969))
CELL_LOW_V, CELL_HIGH_V = 0.3, 0.9
RAIL_FRACTION = 0.9
VDD_TOLERANCE_V = 0.001  # Absolute tolerance on the ideal supply sampled by vdd_check.
TIMEOUT_S = 3480
VERIFY, WRITE, READ = "verify", "write", "read"
STAGE = {"v": "preload verify", "a": "after pattern A", "b": "after complement of A"}
CHECKS = ("preload_verified", "after_a_target", "after_a_neighbors", "after_b_target", "after_b_neighbors")
MACRO_INSTANCE = "XU"
MACRO_SPICE = "design/macro/macro.spice"


def _hex(word: int) -> str:
    return f"0x{word:08X}"


def _bit(word: int, k: int) -> int:
    return (word >> k) & 1


def _cycles() -> list[tuple[str, int, int, str]]:
    cycles = [(VERIFY, a, w, f"vfy{i}") for i, (a, w) in enumerate(NEIGHBORS)]
    for tag in "ab":
        word = PATTERN_A if tag == "a" else PATTERN_B
        cycles.append((WRITE, TARGET_ADDR, word, f"w{tag}"))
        cycles.append((READ, TARGET_ADDR, word, f"w{tag}_t"))
        cycles += [(READ, a, w, f"w{tag}_n{i}") for i, (a, w) in enumerate(NEIGHBORS)]
    return cycles


CYCLES = _cycles()
READS = [c for c in CYCLES if c[0] != WRITE]
EDGES_NS = {slug: FIRST_EDGE_NS + PERIOD_NS * i for i, (_, _, _, slug) in enumerate(CYCLES)}
T_STOP_NS = FIRST_EDGE_NS + PERIOD_NS * len(CYCLES)


def sample_ns(slug: str) -> float:
    return EDGES_NS[slug] + PERIOD_NS - SAMPLE_BEFORE_NEXT_NS


def address_parts(addr: int) -> tuple[int, str]:
    """(row, column pair) of a word address: A[7:1] the wordline, A[0] the bit-line pair."""
    return addr >> 1, "xa1" if addr & 1 else "xa0"


def stage_of(slug: str) -> str:
    """Cycle names are vfy<i> for the preload reads and w<tag>_<which> after target write <tag>."""
    return STAGE["v" if slug.startswith("vfy") else slug[1]]


def data_word(kind: str, word: int) -> int:
    """What D[31:0] carries in a cycle: the word on a write, the complement of the expected word on a
    read, so that a macro passing D through to Q cannot read back correctly."""
    return word if kind == WRITE else word ^ 0xFFFF_FFFF


# --- bench generation ------------------------------------------------------------------------


def _subckt(lines: list[str], name: str) -> tuple[list[str], list[str]]:
    start = next(i for i, l in enumerate(lines) if l.startswith(f".subckt {name} "))
    end = next(i for i in range(start, len(lines)) if lines[i].startswith(".ends"))
    return lines[start].split(), lines[start + 1 : end]


def _exact(body: list[str], pattern: str) -> str | None:
    hits = [l for l in body if re.fullmatch(pattern, l)]
    return hits[0] if len(hits) == 1 else None


WL_LIST = r"(?:WL\[\d+\] ){127}WL\[0\] "
BITCELL_PORTS = "bitcell BL BLB WL VDD VSS Q QB".split()


def macro_hierarchy(macro_spice: str) -> dict[str, str]:
    """The macro's port list and the instance lines the bench's node names depend on."""
    lines = ap._join_continuations(Path(macro_spice).read_text())

    def need(line: str | None, what: str) -> str:
        if line is None:
            raise SystemExit(f"word_readback.py: {macro_spice} has no {what}")
        return line

    header, macro = _subckt(lines, "macro")
    _, slice_ = _subckt(lines, "bit_slice")
    _, pair = _subckt(lines, "bl_pair")
    cell_header, _ = _subckt(lines, "bitcell")
    need(None if cell_header[1:] != BITCELL_PORTS else cell_header[0], "bitcell with ports BL BLB WL VDD VSS Q QB")
    out = {"ports": " ".join(header[2:])}
    for name, pattern in (
        ("XAL", r"XAL CLK A\[7\] A\[6\] A\[5\] A\[4\] A\[3\] A\[2\] A\[1\] A\[0\] CEN GWEN WEN "
               r"AL\[7\] AL\[6\] AL\[5\] AL\[4\] AL\[3\] AL\[2\] AL\[1\] AL\[0\] CENL GWENL WENL VDD VSS addr_latch"),
        ("XCTL", r"XCTL CLK CENL GWENL WENL AL\[0\] PRE_B WLEN SAE WE SEL0 SEL0B SEL1 SEL1B VDD VSS control"),
        ("XDEC", r"XDEC AL\[7\] AL\[6\] AL\[5\] AL\[4\] AL\[3\] AL\[2\] AL\[1\] WLEN " + WL_LIST + r"VDD VSS row_decoder"),
        ("XDL", r"XDL CLK D\[31\] D\[30\] D\[29\] D\[28\] D\[27\] D\[26\] D\[25\] D\[24\] D\[23\] D\[22\] D\[21\] "
                r"D\[20\] D\[19\] D\[18\] D\[17\] D\[16\] D\[15\] D\[14\] D\[13\] D\[12\] D\[11\] D\[10\] D\[9\] D\[8\] "
                r"D\[7\] D\[6\] D\[5\] D\[4\] D\[3\] D\[2\] D\[1\] D\[0\] DL\[31\] DL\[30\] DL\[29\] DL\[28\] DL\[27\] "
                r"DL\[26\] DL\[25\] DL\[24\] DL\[23\] DL\[22\] DL\[21\] DL\[20\] DL\[19\] DL\[18\] DL\[17\] DL\[16\] "
                r"DL\[15\] DL\[14\] DL\[13\] DL\[12\] DL\[11\] DL\[10\] DL\[9\] DL\[8\] DL\[7\] DL\[6\] DL\[5\] DL\[4\] "
                r"DL\[3\] DL\[2\] DL\[1\] DL\[0\] VDD VSS data_latch"),
        ("XQL", r"XQL SAE DOUT\[31\] DOUT\[30\] DOUT\[29\] DOUT\[28\] DOUT\[27\] DOUT\[26\] DOUT\[25\] DOUT\[24\] "
                r"DOUT\[23\] DOUT\[22\] DOUT\[21\] DOUT\[20\] DOUT\[19\] DOUT\[18\] DOUT\[17\] DOUT\[16\] DOUT\[15\] "
                r"DOUT\[14\] DOUT\[13\] DOUT\[12\] DOUT\[11\] DOUT\[10\] DOUT\[9\] DOUT\[8\] DOUT\[7\] DOUT\[6\] "
                r"DOUT\[5\] DOUT\[4\] DOUT\[3\] DOUT\[2\] DOUT\[1\] DOUT\[0\] Q\[31\] Q\[30\] Q\[29\] Q\[28\] "
                r"Q\[27\] Q\[26\] Q\[25\] Q\[24\] Q\[23\] Q\[22\] Q\[21\] Q\[20\] Q\[19\] Q\[18\] Q\[17\] Q\[16\] "
                r"Q\[15\] Q\[14\] Q\[13\] Q\[12\] Q\[11\] Q\[10\] Q\[9\] Q\[8\] Q\[7\] Q\[6\] Q\[5\] Q\[4\] Q\[3\] "
                r"Q\[2\] Q\[1\] Q\[0\] VDD VSS out_latch"),
    ):
        out[name] = need(_exact(macro, pattern), f"macro instance {name}")
    for k in range(N_SLICES):
        need(_exact(macro, rf"XS\[{k}\] PRE_B SEL0 SEL0B SEL1 SEL1B SAE WE DL\[{k}\] " + WL_LIST
                    + rf"DOUT\[{k}\] DOUTB\[{k}\] VDD VSS bit_slice"),
             f"slice XS[{k}] bound to I/O bit {k}")
    for name, pattern in (
        ("XA0", r"XA0 " + WL_LIST + r"BL0 BLB0 VDD VSS bl_pair"),
        ("XA1", r"XA1 " + WL_LIST + r"BL1 BLB1 VDD VSS bl_pair"),
        ("XPC0", r"XPC0 PRE_B BL0 BLB0 VDD VSS precharge"),
        ("XPC1", r"XPC1 PRE_B BL1 BLB1 VDD VSS precharge"),
        ("XMX", r"XMX SEL0 SEL0B SEL1 SEL1B BL0 BLB0 BL1 BLB1 BLM BLBM VDD VSS column_mux"),
    ):
        out[name] = need(_exact(slice_, pattern), f"bit_slice instance {name}")
    for r in range(N_ROWS):
        need(_exact(pair, rf"XB\[{r}\] BL BLB WL\[{r}\] VDD VSS Q\[{r}\] QB\[{r}\] bitcell"),
             f"bitcell XB[{r}] in bl_pair")
    return out


def _levels(fn) -> list[int]:
    return [fn(kind, addr, word, slug) for kind, addr, word, slug in CYCLES]


def _pwl(levels: list[int], stop_ns: float) -> str:
    """PWL of a per-cycle level that switches SETUP_NS before each cycle's edge."""
    pts, prev = [], None
    for (_, _, _, slug), v in zip(CYCLES, levels):
        t = EDGES_NS[slug] - SETUP_NS
        if prev is None:
            pts.append(f"0 {v}")
        elif v != prev:
            pts += [f"{t:g}n {prev}", f"{t + SETUP_EDGE_NS:g}n {v}"]
        prev = v
    return "PWL(" + " ".join(pts) + f" {stop_ns + 5:g}n {prev})"


def _preloaded() -> dict[tuple[int, str], int]:
    return {address_parts(addr): word for addr, word in NEIGHBORS}


def gen_bench(macro_spice: str) -> str:
    top = macro_hierarchy(macro_spice)
    x = MACRO_INSTANCE.lower()
    L: list[str] = []
    a = L.append
    a("* Full-word write and neighbor readback bench (circuit body for `klt sim`; no .control/.end).")
    a("* GENERATED by `word_readback.py gen-bench` from the hierarchy of design/macro/macro.spice;")
    a("* `word_readback.py gen-bench ... --check` and test_word_readback.py fail if this file is stale.")
    a("*")
    a("* The whole macro at its synchronous port: address, control and data latches, decoder, all 32 bit")
    a("* slices (2 bit-line pairs x 128 cells, precharge, mux, sense amp, write driver each) and the output")
    a("* latch. Both precharges of every slice share PRE_B. Schematic level: no wire parasitics.")
    a("*")
    a(f"* Target 0x{TARGET_ADDR:02X} (WL[{TARGET_ADDR >> 1}], column pair {address_parts(TARGET_ADDR)[1][-1]}).")
    a("* Preloaded neighbors (.ic on the cells, then read back through the port before the target writes):")
    for addr, word in NEIGHBORS:
        row, pair = address_parts(addr)
        a(f"*   0x{addr:02X} (WL[{row}], column pair {pair[-1]}) = {_hex(word)}")
    a(f"* Every other cell starts holding 0. Target writes: pattern A = {_hex(PATTERN_A)}, then its complement {_hex(PATTERN_B)}.")
    a(f"* {len(CYCLES)} cycles, {PERIOD_NS:g} ns period, CLK high {HIGH_NS:g} ns (rising 50 % at " +
      ", ".join(f"{EDGES_NS[c[3]] + 0.05:g}" for c in CYCLES) + " ns):")
    for kind, addr, word, slug in CYCLES:
        what = {"verify": "read (verify preload), expects", "write": "write, data", "read": "read, expects"}[kind]
        a(f"*   {slug}: {what} 0x{addr:02X} = {_hex(word)}")
    a("* CEN low; GWEN = WEN low in the write cycles, high in the read cycles. Address, data and controls change")
    a(f"* in the CLK-low phase, {SETUP_NS:g} ns before each edge. All 32 Q pins are sampled {SAMPLE_BEFORE_NEXT_NS:g} ns")
    a("* before the next edge, while the output latch holds. All levels scale with VDD (request supply corner).")
    a("* In the read cycles D carries the complement of the expected word, so a D-to-Q feedthrough fails.")
    a(".include ../../design/macro/macro.spice")
    a("* KLU: SPARSE 1.3 did not finish the ordering of the 8192-cell array's matrix in 15 min (KLU: 0.2 s).")
    a(".option klu")
    a("")
    a("Vdd vdd 0 DC 1.2")
    a("* the macro's VSS port is a net named VSS, not node 0")
    a("Vvss VSS 0 DC 0")
    a("* clock: unit pulse x VDD")
    a(f"Vpclk pclk 0 PULSE(0 1 {FIRST_EDGE_NS:g}n 100p 100p {HIGH_NS:g}n {PERIOD_NS:g}n)")
    a("Bclk CLK 0 V = v(pclk)*v(vdd)")
    a("Bcen CEN 0 V = 0")
    a(f"Vpgw pgw 0 {_pwl(_levels(lambda kind, addr, word, slug: int(kind != WRITE)), T_STOP_NS)}")
    a("Bgwen GWEN 0 V = v(pgw)*v(vdd)")
    a("Bwen  WEN  0 V = v(pgw)*v(vdd)")
    for k in range(8):
        a(f"Vpa{k} pa{k} 0 {_pwl(_levels(lambda kind, addr, word, slug, k=k: _bit(addr, k)), T_STOP_NS)}")
    for k in range(N_BITS):
        a(f"Vpd{k} pd{k} 0 {_pwl(_levels(lambda kind, addr, word, slug, k=k: _bit(data_word(kind, word), k)), T_STOP_NS)}")
    for k in range(8):
        a(f"Ba{k} A[{k}] 0 V = v(pa{k})*v(vdd)")
    for k in range(N_BITS):
        a(f"Bd{k} D[{k}] 0 V = v(pd{k})*v(vdd)")
    a("")
    a("* monitors (VCVS, no load) for the output pins the .meas lines sample")
    for k in range(N_BITS):
        a(f"Eqm{k} qm{k} 0 Q[{k}] 0 1")
    a("")
    a("* the macro: all 32 slices real, one shared PRE_B")
    a(ap._wrap(f"{MACRO_INSTANCE} {top['ports']} macro"))
    a("")
    a("* every cell starts holding 0, the preloaded neighbors hold their word (rail-independent levels, as")
    a("* sim/bitcell): no metastable start for the operating point")
    pre = _preloaded()
    for k in range(N_SLICES):
        for pair in ("xa0", "xa1"):
            for r in range(N_ROWS):
                word = pre.get((r, pair))
                bit = None if word is None else _bit(word, k)
                q, qb = (CELL_HIGH_V, CELL_LOW_V) if bit == 1 else (CELL_LOW_V, CELL_HIGH_V)
                a(f".ic v({x}.xs[{k}].{pair}.q[{r}])={q:g} v({x}.xs[{k}].{pair}.qb[{r}])={qb:g}")
    return "\n".join(L) + "\n"


# --- requests --------------------------------------------------------------------------------

def measurements() -> list[dict]:
    m = [{"name": "vdd_check", "unit": "V", "spice": ".meas tran vdd_check FIND par('v(vdd)') AT=1n"}]
    for _, _, _, slug in READS:
        t = f"{sample_ns(slug):g}n"
        m += [{"name": f"{slug}_q{k:02d}", "unit": "V", "spice": f".meas tran {slug}_q{k:02d} FIND v(qm{k}) AT={t}"}
              for k in range(N_BITS)]
    return m


def make_request(typical: bool = False, netlist: str = "bench_word.cir", max_step_ps: int = MAX_STEP_PS,
                 corners: dict | None = None) -> dict:
    # uic: every cell has a known state (.ic) and the first access is 4 ns away, while the operating
    # point of 8192 latches needs about 45 min of gmin stepping (measured: one slice takes 135 s).
    req = base_request(corners or ap._corners(typical), netlist,
                       {"kind": "tran", "args": f"{max_step_ps}p {T_STOP_NS:g}n 0 {max_step_ps}p uic"},
                       measurements(), timeout_s=TIMEOUT_S, **ws._stage_options(ws._pdk_pin()["release_tag"]))
    req["batch"] = {"capacity_wait_s": 600, "max_units_per_job": 1, "max_concurrent_jobs": 3}
    return req


# --- verdicts --------------------------------------------------------------------------------

def _read(m: dict, kind: str, addr: int, word: int, slug: str, vdd: float) -> dict:
    pins = [m.get(f"{slug}_q{k:02d}") for k in range(N_BITS)]
    absent = [k for k, v in enumerate(pins) if not ap._num(v)]
    row = {"cycle": slug, "address": f"0x{addr:02X}", "stage": stage_of(slug),
           "role": "target" if addr == TARGET_ADDR else "neighbor",
           "expected_word": word, "expected_hex": _hex(word), "sample_ns": sample_ns(slug)}
    sampled = [(k, v) for k, v in enumerate(pins) if ap._num(v)]
    bad = [k for k, v in sampled if (v > 0.5 * vdd) != _bit(word, k)]
    short = [k for k, v in sampled
             if not (v > RAIL_FRACTION * vdd if _bit(word, k) else v < (1 - RAIL_FRACTION) * vdd)]
    row.update(lanes_off=bad, pins_outside_rail=short, absent_pins=absent,
               min_high_v=min((v for k, v in sampled if _bit(word, k)), default=None),
               max_low_v=max((v for k, v in sampled if not _bit(word, k)), default=None))
    if absent:
        # Pins that were sampled still count: a lane already wrong stays a failure next to the omission.
        error = "word mismatch; absent sample" if bad else "pin short of its rail; absent sample" if short else "absent sample"
        return {**row, "observed_word": None, "observed_hex": None, "word_match": False if bad else None,
                "rails_ok": False if short else None, "ok": False if short else None, "pass": False,
                "error": error}
    observed = sum((v > 0.5 * vdd) << k for k, v in enumerate(pins))
    rails = not short
    match = observed == word
    return {**row, "observed_word": observed, "observed_hex": _hex(observed), "word_match": match, "rails_ok": rails,
            "ok": match and rails, "pass": match and rails,
            "error": None if match and rails else "word mismatch" if not match else "pin short of its rail"}


def _aggregate(reads: list[dict]) -> tuple[int, bool | None]:
    """(number read back correctly, verdict): a mismatch fails, an absent sample stays unresolved."""
    if any(r["ok"] is False for r in reads):
        return sum(r["pass"] for r in reads), False
    if any(r["ok"] is None for r in reads):
        return sum(r["pass"] for r in reads), None
    return sum(r["pass"] for r in reads), True


def verdict_word(m: dict) -> dict:
    vdd = m.get("vdd_check")
    if not ap._num(vdd):
        return {"error": "missing or non-numeric measurement", "reads": {}, "stages": {}, "checks": {}, "failures": [], "pass": False}
    reads = {slug: _read(m, kind, addr, word, slug, vdd) for kind, addr, word, slug in READS}
    stages = {}
    for tag, name in (("a", "pattern A"), ("b", "complement of A")):
        target, neighbors = reads[f"w{tag}_t"], [reads[f"w{tag}_n{i}"] for i in range(len(NEIGHBORS))]
        matched, ok = _aggregate(neighbors)
        stages[tag] = {"pattern": name, "target": target["cycle"], "target_ok": target["ok"],
                       "neighbors": [r["cycle"] for r in neighbors], "neighbors_matched": matched, "neighbors_ok": ok}
    checks = {"preload_verified": _aggregate([reads[c[3]] for c in READS if c[0] == VERIFY])[1]}
    for tag in "ab":
        checks[f"after_{tag}_target"], checks[f"after_{tag}_neighbors"] = stages[tag]["target_ok"], stages[tag]["neighbors_ok"]
    failure_fields = ("cycle", "address", "stage", "expected_hex", "observed_hex",
                      "lanes_off", "pins_outside_rail", "absent_pins", "error")
    failures = [{k: r[k] for k in failure_fields} for r in reads.values() if not r["pass"]]
    return {"vdd_v": vdd, "reads": reads, "stages": stages, "checks": checks, "failures": failures,
            "pass": all(v is True for v in checks.values())}


def requested_supplies(axes: dict) -> dict[str, float]:
    supplies = {}
    for vdd in axes["supply_v"]["vdd"]:
        corners = ws.requested_corner_ids({**axes, "supply_v": {"vdd": [vdd]}})
        supplies.update(dict.fromkeys(corners, vdd))
    return supplies


def reduce_report(rep: dict, label: str, supplies: dict[str, float] | None = None) -> dict:
    out = {"label": label, "kind": "simulated", "report_status": rep.get("status"),
           "vdd_tolerance_v": VDD_TOLERANCE_V,
           "definition": "a word is read back through Q[31:0]; bit k is Q[k] above 50 % of VDD; a read passes when the "
                         "word equals the expected one and every pin is within 10 % of its rail; an absent sample never "
                         "passes and is reported as absent, not as a mismatch",
           "corners": []}
    for c in rep["corners"]:
        cid = c["corner_id"]
        if supplies is None:  # Standalone reduce has only the KLT process/voltage/temperature ID.
            match = re.fullmatch(r"[^/]+/(\d+(?:\.\d+)?)V/[^/]+", cid)
            requested = float(match[1]) if match else None
        else:
            requested = supplies.get(cid)
        declared = (c.get("supply_v") or {}).get("vdd")
        m = ap._meas_dict(c)
        measured = m.get("vdd_check")
        entry = {"corner_id": cid, "klt_status": c["status"], "requested_vdd_v": requested,
                 "reported_vdd_v": declared, "vdd_v": measured if ap._num(measured) else None}
        if not m:
            entry.update(error=ap._err(c), **{"pass": False})
        else:
            entry.update(verdict_word(m))
        if not ap._num(requested) or requested <= 0:
            entry["error"] = "unknown requested supply"
        elif "supply_v" in c and (not ap._num(declared) or f"{declared:.3f}" != f"{requested:.3f}"):
            entry["error"] = "report supply disagrees with requested corner"
        elif ap._num(measured):
            delta = abs(Decimal(str(measured)) - Decimal(str(requested)))
            if delta > Decimal(str(VDD_TOLERANCE_V)):
                entry["error"] = "measured VDD outside requested supply tolerance"
        if c["status"] != "pass" or c.get("engine_exit_code", 0) != 0 or c.get("engine_killed_by_signal"):
            entry["error"] = (ap._err(c) if c.get("diagnostics") else
                              f"klt status {c['status']}, simulator exit {c.get('engine_exit_code')}, "
                              f"signal {c.get('engine_killed_by_signal')}")
        if entry.get("error"):
            entry["pass"] = False
        out["corners"].append(entry)
    ap._finish(out)
    if out["report_status"] != "pass":
        out.update(all_pass=False, any_fail=True)
    return out


def cmd_reduce(report: str, label: str) -> dict:
    return reduce_report(load_report(report), label)


def weak_driver_detected(negctl: dict, nominal_pass: bool) -> dict:
    """Credit target failures only after a passing grid and verified control preloads."""
    corners = negctl["corners"]
    inconclusive = {"status": "inconclusive", "corners": []}
    if not nominal_pass or negctl["report_status"] != "pass" or not corners:
        return inconclusive
    failed = []
    for c in corners:
        if c["klt_status"] != "pass" or c.get("error") or any(f["absent_pins"] for f in c["failures"]):
            return inconclusive
        if c["checks"]["preload_verified"] is not True:
            return inconclusive
        if False in (c["stages"]["a"]["target_ok"], c["stages"]["b"]["target_ok"]):
            failed.append(c["corner_id"])
    return {"status": "detected" if failed else "not detected", "corners": failed}


# --- record ----------------------------------------------------------------------------------

def stimulus(request: dict) -> dict:
    analysis = request["analysis"]
    step = re.fullmatch(rf"([1-9][0-9]*)p {T_STOP_NS:g}n 0 \1p uic", analysis["args"])
    if analysis["kind"] != "tran" or not step or request["measurements"] != measurements():
        raise SystemExit("word_readback.py: unsupported readback analysis or measurement definitions")
    return {
        "bench": "sim/array/bench_word.cir", "macro_instance": MACRO_INSTANCE,
        "clock": {"period_ns": PERIOD_NS, "high_ns": HIGH_NS, "first_edge_ns": FIRST_EDGE_NS},
        "controls": "CEN = 0; GWEN = WEN = 0 (write) in the write cycles, 1 (read) in the read cycles",
        "target_address": f"0x{TARGET_ADDR:02X}", "target_row": TARGET_ADDR >> 1,
        "patterns": {"pattern A": _hex(PATTERN_A), "complement of A": _hex(PATTERN_B)},
        "preloaded_neighbors": [{"address": f"0x{a:02X}", "row": address_parts(a)[0], "column_pair": address_parts(a)[1],
                                 "word": _hex(w)} for a, w in NEIGHBORS],
        "initial_state": f"every other cell holds 0 (.ic Q = {CELL_LOW_V:g} V, QB = {CELL_HIGH_V:g} V)",
        "cycles": [{"cycle": slug, "kind": kind, "address": f"0x{addr:02X}", "data_hex": _hex(data_word(kind, word)),
                    "expected_hex": None if kind == WRITE else _hex(word),
                    "clk_edge_ns": EDGES_NS[slug], "sample_ns": sample_ns(slug) if kind != WRITE else None}
                   for kind, addr, word, slug in CYCLES],
        "t_stop_ns": T_STOP_NS, "max_step_ps": int(step[1]), "analysis": analysis,
        "solver": "KLU (.option klu); operating point skipped with uic, every cell starts from its .ic state",
    }


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO, check=True, capture_output=True, text=True).stdout.strip()


def submission_path(request_path: Path) -> Path:
    return request_path.with_name(request_path.stem + ".submission.json")


def _repo_name(path: Path) -> str:
    """Name a submitted file relative to the checkout, or by its absolute path outside it."""
    path = path.resolve()
    return path.relative_to(REPO).as_posix() if path.is_relative_to(REPO) else str(path)


def netlist_closure(netlist: Path) -> dict[str, str]:
    """{path: sha256} of a netlist and every file it includes."""
    out: dict[str, str] = {}
    todo = [netlist.resolve()]
    while todo:
        path = todo.pop()
        name = _repo_name(path)
        if name in out:
            continue
        out[name] = _sha256(path)
        todo += [(path.parent / inc).resolve()
                 for inc in re.findall(r"(?mi)^\.include\s+[\"']?([^\s\"']+)", path.read_text())]
    return out


def _committed(commit: str, path: str) -> bytes:
    got = subprocess.run(["git", "cat-file", "blob", f"{commit}:{path}"], cwd=REPO, capture_output=True)
    if got.returncode:
        raise SystemExit(f"word_readback.py: cannot read {path} at submitted revision {commit}")
    return got.stdout


def write_request(out: Path, request: dict) -> None:
    """Archive the settings alongside the identity of the deck about to be submitted."""
    netlist = out.parent / request["netlist"]
    commit = _git("rev-parse", "HEAD")
    files = netlist_closure(netlist)
    repo_paths = [f for f in files if not Path(f).is_absolute()]
    tracked = _git("ls-files", "--", *repo_paths).splitlines() if repo_paths else []
    dirty = sorted(f for f in tracked if hashlib.sha256(_committed(commit, f)).hexdigest() != files[f])
    if dirty:
        raise SystemExit(f"word_readback.py: commit before submitting, differs from HEAD: {', '.join(dirty)}")
    # Keep the include spelling so replay can reconstruct the control bench byte for byte,
    # even if the generated control files are no longer in the checkout.
    includes = re.findall(r"(?mi)^\.include\s+(\S+)[ \t]*$", netlist.read_text())
    if len(includes) != 1:
        raise SystemExit("word_readback.py: expected one macro include in the readback bench")
    payload = (json.dumps(request, indent=2) + "\n").encode()
    submission = {"commit": commit, "netlist": _repo_name(netlist), "files": files, "include": includes[0],
                  "request_sha256": hashlib.sha256(payload).hexdigest(), "stimulus": stimulus(request)}
    out.write_bytes(payload)
    submission_path(out).write_text(json.dumps(submission, indent=2) + "\n")


def _matches_report_path(submitted: str, entry: dict) -> bool:
    if Path(submitted).is_absolute():
        return entry.get("scope") == "external" and "path" in entry and entry["path"] is None
    return entry.get("scope", "repo") == "repo" and entry.get("path") == submitted


def verified_request(path: Path, report: dict) -> tuple[dict, dict]:
    submission = json.loads(submission_path(path).read_text())
    payload = path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != submission.get("request_sha256"):
        raise SystemExit(f"word_readback.py: {path.name} does not match a captured request digest")
    request = json.loads(payload)
    if stimulus(request) != submission.get("stimulus"):
        raise SystemExit(f"word_readback.py: {path.name} stimulus is incompatible with this reducer")
    closure = (report.get("environment") or {}).get("netlist_closure") or []
    bench = submission["netlist"]
    files = submission["files"]
    # KLT lists the top-level bench first, followed by its one macro include.
    # Match each digest in that role even when KLT redacts both external paths.
    names = [bench, *(name for name in files if name != bench)]
    if bench not in files or len(closure) != len(names) or any(
        not _matches_report_path(name, entry) or entry.get("sha256") != files[name]
        for name, entry in zip(names, closure)
    ):
        raise SystemExit(f"word_readback.py: {path.name} report does not match its submission: {closure}")
    if not _matches_report_path(bench, report.get("netlist") or {}):
        raise SystemExit(f"word_readback.py: {path.name} report names a different top-level bench")
    return request, submission


def request_run_link(receipts: Path, request: dict, job_ids: list) -> dict:
    """Match synchronous KLT launch receipts to this request and every job in the report."""
    # Match KLT 0.9.2's sim_batch_shards.receipt_request_sha256. It
    # hashes compact, sorted JSON and excludes submission-only scheduling fields.
    # The submission sidecar separately binds the exact archived request bytes.
    payload = dict(request)
    batch = request.get("batch")
    submission_only = ("capacity_wait_s", "max_concurrent_jobs")
    if isinstance(batch, dict) and any(key in batch for key in submission_only):
        kept = {key: value for key, value in batch.items() if key not in submission_only}
        if kept:
            payload["batch"] = kept
        else:
            del payload["batch"]
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    matched = set()
    for path in sorted(receipts.rglob("batch-receipt*.json")):
        receipt = json.loads(path.read_text())
        job = receipt.get("job_id")
        if not job or job not in job_ids:
            raise SystemExit(f"word_readback.py: {path} names a job outside the report")
        if receipt.get("request_sha256") is None:  # Older receipts may identify only the job.
            continue
        if receipt["request_sha256"] != digest:
            raise SystemExit(f"word_readback.py: {path} request digest differs from the archived request")
        matched.add(job)
    return {"status": "verified" if matched and matched == set(job_ids) else "unverified",
            "request_sha256": digest, "matched_job_ids": sorted(matched)}


def schematic_revision(grid: dict, control: dict) -> dict:
    """Prove both reported decks from the same nominal revision and the four-device rewrite."""
    commit = grid["commit"]
    bench = "sim/array/bench_word.cir"
    nominal_bench = _committed(commit, bench)
    nominal_macro = _committed(commit, MACRO_SPICE)
    files = {bench: hashlib.sha256(nominal_bench).hexdigest(), MACRO_SPICE: hashlib.sha256(nominal_macro).hexdigest()}
    if grid["netlist"] != bench or grid["files"] != files:
        raise SystemExit(f"word_readback.py: nominal bench or {MACRO_SPICE} differs from {commit}")

    weak_macro, count = weaken(nominal_macro.decode(), "write")
    control_bench = control["netlist"]
    include = control["include"]
    source = b".include ../../design/macro/macro.spice\n"
    weak_bench = nominal_bench.replace(source, f".include {include}\n".encode())
    # The verified closure identifies the included file even if it crossed the checkout boundary.
    included = [digest for path, digest in control["files"].items() if path != control_bench]
    if (control["commit"] != commit or count != 4 or nominal_bench.count(source) != 1
            or control["files"].get(control_bench) != hashlib.sha256(weak_bench).hexdigest()
            or included != [hashlib.sha256(weak_macro.encode()).hexdigest()]):
        raise SystemExit(f"word_readback.py: control is not the 0.15 um weak-driver variant of {commit}")
    return {"commit": commit, "macro_spice": MACRO_SPICE, "macro_spice_sha256": files[MACRO_SPICE],
            "bench_sha256": files[bench]}


def mask_interface(pdk_pin: dict, report: dict) -> dict:
    env = report.get("environment") or {}
    return {"pdk_variant": pdk_pin["variant"], "release_tag": pdk_pin["release_tag"],
            "models_lib": env.get("models_lib"), "models_lib_sha256": env.get("models_lib_sha256"),
            "osdi": [f["entry"] for f in env.get("osdi_preload_runner_resolved") or []],
            "corner_sections": sorted({c["corner_id"].split("/")[0] for c in report.get("corners", [])})}


def _rail_extremes(result: dict) -> dict:
    reads = [r for c in result["corners"] for r in c.get("reads", {}).values()]
    high = [r["min_high_v"] for r in reads if r.get("min_high_v") is not None]
    low = [r["max_low_v"] for r in reads if r.get("max_low_v") is not None]
    return {"min_high_v": min(high) if high else None, "max_low_v": max(low) if low else None}


def cmd_assemble_record(rec_dir: str, stamp: str) -> dict:
    rec = Path(rec_dir)
    rdir, requests = rec / "reports", rec / "requests"
    grid_path = requests / "request_word_grid.json"
    control_path = requests / "request_word_negctl.json"
    rep = load_report(str(rdir / "word_grid.json.gz"))
    rep_nc = load_report(str(rdir / "negctl_word.json.gz"))
    grid, sub_grid = verified_request(grid_path, rep)
    negctl, sub_nc = verified_request(control_path, rep_nc)
    rev = schematic_revision(sub_grid, sub_nc)
    pdk_pin = json.loads(_committed(rev["commit"], "sim/pdk.json"))
    if any(req["options"]["pdk_revision"] != pdk_pin["release_tag"] for req in (grid, negctl)):
        raise SystemExit("word_readback.py: request PDK revision differs from the submitted schematic's pin")
    for key in ("analysis", "engine", "models"):
        if negctl[key] != grid[key]:
            raise SystemExit(f"word_readback.py: grid and control requests differ in {key}")
    grid_supplies = requested_supplies(grid["corners"])
    control_supplies = requested_supplies(negctl["corners"])
    if not control_supplies or not control_supplies.keys() <= grid_supplies.keys():
        raise SystemExit("word_readback.py: control requires a matching nominal corner")
    axes = grid["corners"]
    count = len(grid_supplies)
    scope = (f"{count} requested corner{'s' if count != 1 else ''} "
             f"({len(axes['process'])} process x {len(axes['supply_v']['vdd'])} supply x "
             f"{len(axes['temperature_c'])} temperature), schematic, shared PRE_B")

    res = reduce_report(rep, "grid", grid_supplies)
    ws.reconcile_grid(res, rep, set(grid_supplies))
    res["provenance"] = ws.extract_provenance(rep, pdk_pin)
    res["schematic_revision"], res["mask_interface"] = rev, mask_interface(pdk_pin, rep)
    res["requested_stimulus"] = sub_grid["stimulus"]

    nc = reduce_report(rep_nc, "negctl_weak_driver", control_supplies)
    ws.reconcile_grid(nc, rep_nc, set(control_supplies))
    control = weak_driver_detected(nc, res["all_pass"])
    nc["provenance"] = ws.extract_provenance(rep_nc, pdk_pin)
    nc["requested_stimulus"] = sub_nc["stimulus"]

    prov, nc_prov = res["provenance"], nc["provenance"]
    res["request_to_run"] = request_run_link(rec / "receipts/word_grid", grid, prov["job_ids"])
    nc["request_to_run"] = request_run_link(rec / "receipts/negctl_word", negctl, nc_prov["job_ids"])
    wr = res
    record = {
        "stamp": stamp, "kind": "simulated", "issue": 373, "pdk_release_tag": pdk_pin["release_tag"],
        "scope": scope, "requested_corners": axes,
        "schematic_revision": rev, "mask_interface": res["mask_interface"], "requested_stimulus": res["requested_stimulus"],
        "request_to_run": {"word_grid": res["request_to_run"], "negctl_word": nc["request_to_run"]},
        "pdk_identity": {**prov["pdk_pin"], "model_sources_match_pin": prov["model_sources_match_pin"],
                         "all_shards_staged_models_match": prov["all_shards_staged_models_match"],
                         "all_shards_osdi_preload_match": prov["all_shards_osdi_preload_match"],
                         "pdk_revision_comparison": prov["pdk_revision_comparison"]},
        "simulator_identity": {"client_klt_version": prov["client_klt_version"],
                               "runner_klt_versions": prov["runner_klt_versions"],
                               "client_engine_build": prov["client_engine_build"],
                               "all_shards_engine_banner_match": prov["all_shards_engine_banner_match"],
                               "all_shards_engine_binary_match": prov["all_shards_engine_binary_match"],
                               "shards": [{k: s[k] for k in ("job_id", "worker_engine_build", "banner_matches_client", "binary_matches_client")}
                                          for s in prov["shards"]]},
        "batch_job_ids": {"word_grid": prov["job_ids"], "negctl_word": nc_prov["job_ids"]},
        "word_readback": {"corner_count": wr["corner_count"], "expected_corner_count": wr["expected_corner_count"],
                          "passing_corner_count": wr["passing_corner_count"], "all_pass": wr["all_pass"],
                          "failing_corners": wr["failing_corners"],
                          "missing_errored_or_failing": wr["missing_errored_or_failing"],
                          "q_rail_extremes_v": _rail_extremes(wr), "detail_file": "word_readback.json"},
        "weak_driver_negative_control": {"status": control["status"], "corners": control["corners"],
                                         "control_detected": control["status"] == "detected",
                                         "detail_file": "negctl_word.json"},
        "not_established": [
            "analog voltage margin: functional readback alone establishes none (spec/write-margin-definition-decision.md)",
            "full-macro timing and access time",
            "extracted wordline, bit-line and return-path effects (#107, #108, #30)",
            "Monte Carlo (separate evidence item, #359)",
            "per-bit WEN[31:0]: the netlist exposes a scalar WEN (PR #130)",
        ],
    }
    (rec / "word_readback.json").write_text(json.dumps(res, indent=2) + "\n")
    (rec / "negctl_word.json").write_text(json.dumps(nc, indent=2) + "\n")
    (rec / "record.json").write_text(json.dumps(record, indent=2) + "\n")
    (rec / "SUMMARY.md").write_text(render_summary(record))
    return record


def render_summary(record: dict) -> str:
    wr, ctl, stim = record["word_readback"], record["weak_driver_negative_control"], record["requested_stimulus"]
    rails = wr["q_rail_extremes_v"]
    links = record["request_to_run"]
    return "\n".join([
        "# Full-word write and neighbor readback through the macro port", "",
        f"Schematic record `{record['stamp']}`: all 32 slices of `design/macro/macro.spice` at its synchronous port,",
        f"one shared `PRE_B`. Target {stim['target_address']} written with pattern A ({stim['patterns']['pattern A']}) and then its",
        f"complement ({stim['patterns']['complement of A']}); neighbors "
        + ", ".join(f"{n['address']} = {n['word']}" for n in stim["preloaded_neighbors"])
        + " preloaded and read back after each write.", "",
        f"- Corners passing every read: {wr['passing_corner_count']} of {wr['expected_corner_count']} requested (`all_pass` {wr['all_pass']}).",
        f"- Failing, errored or missing corners: {wr['failing_corners'] or 'none'}.",
        f"- Q rail extremes over every sampled pin and corner: high {rails['min_high_v']} V, low {rails['max_low_v']} V.",
        f"- Weak-driver negative control (0.15 um stacks): {ctl['status']}"
        + (f" at {', '.join(ctl['corners'])}" if ctl['corners'] else "") + ".",
        f"- Requested integration cap {stim['max_step_ps']} ps. Request-to-run association is "
        f"{links['word_grid']['status']} for the grid and {links['negctl_word']['status']} for the control.",
        f"- Batch job ids: {record['batch_job_ids']}.",
        f"- Schematic revision {record['schematic_revision']['commit'][:12]} (macro.spice sha256 "
        f"{record['schematic_revision']['macro_spice_sha256'][:12]}), mask interface {record['mask_interface']['pdk_variant']} "
        f"{record['mask_interface']['release_tag']}, ngspice banner match across shards: "
        f"{record['simulator_identity']['all_shards_engine_banner_match']}, binary match: "
        f"{record['simulator_identity']['all_shards_engine_binary_match']}.", "",
        "Per-corner expected and observed words are in `word_readback.json` (`reads`, by cycle; `failures` names",
        "the address, pattern and lanes). Functional readback alone establishes no analog voltage margin.", "",
    ])


def main() -> int:
    a = sys.argv[1:]
    if not a:
        print(__doc__, file=sys.stderr)
        return 2
    if a[0] == "gen-bench" and len(a) >= 3:
        text = gen_bench(a[1])
        if "--check" in a[3:]:
            if Path(a[2]).read_text() != text:
                print(f"word_readback.py: {a[2]} is stale against {a[1]} (regenerate: word_readback.py gen-bench)", file=sys.stderr)
                return 1
        else:
            Path(a[2]).write_text(text)
    elif a[0] == "request" and len(a) >= 2:
        opts = a[2:]
        out = Path(a[1])
        # A relative netlist resolves from the request file's directory.
        net = opts[opts.index("--netlist") + 1] if "--netlist" in opts else os.path.relpath(HERE / "bench_word.cir", out.parent.resolve())
        write_request(out, make_request("--typical" in opts, net))
    elif a[0] == "negctl-bench" and len(a) >= 3:
        negctl_bench(a[1], a[2], parse_negctl_args(a, 3)[0])
    elif a[0] == "reduce" and len(a) == 3:
        print(json.dumps(cmd_reduce(a[1], a[2]), indent=2))
    elif a[0] == "assemble-record" and len(a) == 3:
        cmd_assemble_record(a[1], a[2])
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
