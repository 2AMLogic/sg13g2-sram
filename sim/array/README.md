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

## Write-margin Monte Carlo (paired single-column across PVT, #359)

`bench_write_mc.cir` (generated from `bench_write.cir` by `write_mc.py gen-bench`; `test_write_mc.py` checks it
is current) exercises both write polarities on **one** loaded column instance `Xc` (128 cells per bit line; no
independent `Xd` column and no standalone `Xw` trip cell):

- Period 0 (`0..4 ns`): driven write-0 on `Xc`.
- `3.50..3.95 ns`: inter-phase reset sets `Xc` to the write-1 initial state (matching `bench_write.cir`'s `Xd`) so
  a failed write-0 cannot corrupt the write-1 starting state.
- Period 1 (`4..8 ns`): driven write-1 on the same `Xc` column, write driver and selected cell `Xc.XC0`.
- Periods 2..34 (`8..140 ns`) and 35..67 (`140..272 ns`): mux and precharge disconnect, and the 33-level write-0
  and write-1 trip sweeps run directly on `Xc.XC0` through low-resistance bit-line switches, preserving the exact
  selected-cell mismatch draw across both driven writes and both trip sweeps.

Each sample is reduced to the smaller driver-inclusive margin bracket `[margin_lo_v, margin_hi_v)` across
write-0 and write-1, graded against the adopted `spec/sram.md` lower specification limit of **25 mV inclusive**
(`>= 25,000 uV`, rounded half-up to integer microvolts; `exclusive_min: false`).

- `write_mc.py`: `gen-bench`, `request` (all 45 PVT mismatch corners of `spec/sram.md`: 5 process `*_mismatch`
  x 3 supply x 3 temperature, `--typical` for `mos_tt_mismatch / 1.20 V / 25 C`, default `n = 40` per corner,
  `batch.capacity_wait_s` 600), `reduce` (per-corner and per-sample trip brackets, `L_drv`, paired margins,
  same-column correlations, exact Clopper-Pearson 95% empirical yield bounds for both certain-pass and
  possible-pass counts with functional failures counted in both, and exact bracket-propagated `Cpk` and
  `sigma_to_spec` 95% confidence intervals; `--samples-out` writes the `klt yield` sample set). `test_write_mc.py`
  tests bench generation, single-column pairing, LSL rounding, Clopper-Pearson bounds and bracket propagation
  without a simulator.
- `run_write_mc.sh [--n N] [--negctl-n M] [--typical] [--skip-netlist-check]`: checks `bench_write_mc.cir` and
  `design/column/column.spice` freshness, submits one `klt sim --batch-set` of `main` (default 45 PVT corners x
  40 samples = 1,800 paired realizations), `negctl` (default 16 samples at `mos_tt_mismatch / 1.20 V / 25 C` with
  0.15 um write-driver stacks through the exact same bench and code path) and `repeat` (2 typical-corner samples
  at the same seed, verified bit-for-bit against `main`), cross-checks Clopper-Pearson intervals against
  `klt yield`, and writes `records/<UTC>/` (`record.json`, `SUMMARY.md`, compressed reports/reductions, yield
  reports).
- `tf_*` flip-time probes carry `on_unreached: "null"`: a driver too weak to flip the cell is a graded functional
  failure, not an errored run; crossings at or after the driven period's final sample (`3.4` / `7.4 ns`, during
  reset) are rejected. Measurements read `FIND v(node)` from difference nodes (`dsel`, `dhs`): ngspice allows 99
  `par()` calls per input file.

