# bitcell characterization

Hold SNM, read SNM and write margin of the 6T cell in `design/bitcell/` at the
reference sizing, over the spec's 45 corners (`spec/sram.md`, Corner set).
Every number here is **simulated** (ngspice + PSP103 through OSDI), schematic
level: no parasitics, no Monte Carlo, no array -- the post-layout
(schematic-vs-extracted) re-run is the last section of this file.

```bash
sim/bitcell/run_bitcell.sh     # new record under records/<UTC>/, never overwritten
sim/bitcell/run_pex.sh         # post-layout re-run (klt pex), same record convention
python3 sim/bitcell/test_bitcell_post.py
python3 sim/bitcell/test_measure_pex.py
```

- `bench_snm.cir` + `request_snm.json`: DC butterfly, hold (WL low) and read (WL
  and both bit lines at VDD). The storage loop is broken by forcing one storage
  node of a full cell (instance a: force Q, read QB; instance b: force QB, read
  Q), so no device is duplicated outside the schematic. The sweep is normalised
  (0..1 x VDD) so it follows the supply corner.
- `bench_write.cir` + `request_write.json`: 33 cells, bit-line low level 0 to
  0.8 V in 25 mV steps, BLB at VDD, one 1 ns wordline pulse
  (`spec/write-pulse-width-decision.md`; `pw` in the bench, swept by the run). A cell flipped if Q < QB at the end of
  the pulse and still at 2.5 ns. **Write margin = highest bit-line low level
  that still flips**, so it is positive when the bit line need not reach 0 V,
  with 25 mV resolution (a quantisation, not a measurement noise floor). If the
  cell does not flip with BL at 0 V the margin is recorded as null (not positive).
- `bitcell_post.py`: SNM extraction and write-margin reduction.
- Negative control (typical point): pull-downs 150 nm and access 600 nm
  (beta 0.25). The script exits non-zero unless its read SNM drops below the
  reference cell's.

## SNM definition

SNM is the side of the largest square inscribed in a butterfly eye (Seevinck),
the minimum over the two eyes, computed exactly on the sampled polylines (the
same construction as `klt sim`'s native `snm` measurement, which the fleet
runner does not support yet, so it runs here). `sim/lib/common/snm_extract.py`
is run on the same curves and its value is kept as `*_snm_vgap_v`: it measures
the maximum **vertical** gap between the curves, which over-reads the square
(by 10-50% on these curves, e.g. typical hold 0.562 V vs 0.486 V). The recorded
margin is the square. A cell with no eye falls back to `snm_extract.py`'s signed
bistability deficit (<= 0), so a failing corner is counted, not dropped.

## Backend

Every run goes to the batch fleet, including the typical point, because this
host's ngspice (42) cannot load the OSDI v0.4 models (`sim/README.md`: ngspice >=
43 is needed). A failed submit exits non-zero; nothing falls back to a local
loop. The fleet runner is klt 0.7.0, which lacks `snm` and `initial_conditions`;
the benches avoid both (`.ic` cards, waveforms post-processed here).

## Results (first record, `records/20261023T231238Z/`)

Reference sizing, PDK v0.3.0, batch fleet runner klt 0.7.0 / ngspice 42 + OSDI.

| | Typical (mos_tt, 1.20 V, 27 C) | Worst of 45 corners |
|---|---|---|
| Hold SNM | 0.486 V | 0.390 V (mos_ff, 1.08 V, 125 C) |
| Read SNM | 0.213 V | 0.143 V (mos_fs, 1.08 V, 125 C) |
| Write margin | 0.400 V | 0.250 V (mos_sf, 1.08 V, -40 C) |
| Negative control read SNM | 0.131 V (< 0.213, detected) | |

All three are strictly positive at all 45 corners, at the reference sizing.
This is a deterministic, schematic-level result; the spec's Monte Carlo evidence
and the rail-sharing decision are **not** done here.
`record.json` holds the summary, `grid_*.json`/`typical_*.json` every corner,
`curves/` the extracted voltage-transfer curves, `reports/` the `klt sim`
reports.

