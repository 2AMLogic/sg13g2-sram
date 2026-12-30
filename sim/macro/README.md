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
- `run_macro.sh [--typical] [--probe] [--reprocess]`: netlist freshness checks, the six grids on the batch fleet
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
minima, monotone behaviour assumed and checked per polarity). That figure is an upper bound. A lower
bound comes only from a demonstrated failure below it (`largest_demonstrated_failure_ns`: the cell
does not hold the written value, or the read is `fail`); `largest_failing_below_min_ns` also counts
widths whose read is only unverified, and the records up to `20261208T220408Z` carry only that field.
Each polarity is tested on every second grid point (ratio 1.44 between its points). A read is verified only when `Q[0]` takes a
value it did not hold: once failed reads leave `Q[0]` on the value a later read expects, that readback
cannot be told from a stuck output and the corner is recorded without a figure, with the reason.

Inputs (D[0], GWEN = WEN) switch 0.3 ns after CLK has fully fallen, in the CLK-low phase, so a
short CLK low phase is a short input-settling window; the address never moves. Below a 0.5 ns low
phase the switch has not finished when the next edge starts to rise, so the low sweep's four
narrowest points are excluded from the minima and the failure bounds (`per_width.stimulus_valid`). The record carries
the measured wordline width (50 % to 50 %) of every write cycle: at the minimum and at the 3 ns
reference, beside the 1 ns wordline plateau of the write-margin bench.

## Energy per access

The energy report of records `20261208T220408Z`, `20261226T013735Z` and `20261228T162755Z` ran `sim/array/bench_access.cir` before commit `6c154a2` added five ideal
monitor sources to it. They draw no supply current, so the figures are kept without a re-run; the
exception and both hashes are in each record's `closure_exceptions`, and `test_macro_post.py` fails
on any other difference between a report's netlist closure and the tree.

`bench_energy.cir` is the access-time bench itself, so the accesses are the access record's six:
write 1, read, write 0, read, write 1, read at 8 ns period, CLK high 3 ns, inputs changing 3 ns
before each edge, address constant, D[0] toggling, Q[0] unloaded beyond the out latch. For each
cycle the supply energy (`VDD x Isupply`, the current through the VDD source) is integrated over one
clock period opening 3.5 ns before the cycle's CLK edge: the window holds the cycle's own input
transitions, the access and the precharge recovery after the CLK fall, and nothing of the
neighbouring accesses. The settled standby power of the same corner and stored pattern (`zeros`:
every cell 0; `one1`: every cell 0 except the addressed one) times 8 ns is subtracted.

Read energy is the mean of the `read0` and `read1b` accesses, write energy the mean of `write0`
and `write1b` (both named accesses or no figure); the first write's window opens 0.5 ns into the start-up transient and is reported
per access only. An access whose access-bench checks fail carries no energy figure.

## Standby leakage

The record's procedure: the stated pattern is set, CLK is low with CEN high (GWEN = WEN high,
D = 0, address static) so the enable latch takes the inactive value, CLK rises once at 2 ns and
stays high, the inputs never move. The supply current is the charge through VDD over 30 to 38 ns
divided by 8 ns; the standby power is the net energy over the same window divided by its length.
A corner and pattern count only where the power over the preceding window (22 to 30 ns) is within
1 % of that figure; otherwise the corner is unmeasured, and so is the energy that would subtract it.
(Records up to `20261226T013735Z` integrated 6 to 14 ns, while the supply power was still settling.)
Each corner records CLK high, CENL high and ACT low at the end (the standby state). No storage
node is sampled, so a pattern label names the initialization only.

## Backend

Batch only (`klt sim --backend batch --wait-for-capacity 600`, and `batch.capacity_wait_s` 600 in
each request). A failed submit exits 6 and does not fall back to a local grid. Each request is
split into jobs of 15 corners (`batch.max_units_per_job`), which run at once on a 16-worker instance
and in two rounds on an 8-worker one, either way inside the fleet's 3600 s whole-job ceiling;
the record keeps the batch receipts and shard maps under `artifacts/<kind>/`.

To resume a request generated under `sim/build/`, copy the interrupted record to another checkout
of the same revision. From the repo root, set `record` to the copied record directory and `kind` to
the interrupted bench. Regenerate the request at its original depth so its relative bench path
matches the receipt. Add `--typical` to the request command if the original run used it.

```bash
(
  set -eu
  mkdir -p sim/build
  work=$(mktemp -d sim/build/run.XXXXXXXX)
  trap 'rm -rf "$work"' EXIT
  request="$work/.req_${kind}.json"
  python3 -I sim/macro/macro_post.py request "$kind" "$request" --netlist "$PWD/sim/macro/bench_${kind}.cir"
  klt sim "$request" --backend batch --resume --wait-for-capacity 600 \
    -o "$record/artifacts/$kind" --report-out "$record/reports/${kind}.json.gz" --format json
)
```

## Records