PVT campaign record `records/20261214T082911Z/` (`n = 40` per corner x 45 PVT corners = 1,800 paired realizations,
seed `20261029`, LSL `25 mV` inclusive, column netlist freshness verified):
- Sample-size justification: at `n = 40` per corner, zero failures gives an exact 95% Clopper-Pearson lower bound
  of `0.9119` (`+/-4.40%` half-width, 3.5x tighter than the pilot's `+/-15.4%`) and a Bissell 95% CI relative
  half-width of `+/-22.2%` on `Cpk` and `sigma_to_spec`.
- Results: `1,799 / 1,800` certain and possible pass (`0` functional failures, `0` ambiguous samples, `1`
  simulator abort: ngspice `timestep_too_small` at `mos_ff_mismatch/1.320V/25C/mc1` at `t = 85.12 ns`, counted
  conservatively as a failure in both certain-pass and possible-pass yield: `39/40`, 95% CP CI `[0.8684, 0.9994]`;
  all other 44 corners `40/40`, 95% CP CI `[0.9119, 1.0000]`).
- Worst corner by margin and capability: `mos_sf_mismatch/1.080V/-40C` (`min margin_lo_v = 200.03 mV`,
  `mean = 248.77 mV`, bracket-propagated 95% `Cpk` CI `[2.032, 7.556]`, `sigma_to_spec` CI `[6.095, 22.667]`).
- Negative control (0.15 um write driver, `n = 16` at `mos_tt_mismatch/1.200V/25C`): `0/16` certain pass, `0/16`
  possible pass, `16/16` functional fails, `0` errored, mean lower-bracket margin `-72.85 mV`, bracket-propagated
  95% `Cpk` CI `[-1.835, -0.362]`, `detected = true`. Same-seed repeat reproduced `mc0..1` bit for bit; all 90
  per-corner Clopper-Pearson intervals matched `klt yield`.
- Limitations: schematic pre-layout column (no bit-line/wordline wire RC or resistive VSS return), stiff-VDD
  complement during trip sweeps, fixed 1.95 ns `L_drv` sample timing, no numeric `target_yield`. Standalone
  bitcell mismatch remains tracked in #68.

Historical pilot record `records/20261208T102955Z/` (#349, preserved untouched; `n = 10`, seed `20261029`,
`mos_tt_mismatch / 1.20 V / 27 C` only, exclusive `0 V` limit, independent `Xc`/`Xd`/`Xw` instances): 10/10
samples passed (mean margin 397 mV, 95% CP lower bound 0.69), negative control failed 4/4 samples (-88 mV).

## Deterministic write signoff evidence (#358)

`write_signoff.py` and `run_write_signoff.sh` collect deterministic write evidence across PVT on the batch fleet
with staged model inputs verified on every worker shard (`sim/pdk.json` `v0.3.0`, `ngspice-47`):

- Extracted-`XC0` write waveforms: substitutes the LVS-matched PDK-parasitic `sg13g2_sram_bitcell_6t` for `XC0`
  in `Xc` and `Xd` inside schematic `column.spice`, traces `BL`/`BLB` through `RBL_t0`/`RBLB_t0` (`1.9828 ohm`)
  to `BL__t0`/`BLB__t0`, and aligns cell-pin and access-device waveforms to the selected cell's `Q - QB` crossing
  at `mos_tt/1.200V/27C` and `mos_fs/1.080V/-40C`.
- Stiff-VDD and saved high-side waveform replay trip sweeps at TT and FS for both write polarities (25 mV
  and 2 mV grids). Each sweep uses `|Q - QB| > 0.5 V` at pulse end and hold. The replay prescribes one
  waveform per polarity across the trial levels.
- Verified 45-corner deterministic write grid (`bench_write.cir`) and `0.15 um` weak-driver negative control, plus
  the 45-corner shared-`PRE_B` access bench (`bench_access.cir`) extended with half-selected `Q - QB` (during and
  after each write) and unselected BL/BLB minimum while `WL[45]` is high.

The [write-signoff summary](records/20261213T023102Z/SUMMARY.md) replays the
[original fleet campaign](records/20261213T011450Z/). The
[grid and control replay](records/20261213T040704Z/SUMMARY.md) records the trips and verdicts
under the resolved-trip and 25 mV grading rules. The six source model hashes match the pinned release
and the staged hashes match all 12 workers' shard reports. The worker image PDK stamp was unavailable.
The client and workers reported the same ngspice-47 banner and different binary SHA-256 hashes.
The archived control reported two unreached crossing errors with a successful simulator exit. New control
requests mark those crossings nullable. At FS, loading lowers the highest passing sampled level by 2 mV
on the 2 mV grid. The continuous threshold reduction can approach 4 mV.

To replay the original measurements into a new directory, run
`python3 -I sim/array/write_signoff.py assemble-record sim/array/records/20261213T011450Z <stamp> sim/array/records/<stamp>`
from the repository root. All 45 deterministic write
corners pass (worst `249.80 mV` at `mos_sf/1.080V/-40C`), weak-driver control is detected (`-64.21 mV`), and all
45 shared-`PRE_B` access corners retain the half-selected bit (`0`) while the floating unselected bit line discharges
below `0.6 V` (to `-3.28..+23.67 mV`) during the ~3 ns wordline pulse. The 25 mV deterministic guard band remains
provisional pending full-macro PEX (#107, #108, #30), shared-precharge resolution, and PVT mismatch signoff (#359).
No macro-port coverage is claimed: `bench_access.cir` exercises one real data slice (`XS[0]`); macro-port coverage
requires complementary 32-bit writes and readback of addressed and neighboring words through `design/macro/macro.spice`.

## Backend

Batch only (`klt sim --backend batch`). A failed submit exits 6 and does not fall back to a
local grid. Local ngspice 42 cannot load the OSDI v0.4 models (`sim/bitcell/README.md`).

## Records

`records/<UTC>/record.json` holds the worst margin per bench with its corner, the failing
corners, the batch job ids, the negative-control detections and what is not established.
Failing corners are recorded, not hidden; the script exits 0 when the run completed and all
negative controls were detected.

The deterministic write check requires a margin of at least 25 mV at each of the 45 corners
after rounding half-up to integer microvolts.
The paired single-column PVT mismatch campaign (`records/20261214T082911Z/`, #359) exercises both
driven writes and both trip sweeps on one column realization (`Xc`) across all 45 PVT corners (`n = 40`
per corner, 25 mV inclusive LSL, bracket-propagated `Cpk`/`sigma_to_spec` CIs and exact Clopper-Pearson
certain/possible yield bounds).
Parasitic-extracted timing and wordline and bit-line wire RC remain open.

## Status

Latest grid record: `records/20261028T135153Z/` (45 corners, batch fleet, runner klt 0.8.0, ngspice 42; all
corners pass, all three negative controls detected). Worst read SNM in situ 145 mV
(mos_fs/1.080V/125C); worst write margin 250 mV (mos_sf/1.080V/-40C);
slowest read-of-1 access 3.2241 ns (mos_ss/1.080V/25C). A second record from the item 9 attestation
run (`run_all.sh`) sits beside it; records are never overwritten.