## Write-pulse window (record `records/20261029T225412Z/`)

The two open checks of `spec/write-pulse-width-decision.md`, run on the batch
fleet (klt 0.8.0 / ngspice 46) with the 1 ns pulse unchanged. Nothing in `spec/`
was edited; the decision record stays Proposed.

- **Flip time.** `tflip_0` is the time from 50 % WL rise to Q = QB for the cell
  with BL at 0 V, in all 45 corners (`grid_write.json`, `flip_time_s`). Slowest:
  **36.7 ps at mos_ss / 1.08 V / 125 C**, about 3.6 % of the 1.02 ns window
  between the 50 % wordline edges; every corner flips well inside it
  (`write_flip_time` in `record.json`). The window is not what limits the write.
- **0.5 / 1 / 2 ns sweep** (`write_pulse_sweep.json`, `sweep/`). The three worst
  write-margin corners of the 1 ns record are mos_sf / 1.08 V / -40 C (0.250 V),
  mos_sf / 1.08 V / 25 C (0.275 V) and a tie at 0.300 V (mos_ss and mos_tt,
  1.08 V, -40 C). `klt sim` corners are a Cartesian grid, so the sweep runs
  {sf, ss, tt} x 1.08 V x {-40, 25} C (6 corners), which contains all four.

  | Write margin (V) | 0.5 ns | 1 ns | 2 ns |
  |---|---|---|---|
  | mos_sf / 1.08 V / -40 C | 0.250 | 0.250 | 0.250 |
  | mos_sf / 1.08 V / 25 C | 0.275 | 0.275 | 0.300 |
  | mos_ss / 1.08 V / -40 C | 0.300 | 0.300 | 0.300 |
  | mos_tt / 1.08 V / -40 C | 0.300 | 0.300 | 0.300 |
  | mos_ss / 1.08 V / 25 C | 0.325 | 0.325 | 0.325 |
  | mos_tt / 1.08 V / 25 C | 0.325 | 0.350 | 0.350 |

  The margin depends weakly on the width: at most one 25 mV step between any two
  widths. The 1 ns column equals the 45-corner values for these corners.
  Both are schematic-level and, like everything above, simulated; the flip time
  is one cell with no bit-line or wordline RC.

## Write-margin cost pilot

With the pinned PDK from the cold start, a configured batch submitter and
`klayout-tools==0.10.0` on PATH, run
`sim/bitcell/run_write_pilot.py --yield-klt <path to klt 0.9.2>`, where the
second klt comes from a `klayout-tools[yield]==0.9.2` install. The fleet runner
refuses a 0.9.2 client, so only the local `klt yield` step keeps the repo pin.
Use `--dry-run` to validate the request set. At 1.20 V and 27 °C the pilot
pairs the single-cell 33-level sweep from #68 (25 mV grid) with klt's falling
source search (6.25 mV bracket tolerance) for 10 and 30 mismatch draws with
seed 20261029. Both use the pulse-end and retention observations. The control
compares each searched bracket with the interval above the recorded highest
passing grid level at all 45 deterministic corners and the separate typical
point. A 300 s unit timeout permits 11 units per job under the 3,600 s ceiling
with 120 s overhead. The runner splits larger requests automatically.
Each completed record under `records/<UTC>/` includes the per-draw margins,
yield reports and the cost table for #68. Wall time spans first submission to
last collection for each request. Engine unit-hours sum each draw's ngspice
runtime and exclude provisioning and idle time. The small pilot measures cost
only. The statistical campaign and its budget decision remain with #68.

