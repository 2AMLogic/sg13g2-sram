# sim/macro

Macro-level characterization of the representative 256 x 32 macro over the spec's 45 corners
(`spec/sram.md`: 5 process x 3 supply x 3 temperature): the three figures
`spec/area-pulse-power-decision.md` records **with no pass threshold** (issue #345): minimum clock
pulse, read and write energy per access, and standby leakage. Everything is **simulated** (schematic
netlists, no parasitics) on the DUT of `sim/array/bench_access.cir`.

**DUT scope, the same for all three figures.** The representative macro of `bench_access.cir`
(`array_post.dut_lines`): the real address latch, control, row decoder, data latch and out latch
(full 32-bit banks), bit slice 0 (2 bit-line pairs x 128 cells with precharge, mux, sense amp and
write driver) at the addressed word, and the other 31 I/O as load only (31 dummy slices on private
bit lines, 62 bitcells on the selected wordline). One rail VDD/VSS. That is 318 of the macro's
8,192 cells: the figures are this DUT's, not the whole macro's, and are not comparable with the
shipped macro's whole-macro figures without matching the scope.

| Bench | Measures | Circuit |
|---|---|---|
| `bench_pulse_high.cir`, `bench_pulse_low.cir` | minimum CLK high width (CLK low held at 2.5 ns) and minimum CLK low width (CLK high held at 3 ns) | the DUT, swept clock |
| `bench_energy.cir` | supply energy of each of the access bench's six accesses | `sim/array/bench_access.cir` itself (`.include`) |
| `bench_leak_zeros.cir`, `bench_leak_one1.cir`, `bench_leak_ones.cir` | standby current and power per stored pattern | the DUT with the pattern set |

- `macro_post.py`: `gen` writes each bench from `design/macro/macro.spice` (`run_macro.sh` fails
  on a stale bench), `request` builds the `klt sim` requests, and `pulse`, `energy`, `leak`
  reduce a report to per-corner verdicts. `test_macro_post.py` tests all of it without a
  simulator (`python3 -I sim/macro/test_macro_post.py`).
- `run_macro.sh [--typical] [--probe]`: netlist freshness checks, the six grids on the batch fleet
  (`--wait-for-capacity 600`), then `records/<UTC>/` (append-only). `--probe` runs every bench for
  3 ns at one corner to validate the decks and measurement forms.

## Minimum clock pulse

One CLK phase is swept over a fixed grid, 0.300 to 3.210 ns in ratio-1.2 steps (14 points), while
the other phase is held at a stated width: CLK high is swept with CLK low held at 2.5 ns, CLK low
with CLK high held at 3 ns (the access bench's width). Widths are 50 % to 50 %, edges 0.1 ns.

The sweep opens with a reference read of the start value at CLK high 3 ns / low 2.5 ns, which puts
that value on Q. Then, ascending the grid, each width runs one write at word 0x5A, bit 0, and its
readback in the next cycle, both at that width. The written value alternates 1, 0, 1, ... along the
grid, so each width tests one write polarity and the read of it. A width passes when the cell
flips to the written value (cell Q - QB beyond 90 % of VDD) **and** Q[0] takes it, with both
required to change: a stuck output or an unflipped cell cannot pass. The corner's minimum is the
smallest grid width at which both polarities are known to pass (the larger of the two per-polarity
minima, monotone behaviour assumed and checked per polarity); the true minimum lies between it and
the next smaller grid width. Each polarity is tested on every second grid point, so the per-polarity
resolution is the squared grid ratio, 1.44.

Inputs (D[0], GWEN = WEN) switch 0.3 ns after CLK has fully fallen, in the CLK-low phase, so a
short CLK low phase is a short input-settling window; the address never moves. The record carries
the measured wordline width (50 % to 50 %) of every write cycle: at the minimum and at the 3 ns
reference, beside the 1 ns wordline plateau of the write-margin bench.

## Energy per access

`bench_energy.cir` is the access-time bench itself, so the accesses are the access record's six:
write 1, read, write 0, read, write 1, read at 8 ns period, CLK high 3 ns, inputs changing 3 ns
before each edge, address constant, D[0] toggling, Q[0] unloaded beyond the out latch. For each
cycle the supply energy (`VDD x Isupply`, the current through the VDD source) is integrated over one
clock period opening 3.5 ns before the cycle's CLK edge: the window holds the cycle's own input
transitions, the access and the precharge recovery after the CLK fall, and nothing of the
neighbouring accesses. The settled standby power of the same corner and stored pattern (`zeros`:
every cell 0; `one1`: every cell 0 except the addressed one) times 8 ns is subtracted.

Read energy is the mean of the `read0` and `read1b` accesses, write energy the mean of `write0`
and `write1b`; the first write's window opens 0.5 ns into the start-up transient and is reported
per access only. An access whose access-bench checks fail carries no energy figure.

## Standby leakage

The record's procedure: the stated pattern is set, CLK is low with CEN high (GWEN = WEN high,
D = 0, address static) so the enable latch takes the inactive value, CLK rises once at 2 ns and
stays high, the inputs never move. The supply current is the charge through VDD over 6 to 14 ns
divided by 8 ns; the standby power is the net energy over the same window divided by its length.
Each corner records CLK high, CENL high and ACT low at the end (the standby state).

## Backend

Batch only (`klt sim --backend batch --wait-for-capacity 600`, and `batch.capacity_wait_s` 600 in
each request). A failed submit exits 6 and does not fall back to a local grid. Each request is
split into jobs of 15 corners (`batch.max_units_per_job`) so a job's corners all run at once and
the job stays inside the fleet's whole-job ceiling; the artifacts directory of a record keeps the
shard maps, so lost shards can be finished with `klt sim <request> --backend batch --resume`.

## Records

`records/<UTC>/record.json` carries, per figure, the range over the corners with the corners'
names, the per-polarity minima, the measured wordline widths, the measured maximum of the standby
power across patterns and corners (the candidate worst corner `mos_ff`, 125 C, 1.32 V reported
beside it, never assumed), the job ids and the DUT scope; `pulse_*.json`, `energy.json` and
`leak_*.json` hold every corner. Controls, recorded not graded: the smallest grid width fails at
every corner, every energy access completed, every leakage corner was in the standby state. A
corner with a missing or non-numeric measurement is listed, never dropped. The script exits 0 iff
every request produced a report, no corner is errored and the controls hold.

Not established here: whole-macro (32 bit slice) energy and leakage, Monte Carlo, parasitics, wire
RC, a pulse grid finer than ratio 1.2, output-load dependence.

## Status

RECORD_STATUS_PLACEHOLDER
