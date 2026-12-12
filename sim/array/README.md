# sim/array

Array-level benches over the spec's 45 corners (`spec/sram.md`: 5 process x 3 supply x
3 temperature). Organization: mux 2, 128 cells per bit line, 2 bit-line pairs per I/O.
Everything is **simulated** (schematic netlists, no parasitics).

| Bench | Measures | Netlist under test |
|---|---|---|
| `bench_snm.cir` | read SNM in situ: the selected cell with 127 unselected cells, precharge, mux and sense-amp input on its bit-line pair | `design/column/column.spice` |
| `bench_write.cir` | write margin through the real write driver, 1 ns wordline pulse (`spec/write-pulse-width-decision.md`) | `design/column/column.spice` |
| `bench_access.cir` | access time (CLK edge to valid `Q`) for reads of 1 and 0, and write completion (cell flip after the CLK edge) for writes of 1 and 0; full control, decode and latches, one real bit slice, the other 31 as load | `design/macro/macro.spice` |

- `array_post.py`: builds the `klt sim` requests (45-corner grid or `--typical`), generates
  `bench_access.cir` from `macro.spice` (`gen-access`, `--check` in the run script), builds
  the negative-control netlists, and extracts per-corner results. A corner with a missing or
  non-numeric measurement counts as failing; it is never dropped. A margin is `null` when
  the cell did not flip. `test_array_post.py` tests all of it without a simulator
  (`python3 -I sim/array/test_array_post.py`).
- `run_array.sh [--typical]`: netlist freshness check, three negative controls
  (beta 0.25 cell must read a lower SNM; a 0.15 um write driver must fail the write bench and
  the access bench), the three grids, then `records/<UTC>/` (append-only).

## Write-margin Monte Carlo (driven column, both polarities)

`bench_write_mc.cir` (generated from `bench_write.cir` by `write_mc.py gen-bench`; `test_write_mc.py` checks it
is current) replaces the 33 standalone trip cells with one cell, `Xw`, which runs the 33 bit-line
levels back to back for both polarities. Each sample uses an independent driven column for each
low-level measurement: `Xc` for write-0 over 1 and `Xd` for write-1 over 0 (128 cells per bit line).
The reducer calculates the smaller `L_trip - L_drv` per sample using those three instances.
The pilot grades its margin against an exclusive 0 V lower limit. The proposed 25 mV guard band
applies to the [deterministic corner check](../../spec/write-margin-definition-decision.md#guard-band-and-net-bias).

- `write_mc.py`: `gen-bench`, `request` (mos_tt_mismatch, 1.20 V, 27 C, `batch.capacity_wait_s` 600),
  `reduce` (per-sample trip bracket, `L_drv`, margins, driver/cell correlation; `--samples-out` writes the
  `klt yield` sample set). `test_write_mc.py` tests it without a simulator.
- `run_write_mc.sh [--n N] [--negctl-n M] [--skip-netlist-check]`: one `klt sim --batch-set` of the run, a
  negative control (write-driver stacks at 0.15 um, same bench, request, seed and reducer) and a 2-sample repeat
  at the same seed (must reproduce samples 0 and 1 bit for bit), then `klt yield`, into `records/<UTC>/`.
- Trip resolution: the trip level is read off the 25 mV grid, so the true level lies in
  `[top, top + 25 mV)`. The yield grade uses the lower end; `ambiguous_count` / `pass_if_upper_end` in the record
  show how many samples the resolution could change.
- The trip cell and the column's selected cells are separate instances, so their draws are independent; the
  record reports the correlation of `L_drv` with `L_trip` instead of assuming one. Mismatch is on for every
  device of both column copies and the trip cell.
- `tf_*` flip-time probes carry `on_unreached: "null"`: a driver too weak to flip the cell is a graded failure,
  not an errored run. Measurements read `FIND v(node)` from difference nodes: ngspice allows 99 `par()` calls
  per input file.

Pilot record `records/20261208T102955Z/` (n = 10, seed 20261029, typical point only): 10/10 samples pass, no
ambiguous sample; mean combined margin 397 mV (min 375 mV); `klt yield` 95 % Clopper-Pearson lower bound 0.69, so
this is a cost and plumbing pilot, not a yield claim. The driven low level barely moves with mismatch
(mean 0.19 / 0.17 mV, sd 3 uV), so the margin spread is the trip cell's. Correlations at n = 10 are noise
(`L_drv`-`L_trip`: 0.06 write-0, -0.72 write-1). The negative control (weak driver) fails all 4 samples (mean margin
-88 mV) through the same code path; the repeat reproduced the samples. Wall time of the pilot: about 37 min
for 16 samples on the fleet, roughly 6 min of engine time per sample.

## Backend

Batch only (`klt sim --backend batch`). A failed submit exits 6 and does not fall back to a
local grid. Local ngspice 42 cannot load the OSDI v0.4 models (`sim/bitcell/README.md`).

## Records

`records/<UTC>/record.json` holds the worst margin per bench with its corner, the failing
corners, the batch job ids, the negative-control detections and what is not established.
Failing corners are recorded, not hidden; the script exits 0 when the run completed and all
negative controls were detected.

The deterministic write check requires a margin of at least 25 mV at each of the 45 corners.
Statistical signoff still requires both writes on one column and driver realization, trip sweeps
that preserve that selected cell's mismatch, PVT coverage and a yield-grade sample count.
Parasitic-extracted timing and wordline and bit-line wire RC also remain open.

## Status

Latest grid record: `records/20261028T135153Z/` (45 corners, batch fleet, runner klt 0.8.0, ngspice 42; all
corners pass, all three negative controls detected). Worst read SNM in situ 145 mV
(mos_fs/1.080V/125C); worst write margin 250 mV (mos_sf/1.080V/-40C);
slowest read-of-1 access 3.2241 ns (mos_ss/1.080V/25C). A second record from the item 9 attestation
run (`run_all.sh`) sits beside it; records are never overwritten.