On a busy fleet, `--capacity-wait SECONDS` raises the 600 s that each request
waits for a launch. If the run is interrupted or a request is refused, pass
`--resume DIR` (the work directory printed at start) to re-attach to the shard
jobs recorded there. Wall time includes time queued for capacity.
If every request returned a report but post-processing failed, `--collect DIR`
rebuilds the record without submitting. A unit on which ngspice crashed
(`engine_killed`) has no margin: a draw is counted `errored` in the yield sample
set, and a deterministic corner counts as not agreeing.

## Post-layout re-run (`klt pex`, issue #228)

The same three margins, schematic leg vs parasitic-extracted leg, on the
LVS-matched bitcell layout `layout/bitcell/sg13g2_sram_bitcell_6t.gds`:

```bash
sim/bitcell/run_pex.sh        # new record under records/<UTC>/, never overwritten
python3 sim/bitcell/test_measure_pex.py
```

- `klt pex --deck sg13g2 --pdk ihp-sg13g2 --backend batch --measure-command`:
  extraction is `klt pex`'s own (lumped star R per net, C to the deck's
  substrate net `vsubs`, deck-default parasitic settings); each leg is measured
  by `measure_pex.py`, which stages the benches above around whichever netlist
  the leg is handed and reduces with `bitcell_post.py` (SNM is not a `.meas`
  row, so the testbench mode cannot drive it). `pex_reference.spice` is the
  pin-order adapter (the extraction's top is
  `sg13g2_sram_bitcell_6t BL BLB Q QB VDD VSS WL`; the schematic declares
  `bitcell BL BLB WL VDD VSS Q QB`); both legs run byte-identical bench text.
- Corners: the one bounding each margin in the 45-corner schematic grid plus
  the typical point (`mos_fs`/1.08 V/125 C read, `mos_sf`/1.08 V/-40 C write,
  `mos_ff`/1.08 V/125 C hold, `mos_tt`/1.20 V/27 C): 12 delta rows, all `pass`.
- Batch fleet only; job ids are in the record. `layout/verify.sh` step 11
  re-runs the PDK-free extraction and checks its digest against the record.

Results (record `records/20261120T230551Z/`, envelope status `pass`, 12 rows,
0 failed, 0 errored; the run was minted twice against the fleet -- the first
envelope carried an absolute harness path in `measurement.command` and was
discarded before commit in favour of the repo-relative argv fix in
`run_pex.sh` -- and every value reproduced bit for bit across the two mints):

| Corner | hold SNM sch → ext | read SNM sch → ext | write margin sch → ext |
|---|---|---|---|
| mos_fs, 1.08 V, 125 C | 0.403574 → 0.403574 V (-0.000%) | 0.142974 → 0.142979 V (+0.004%) | 0.425 → 0.425 V (0%) |
| mos_sf, 1.08 V, -40 C | 0.460866 → 0.460866 V (-0.000%) | 0.246153 → 0.246155 V (+0.001%) | 0.250 → 0.250 V (0%) |
| mos_ff, 1.08 V, 125 C | 0.389837 → 0.389836 V (-0.000%) | 0.153844 → 0.153849 V (+0.003%) | 0.400 → 0.400 V (0%) |
| mos_tt, 1.20 V, 27 C | 0.485833 → 0.485833 V (-0.000%) | 0.213170 → 0.213177 V (+0.003%) | 0.400 → 0.400 V (0%) |

The schematic leg reproduces `records/20261028T143337Z` exactly (0.0 V
difference on all three margins at the typical point) -- the strongest
pin-order check available: a swapped pin collapses read SNM, it does not
perturb it by microvolts.

Extraction disclosures, quoted from the envelope: `body_bias.status` is
**`biased`** (`unbiased_device_count: 0`) -- the in-cell tie decision of
`layout/README.md` holds in the extracted netlist. `model_mismatch` is
**`null`**: the PDK-bound extraction instantiates the same
`sg13_lv_nmos`/`sg13_lv_pmos` device cards as the schematic (the PDK-free
deck binds generic `nfet`/`pfet` classes instead and reports
`model_mismatch.kind: model_set`, which is why the measured run is PDK-bound).
`extraction.model` is, verbatim:

- capacitance: "net-to-ground for every net's own (non-coupled) area/perimeter, plus net-to-net for the vertical-overlap coupling `coupling` describes below -- a coupled net pair gets a direct capacitor between their two hub nodes, not just capacitors to the deck's ground/substrate net"
- coupling: "vertical overlap (crossover) unconditionally -- where one net's conductor on an adjacent metal level sits directly over another *distinct* net's conductor, that overlap area is charged between the two nets instead of to ground (issue #760) -- plus lateral (same-layer, sidewall) coupling, but only for a net pair naming one of the caller's declared `--critical-net` nets (issue #976): facing-edge length within that layer's own minimum-spacing lookback is charged between the two nets, *additively* (not deducted from either net's substrate fringe term, unlike the vertical case -- a known simplification). Any same-layer pair with neither side named `--critical-net`, and fringe shielding in general, are still not modelled"
- resistance: "single lumped series resistance per net, distributed as a star across that net's device terminals (issue #592) -- not a per-segment, distributed RC ladder, *unless* `--distributed-rc` names this net via `--critical-net` (issue #977, Epic #709 Phase 2b): then the net's terminals are ordered along their approximate physical spread and its total R/C is broken into a chain of per-segment resistors (segment length proportional to inter-terminal distance) with a ground capacitor at each terminal node (proportional to its adjacent segment length/2), instead of one star hub -- still an approximation (terminal position is a device-placement proxy, not true per-segment routing geometry), but a strictly finer-grained one than the single-hub star"
- frequency: "quasi-static -- one frequency-independent R and C per net; no skin effect, no distributed transmission-line behavior"

**Why the deltas are this small.** Six of the top's seven nets -- BL, BLB,
Q, QB, VDD and VSS, exactly the nets the record's `parasitics_per_net`
lists -- gained only their lumped star resistance and one C to `vsubs` (per
net, from the record): BL/BLB 1.983 Ω
(one terminal) + 0.326 fF, Q/QB 1.519 Ω over five terminals (0.21-0.36 Ω
each) + 0.233 fF, VDD 0.641 Ω over four + 0.116 fF, VSS 0.715 Ω over six +
0.128 fF; no net-to-net coupling capacitor was extracted (no `--critical-net`
was declared and no distinct-net vertical overlap was charged). The SNM rows
are DC operating points, where only the R drops shift the solve -- at the
bench's microamp-range cell currents, sub-2 Ω drops are microvolts, which is
the ±0.004% the table shows (read SNM rises microscopically; the degradation
sign is not uniform because the star resistors also load the forced-node
behavioral sources). The write bench resolves the margin only to its 25 mV
bit-line grid: both legs land in the same bin at all four corners, so any
write-margin shift smaller than ~12.5 mV is invisible to this data -- and
with RC time constants of ohms times sub-femtofarads (ps), none is expected
within the 1 ns pulse. What this evidence cannot distinguish: a sub-bin
write-margin shift from a genuine no-shift, the DC-resistance part of a
delta from device-geometry/representation differences (the extraction's
device cards carry the layout-derived AS/AD/PS/PD areas; a `--device-only-leg`
run would split those, and was not part of this increment), and any
wordline-interconnect R/C contribution at all -- the seventh net, WL, drew
no explicit R or C card in this record's `extract-parasitic-pdk.spice`, so
both legs drive the wordline as an ideal net and this comparison says
nothing about degradation from wordline interconnect parasitics (the
macro-level wordline wire-RC check stays a separate item).

The four operating points above establish the bitcell comparison. T1 item 7
requires paired measurements on the LVS-matched macro. Each of its nine
measurement rows has 0/45 paired corners, so item 7 remains `unmet`.
See the [macro campaign records](../macro/pex/README.md) for the submission
outcomes. Monte Carlo (#68) and the wordline/bit-line wire-RC check remain
separate items.