`records/<UTC>/record.json` carries, per figure, the range over the corners with the corners'
names, the per-polarity minima, the measured wordline widths, the measured maximum of the standby
power across patterns and corners (the candidate worst corner `mos_ff`, 125 C, 1.32 V reported
beside it, never assumed), the job ids and the DUT scope; `pulse_*.json`, `energy.json` and
`leak_*.json` hold every corner. Controls, recorded not graded: the smallest grid width fails at
every corner of the high sweep, every energy access completed, every leakage corner was in the
standby state. A corner the simulator reports as errored, or with a missing voltage sample, is
unmeasured, never a failing width. A carried report keeps its `closure_exceptions` entry only while
both hashes still hold; any other difference from the tree publishes no record. Each report, run or carried, must
hold the expected corner IDs, bench and measurements (`macro_post.py check`). A
corner with a missing or non-numeric measurement is listed, never dropped. The script exits 0 iff
every request produced a report, no corner is errored and the controls hold.

Not established here: whole-macro (32 bit slice) energy and leakage, Monte Carlo, parasitics, wire
RC, a pulse grid finer than ratio 1.2, output-load dependence.

## Status

Latest record `records/20261228T162755Z/`: leakage re-simulated on 2026-12-28; CLK-sweep and energy reports
carried from `20261226T013735Z` (`run_macro.sh --reprocess`; 45 corners, batch fleet; runner klt 0.10.0, ['c7i.4xlarge', 'c7i.8xlarge', 'm7i.4xlarge'],
97-586 s per corner; all
controls held; 8 corners have no settled standby power, so no standby or energy figure:
`mos_ss/1.080V/-40C`, `mos_ss/1.080V/25C`, `mos_ss/1.200V/-40C`, `mos_ss/1.320V/-40C`, `mos_tt/1.200V/-40C`, `mos_sf/1.080V/-40C`, `mos_sf/1.200V/-40C`, `mos_fs/1.200V/-40C`):

- Minimum clock pulse, CLK high (CLK low 2.5 ns): 1.075 ns (`mos_ff/1.200V/-40C`) to 3.210 ns (`mos_ss/1.080V/-40C`, `mos_ss/1.080V/25C`, `mos_ss/1.080V/125C`, the
  grid's top point, where write-1 with its readback fails at 1.858 ns and passes from 2.675 ns; write-0 at 2.229 ns writes but its read is unverified).
  These are upper bounds: the widest demonstrated failure is ratio 1.73 below at all 45 corners (write-1;
  write-0, which sets the figure, has none), and at the widest non-passing width the write had succeeded
  and the read was unverified at 30 of 45 corners. Wordline width at the minimum 1.08-3.25 ns; at the 3 ns reference 2.86-3.12 ns.
- Minimum clock pulse, CLK low (CLK high 3 ns): 2.229 ns to 2.675 ns (2.675 ns at 9 corners) over the 10 corners where each write polarity has a wordline rise and fall measured inside its write cycle at its own minimum (the other 32 corners with a figure are not established as pulse widths, below); no figure at `mos_ss/1.080V/-40C`, `mos_ss/1.080V/25C`, `mos_ss/1.080V/125C`: write-0 with its readback fails up to 2.229 ns and passes at 3.210 ns there, and write-1 with its readback is not verified at any width (once the earlier failed reads left Q[0] on a 1, its readback cannot be told from a stuck output). The 0.746 ns minima (22 corners) and 10 further corners are not established: at least one polarity has no wordline fall measured inside the write cycle before the sample point, and the bench does not yet require one. The 3 corners without a figure are unbounded above 2.229 ns, so 2.675 ns is not the worst case.
- Energy per access (37 corners): read 9455 fJ (`mos_ss/1.080V/125C`) to 29643 fJ (`mos_ff/1.320V/-40C`); write 9427 fJ (`mos_ss/1.080V/125C`) to
  31881 fJ (`mos_ff/1.320V/-40C`), standby-subtracted (the subtracted term, standby power x the 8 ns window, is 0.101 fJ to 140.3 fJ, at most 0.72 % of the access energy).
- Standby power (37 corners, each pattern): 12.63 nW (`mos_ss/1.200V/25C`) to 17538.2 nW (`mos_ff/1.320V/125C`, the candidate worst corner and the measured maximum). The lowest-leakage corners may be among the 8 without a figure.

`records/20261208T220408Z/` re-runs only the three leakage grids; its CLK-sweep and energy reports are the first
run's, copied unchanged (`record.json` `carried_reports`). `records/20261208T204528Z/` is that first run:
its two sweeps and its energy grid are valid, its three leakage grids errored in every corner because a
`.meas` card that read a subcircuit node by its dotted name (`v(xal.cenl)`) made ngspice's transient
operating point singular at that node, while the 3 ns probe, which then used other cards, passed. The
benches now read the standby state through two monitors, the probe runs the real cards retimed, and the
leakage grids were re-run (their first re-run lost shards to Spot reclaims and a full fleet; the
reports are the resubmits', `record.json` `note`). A second full run was started and abandoned when
a Spot reclamation interrupted one of its CLK-low jobs; it is not recorded. klt's per-request completion record (a copy of
the report) is not kept under `artifacts/`.
