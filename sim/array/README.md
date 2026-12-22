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
That record claims no macro-port coverage: `bench_access.cir` exercises one real data slice (`XS[0]`). The
full-word bench below is the macro-port comparison.

## Full-word write and neighbor readback through the macro port (#373)

`bench_word.cir` (generated by `word_readback.py gen-bench` from `design/macro/macro.spice`; `--check` in the
run script and `test_word_readback.py` fail if it is stale) instantiates the whole macro at its synchronous port:
address, control and data latches, decoder, all 32 bit slices (two bit-line pairs x 128 cells each, precharge,
mux, sense amp and write driver) and the output latch, with both precharges of every slice on one `PRE_B`.
Every cell starts from a known state (`.ic`; the operating point is skipped with `uic`, and KLU orders the
8192-cell matrix in 0.2 s where SPARSE 1.3 did not finish in 15 min). Two neighbors of target `0x5A` are
preloaded and read back before the target writes: `0x5B`, the other column-mux address on the row
(`0x3C3CC3C3`), and `0x58`, the row below in the same column (`0x96966969`). The target is written with
`0xA5A55A5A`, then with its complement; after each write the target and both neighbors are read. All 32 `Q`
pins are sampled 1 ns before the next edge of each of the 8 reads. In every read cycle `D` carries the
complement of the expected word, so a D-to-Q feedthrough cannot pass. A read passes when the word equals the
expected one and every pin is within 10 % of its rail; an absent sample never passes and is reported as absent,
not as a mismatch. Functional readback alone establishes no analog margin.

- `word_readback.py`: `gen-bench`, `request`, `reduce` (expected and observed word per address, the lanes that
  differ), `pilot-requests`, `pilot-verdict`, `grid-requests` and `assemble-record` (`word_readback.json`,
  `negctl_word.json`, `record.json`, `SUMMARY.md`; the revision, mask interface, stimulus, PDK and simulator
  identities and the batch job ids are bound through the submission sidecars and the klt receipts).
  `test_word_readback.py` tests all of it without a simulator.
- `run_word_readback.sh` is batch-only and phased, because one corner is hours of engine time (2026-12-21, one
  local core: about 3.5 s per accepted timestep, 190 steps per cycle, 10 cycles):
  `pilot` creates `records/<UTC>/` and submits the integration pilot with `--submit-only` on the fleet's
  `simlong` profile (7200 s ceiling; the jobs outlive the client), `collect <record>` re-attaches by job id
  and writes `pilot.json`, `grid <record>` launches the 45-corner grid and the 0.15 um weak-driver control at
  the validated configuration and refuses without one, `assemble <record>` writes the record. A later
  `pilot <record>` verifies the original requests, circuit and PDK pin before submitting any remaining
  variants. Both pilot retry and collection recover job IDs from the launch receipts even if the client
  stopped before saving its submit response. The grid and control requests archive the retry setting used
  by the batch client. Rerunning `grid <record>` after assembly preserves the finalized record.

**Pilot record `records/20261222T041951Z/`** (mos_tt / 1.20 V / 25 C; client klt 0.10.11.dev144, whose receipt
digest equals the 0.9.2 fixture's, runner klt 0.10.0). Each variant is one job on an m7i.4xlarge:

| Variant | Settings | Job | Result |
|---|---|---|---|
| `r500` | `reltol` 1e-2, `abstol` 1e-9, `vntol` 1e-4; 500 ps cap | `klt-sim-c156567f2ab2` | Engine abort: `timestep too small` at 21.38 ns (node `qm0`, the first write cycle) after 505.5 s. The relaxed set is refuted for this bench. |
| `d500` | ngspice defaults; 500 ps cap | `klt-sim-b6ab0f19080a` | Did not finish: `ngspice did not complete within 7080s, killed` (7080 s of engine time, job 7101 s, peak 5.2 GB). 7080 s is a lower bound on its runtime. |
| `d50` | ngspice defaults; 50 ps cap | `klt-sim-06b9a6eb2314` | Spot reclaimed the job after 6955 s of job elapsed time (06:17:44Z). No engine report was available. |
| `r50` | relaxed; 50 ps cap | `klt-sim-48db773816b9` | Complete: 84 ns in 2314 s of engine time (job 2325 s, peak 7.2 GB), every read correct, every `Q` pin at its rail. |

`collect` writes `pilot.json` once every job is terminal or its status confirms a Spot reclamation.
A reclaimed job with no report is recorded as unobserved. Each report must name the job whose receipt
matches the request for that variant. Pilot comparisons and campaign assembly require matching pinned
model source hashes, staged model hashes on every worker and OSDI preload hashes. The 500 ps and 50 ps
runs at the chosen tolerances must both complete, read every word back and agree within 10 mV on every sampled `Q` pin. A relaxed candidate
must also agree with the default tolerances at its own step size. The candidate's runtime x 1.6 (the
access grid's worst/typical engine-time ratio, 1.50, with headroom) must fit the selected profile's
unit timeout. Default tolerances take priority. The same relaxed set at the 500 ps cap aborted where
the 50 ps cap completed: the cap, not only the tolerance, decides whether this deck integrates. Until
a campaign record is available, the four `256x32` readback rows per corner stay `missing` in
[the characterization table](../characterization/README.md).

**Outcome of `records/20261222T041951Z` (`pilot.json`: `decision: needed`).** No validated configuration
fits a job ceiling. At the default tolerances the 500 ps run did not finish the 84 ns bench in 7080 s and
the 50 ps run was lost to Spot at 6955 s; the relaxed set is refuted because its 500 ps run aborted.
Only the relaxed 50 ps run completed (2314 s, every word read back), and it has no completed
default-tolerance reference at 50 ps to be validated against. The grid is not launched; the job ids and
runtimes above are the record for the decision the issue asks for.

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
Statistical signoff still requires both writes on one column and driver realization, trip sweeps
that preserve that selected cell's mismatch, PVT coverage and a yield-grade sample count.
Parasitic-extracted timing and wordline and bit-line wire RC also remain open.

## Status

Latest grid record: `records/20261028T135153Z/` (45 corners, batch fleet, runner klt 0.8.0, ngspice 42; all
corners pass, all three negative controls detected). Worst read SNM in situ 145 mV
(mos_fs/1.080V/125C); worst write margin 250 mV (mos_sf/1.080V/-40C);
slowest read-of-1 access 3.2241 ns (mos_ss/1.080V/25C). A second record from the item 9 attestation
run (`run_all.sh`) sits beside it; records are never overwritten.
