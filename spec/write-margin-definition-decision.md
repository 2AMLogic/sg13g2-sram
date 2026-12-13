# Decision record: what "write margin" means

**Status**: Proposed, 2026-10-29 (not self-ratified)
**Resolves**: #71, EE-key finding F4 on #37 (write margin under-determined in `spec/sram.md`)
**Origin**: `gf180-sram` at `d0bacc0` requires a successful write with
strictly positive margin. Its cell bench bisects the range from 0 V to VDD
and reports the trip voltage, assuming a driver low of 0 V. SG13G2 subtracts
the low voltage measured on its loaded column (device loading only, pre-layout,
no bit-line wire RC; see [pre-layout status](#pre-layout-status)) so that a weak driver reduces
the margin. Its fixed 25 mV grid tests all reference levels in one transient
and gives the bitcell and column benches a common voltage scale.
[GF180 write bench](https://github.com/2AMLogic/gf180-sram/blob/d0bacc0fceb6e9400e54e3efe15ec1630711faa9/sim/write-margin/testbench/tb_write_margin.spice)

The SKY130 compiler also measures the cell trip directly. Its write bench
uses 33 supply-scaled levels (`VDD × k/32`), so its voltage resolution
varies with supply. [SKY130 write bench](https://github.com/2AMLogic/sky130-sram-compiler/blob/a5687737931b992be79cc433322d6c3f3810e130/sim/bitcell/tb/write_trip.sp)

## Question

The inherited wording asks for the minimum drive that flips the cell in a
fixed 1 ns pulse. What quantity does the column report, and what makes a
write pass?

## Array write margin

At each deterministic corner the array reports the smaller of the write-0
and write-1 values of `L_trip − L_drv`, in volts. The two halves of the
schematic 6T cell have identical pull-up, pull-down and access device sizes.
Exchanging Q with QB and BL with BLB therefore gives the same standalone
trip in the deterministic model. The bench uses one write-0 measurement for
`L_trip` and measures the driven low level (`L_drv`) separately on each line.
The [array reducer](../sim/array/array_post.py) records the two differences
as `margin_v` and their minimum as `write_margin_v`.

In the [column bench](../sim/array/bench_write.cir), the driver pulls BL
low for write-0 and BLB low for write-1. The bench samples that line at
1.95 ns, while the wordline is high. `L_drv` is defined by that fixed sample
time, not by the cell crossing: if a driven write fails and never crosses, the
sample is still taken at 1.95 ns. Its 50% rising and falling edges are at
1.01 ns and 2.03 ns. A positive margin means the sampled line is below the
constant low level at which the reference cell wrote successfully. Equality
gives zero margin and fails. This comparison of a transient sample with a
fixed-level sweep is a figure of merit. The bench checks the actual write
separately.

**Sampling limitation.** `L_drv` is one voltage, sampled at 1.95 ns. The
statement below about the crossing is an observation from the archived
45-corner run, not part of the definition. In that run the selected cell's Q/QB crossing happens 0.0275 to
0.1900 ns after the 1.01 ns wordline edge, so the sample is taken 0.7500 to
0.9125 ns after every crossing. If the line is still discharging, the sampled
value is lower than the line voltage at the crossing, and the margin
overstates the headroom available at that moment. The archive holds one driven
low voltage per polarity, so it cannot bound that bias. The margin is therefore
a figure of merit for the pre-layout loaded driver (no bit-line wire RC) at the sample time. It is not a
measured headroom at the crossing. A sample at the crossing measures the
driven low at that instant. The reference cell sees a constant level throughout
the pulse, so the preceding discharge also matters to the comparison.

**Reference-cell bias.** The 33 reference cells hold BLB hard at VDD
(`Xt<k> bl<k> vdd wl vdd 0 …` in the bench). The driven column's BLB is
not held: `.ic v(xc.blb0)=0.3` is only the initial condition. Before the
write, the active-low `PRE0_B` pulse (0.1 to 0.72 ns, the bench's `Bpre0`)
turns on `XMP1` from VDD to BLB and `XMP2` equalizes the pair (`precharge`
subcircuit in `design/column/column.spice`), so BLB is near VDD when the
wordline rises at 1.0 ns. After precharge it is not driven by a write
driver, but it is not floating either: the bench ties `SAE` low and selects
column 0, so the sense amp's isolation PMOS (`XMPI0`/`XMPI1`, gate `SAE`) are
on and the column mux connects `BL0`/`BLB0` to `BLM`/`BLBM`
(`design/column/column.spice`). As the driven line and `OUT` fall,
`XMPL1` (gate `OUT`) turns on and sources current from VDD into
`OUTB`, `BLBM` and `BLB0`. So BLB0 is a loaded line weakly held up by the sense
amp's latch, which can still droop once the access device conducts, whereas the
reference cell's BLB is a stiff VDD source. For a write-0, a BLB at VDD helps
pull QB high through its access device. The stiff reference is therefore
expected to give an optimistic `L_trip` and margin. The 25 mV grid can hide
a small shift.
For example, continuous trip levels of 0.411 V (stiff reference) and 0.406 V
(drooping BLB) both report a highest passing grid point of 0.400 V, so with the
same 0.050 V driven low both reported margins are 0.350 V. The grid bounds
the quantisation of a bracketed trip under one condition. The October archive
samples only the driven low for each polarity, `v(xc.bl0)` for write-0 and
`v(xd.blb0)` for write-1. The
[extracted-cell comparison](#extracted-cell-comparison) compares a stiff-VDD
sweep with a saved high-side waveform at TT and FS (`v(xc.blb0)` for write-0
and `v(xd.bl0)` for write-1). Its trip-shift result applies to the waveform replay.
The origin's bench carries the same stiff-complement construct; that finding
is filed as [gf180-sram#588](https://github.com/2AMLogic/gf180-sram/issues/588).

### Column write checks

Both polarities must pass all four checks.

- The case margin is at least one 25 mV grid step after rounding half-up to
  integer microvolts.
- The selected cell’s Q/QB crossing occurs at `1.01 ns ≤ t < 2.01 ns`.
  This window starts at the wordline’s 50% rising edge.
- At **both** 1.95 ns (during the pulse) and 3.4 ns (after it), the selected
  cell has `Q − QB < −0.5 V` for write-0 or `Q − QB > 0.5 V` for write-1.
- At 3.4 ns the half-selected cell retains its original polarity with more
  than 0.5 V differential.

GF180 treats a half-selected cell on an asserted row with precharged lines
as a read disturb covered by read SNM. SG13G2 also checks the unselected
mux column during each driven write. Its wordline is asserted while the
other column is written, so a half-selected flip fails the write even when
the selected cell flips with positive margin. [GF180 periphery architecture, rows 8–9](https://github.com/2AMLogic/gf180-sram/blob/19ba6c5f44795c245ccdb4d2644d21d03c2115d3/spec/periphery-architecture.md#L77-L78)

**Half-select bench condition.** The bench holds the half-selected
column's precharge input at `Vpre1 pre1b 0 DC 0`, keeping its precharge
devices on throughout the run. This checks clamped read disturb: with both
lines held near VDD, the access transistor pulls up on the cell's stored-low
node while the wordline is high. A worst-case bound for a released pair
would also need to cover discharge of the stored-high node for both stored
values under matched wordline pulses. The macro drives both columns'
precharges from one `PRE_B` (`design/macro/bit_slice.spice`, `XPC0`/`XPC1`).
That shared condition is exercised by
`sim/array/bench_access.cir`. It instantiates the real control block driving
`bit_slice` (both precharges on one `PRE_B`), selects column 0 on address
0x5A and leaves column 1 half-selected on the asserted `WL[45]`.
The [45-corner shared-precharge run](../sim/array/records/20261213T023102Z/access_shared_preb.json)
records the half-selected cell's Q − QB during and after each write and the
separate BL and BLB minima while WL is high. The preloaded bit 0 was retained
for both writes at all 45 corners. At every corner the lower of the two
unselected lines fell below the 0.6 V line-hold check for both writes.
The bench exercises one data slice and loads the others with dummy slices.

The EE's nominal point (TT, 1.20 V, 27 °C) is the first column record,
`sim/column/records/20261027T211740Z/write.json`: in both write cases
`half_selected_cell_retained` is true, `half_selected_bl_min_v` is 0.0711553 V
and `unselected_column_bit_lines_hold` is false (71.2 mV; filed as #43). That
record is superseded. The later column records (`20261027T220739Z`,
`20261027T234939Z`, `20261028T144040Z`) read 1.11843 V with the line hold true,
because #43's fix clamps the unselected pair using the per-pair enable.
At the December nominal point (TT, 1.20 V, 25 °C), the shared-`PRE_B` run
also retained the preloaded bit. Its write-1 pulse lasted 3.0772 ns and the
unselected line reached −2.47 mV. The #43 column bench used a 1 ns pulse. Full-word
retention still requires the [macro-port comparison](#macro-port-comparison).

The bench searches for the first crossing starting at 0.90 ns. The reducer
now checks the unrounded crossing against both time bounds. It rejects a
crossing at 0.95 ns. For the timing check alone, 2.00996 ns is inside the
window even though the reported delay rounds to 1.0000 ns.
[Timing fix for #325](https://github.com/2AMLogic/sg13g2-sram/issues/325)

The reducer applies one rounding rule: the trip is an exact integer of
microvolts, the driven low is taken as its decimal value, and the difference is
rounded half-up to integer microvolts. The recorded `margin_v` and the
guard-band decision both come from that integer, so equal margins at different
grid levels get the same verdict (a 24.9995 mV margin records 0.025 V and
passes at every level) and binary float cannot reject an exact one-step margin. A passing corner records at least 0.025 V and never a displayed 0 V.

#### Trip sweep resolution

A trip is *resolved* only when the sweep is monotonic (passing levels form one
block from the 0 V level up), at least one level passes, and a failing level
sits above the highest pass. The reducer records `trip_monotonic` and
`trip_resolved` per corner. A gapped sweep or a saturated one (all 33 levels
pass, so the trip is only a lower bound) is unresolved: no margin is recorded
and the corner fails.

At a deterministic corner or for one fixed mismatch draw, the highest pass
and the next failure bracket the transition within the reported 25 mV grid
spacing if the sweep is monotonic, unsaturated and has at least one pass.
Reporting the passing endpoint rounds `L_trip` down. The sampled analog
voltage `L_drv` can put the difference between grid points.

#### Guard band and net bias

Six effects bias `L_trip − L_drv` in the pre-layout bench.

| Bias | Effect on the margin |
|---|---|
| `L_drv` sampled 0.750-0.9125 ns after the Q/QB crossing, line still discharging | overstates |
| `L_trip` floored to the 25 mV grid | understates |
| Stiff-VDD reference complement vs the latch-held `BLB0` | overstates |
| No bit-line wire RC (pre-layout) | overstates |
| Ideal ground (column VSS tied to node 0) | overstates: a resistive VSS return raises the cell-end `L_drv` during discharge, reducing the margin |
| Reference-cell pass bar (`Q < QB`) looser than the driven cell's (±0.5 V) | overstates: measured at 1 of 45 archived corners (`mos_fs/1.080V/-40C`), where the trip falls 0.375 V → 0.350 V, 0.025 V (one grid step), and the other 44 corners are unchanged; see Standalone trip sweep |

Five effects can overstate the margin. The archive measures only the
reference-cell pass-bar shift and leaves the other four unbounded. Grid
flooring understates a resolved trip by less than one step (0.025 V).
The net sign near zero is therefore not known to be
conservative, and a strict sign test cannot discriminate pass from fail
there. The pass rule is a **chosen guard band** of one grid step (0.025 V) on
the margin. It is not a bound on any bias and does not claim that one step
covers them. This departs from the origin's strictly positive rule (tightening
only). The guard band is SG13G2-specific: it exists because this bench infers the
trip from a reference sweep and samples the driven low once, whereas GF180
measures the cell trip directly and closed gf180-sram#600 as not planned. It is
**provisional**. The [extracted-cell comparison](#extracted-cell-comparison)
reports the trip shift for the saved high-side waveform replay and separately
checks the schematic reference grading criterion at FS.
The schematic archive minimum of 0.249796 V at a 0.250 V trip uses the
1.95 ns driven-low sample from a column without bit-line wire RC. Across the
45 corners, the samples follow the crossings by 0.750–0.9125 ns. Sampling
`L_drv` at the Q/QB crossing would reduce the late-sample bias. The reference cell sees its DC low
throughout the pulse. For a conservative comparison, bound `L_drv` from
above at the cell end over the interval from wordline rise to crossing for
each polarity. Subtracting that upper bound from `L_trip` gives a lower
bound on the margin with respect to this sampling effect.

#### Extracted-cell comparison

The [deterministic campaign](../sim/array/records/20261213T023102Z/SUMMARY.md)
captured both polarities at TT (1.20 V, 27 °C) and FS (1.08 V, −40 °C)
with the selected `XC0` cell extracted inside a schematic column. At the
access-device terminal, the driven low was 132–163 mV at crossing and
0.107–0.192 mV at the 1.95 ns sample, 0.819–0.873 ns later. Across the four
traces, the highest saved low-side sample between the 1.01 ns wordline
edge and crossing ranged from 482 to 720 mV. These waveform measurements
describe the switching interval. The 1.95 ns sample defines the reported
grid margin.

The two sweeps use the same extracted cell and 0.5 V differential criterion.
One holds the high side at stiff VDD. The other uses an ideal piecewise-linear
voltage source to replay the same saved high-side waveform at every trial
level for each polarity. The source voltage stays fixed to that trace as
trial-cell current changes. Both sweeps gave the same highest passing 25 mV
grid point at TT and FS. On the 2 mV diagnostic grid at FS, replay lowered
the highest passing point from 372 mV to 370 mV in each polarity. The
continuous trip brackets, [372, 374) mV for stiff VDD and [370, 372) mV for
replay, put the replay-minus-stiff shift between −4 mV and 0 mV, exclusive.
Bounding the shift with a live high-side network requires connecting that
network at each trial level.

The schematic FS grid separately reproduced the 375 mV to 350 mV shift
from changing the grading criterion. The cell-local extraction covers two
corners. The switching-interval comparison with column wire resistance,
capacitance and the VSS return remains open, as does full macro extraction.

#### Pre-layout status

`design/column/column.spice` has no resistor or capacitor elements, so the
loaded column carries device loading only and no bit-line wire RC. The
wire-RC row in [the SRAM spec](sram.md) is open. Series resistance between
the driver and cell is expected to slow discharge at the cell end, which
could raise the 1.95 ns low level there and reduce the margin. Measuring
the change requires an extracted cell-end sample at the same time and
corner. The deterministic grid and its reported margins use the schematic
column. The extracted-cell comparison substitutes only `XC0` and leaves
column routing and the VSS return ideal.

#### Superseded archive wording

The archived [write.json](../sim/array/records/20261028T144609Z/write.json) and
[negctl_write.json](../sim/array/records/20261028T144609Z/negctl_write.json)
embed an older `margin_definition` string saying `L_drv` is the level the
driver holds "in situ at the end of the pulse". That wording is superseded:
the sample is at 1.95 ns, inside the pulse and 80 ps before the wordline's
falling 50% point at 2.03 ns. The archives are append-only and are not edited;
the numbers they hold are unchanged, and this record's definition governs.

A failed driven write keeps its numeric margin when the measurements are
available. In the [archived weak-driver control](../sim/array/records/20261028T144609Z/negctl_write.json)
at TT, 1.20 V and 25 °C, the trip level is 0.400 V. The write-0 driver
delivers 0.464208 V and the write-1 driver 0.463697 V. Both writes fail,
and the corner reports the smaller margin, **−0.064208 V**. Missing required
data also fails the corner: the reducer reads both the 1.95 ns and the 3.4 ns
trip-cell samples of every level before grading, so a missing hold sample is
never immaterial, even at a level whose pulse-end sample shows no flip
(`test_write_missing_measurement_fails`). An error entry can omit the margin
field.

#### Macro-port comparison

The voltage margin characterizes this representative column. A macro-port
comparison against the IHP reference needs both complementary 32-bit writes
through the port with shared `PRE_B`. After each write, read back the
addressed word and preloaded neighboring words at all 45 corners.
The shared-precharge single-slice run leaves that coverage open.

#### Deterministic grid provenance

The [archived grid report](../sim/array/records/20261028T144609Z/reports/write.json.gz)
records SHA-256 digests for the simulated inputs under
`environment.netlist_closure`. Both match the files in commit
`7437aed057fcc851b5c773d8f53b50d995b4e66e`, which added the archive.

| Write simulation input | SHA-256 |
|---|---|
| `sim/array/bench_write.cir`, as simulated (`7437aed`) | `e9279682e6173f5dea1b90e7c7b8002d34e45ea2bf3047c46bd99e29b3370c66` |
| `sim/array/bench_write.cir`, as edited by this PR | `35e70e21efcb6f65013570f3c179e684fc11fbfca9031089d15f8a7cd27ffb4c` |
| `design/column/column.spice`, including the bitcell and driver | `9c791168bc1bfdd6d660d8a9ed02e048e4c91ad718aa8c31a14e1e07674d3f25` |

The two `bench_write.cir` digests differ only in header comments: the edits
in `1018cc9` and `a856732` change no non-comment line, so the simulated netlist is the
same. The tree digest is the one `sha256sum` reports now; the archive's is
the one the grid ran. Compare the tree with `sha256sum sim/array/bench_write.cir design/column/column.spice`
before citing the grid for a changed design. The
[weak-driver report](../sim/array/records/20261028T144609Z/reports/negctl_write.json.gz)
records the corresponding hashes for its modified inputs.

**Provenance caveat.** The same report records, under
`environment.remote.worker_environment`, that the PDK stamp comparison was
`not_comparable` (`worker_stamp_unavailable`; diagnostic `pdk stamp unreadable:
FileNotFoundError`) and that the engine build comparison was `mismatch` (the
local binary reports `ngspice-42` and the worker `ngspice-46`, a difference of
four major versions, and the worker's models are unidentified, its PDK stamp
being `null`). The `sim/pdk.json` pin (v0.3.0) was therefore not gated
against what ran, and the netlist digests above do not cover the engine build.
Every number this record quotes from that run, including the margins, the
0.2% comparison and the 45/45 trip match, carries both caveats.

The [December fleet summary](../sim/array/records/20261213T023102Z/SUMMARY.md)
links to the archived campaign. Its original
[grid](../sim/array/records/20261213T023102Z/write_grid.json) and
[weak-driver control](../sim/array/records/20261213T023102Z/negctl_write.json)
reductions predate the resolved-trip check and 25 mV grading rule. The
[replay with the decision's reducer](../sim/array/records/20261213T040704Z/SUMMARY.md)
grades the archived raw measurements against both. All 45 schematic
corners pass with resolved trips. The minimum is 0.249796 V at a 0.250 V
trip at `mos_sf/1.080V/-40C`. The weak-driver control has a resolved trip
and fails at −0.064208 V. The driven lows were sampled at 1.95 ns in the
column without bit-line wire RC.
The six source model hashes match the IHP v0.3.0 release pin in
`sim/pdk.json`. The grid and control record the loaded sections and matching staged
model and OSDI hashes across their worker shards. The recorded client and
worker binaries have the same ngspice-47 banner and different SHA-256
digests. The worker image PDK stamp remained unavailable, so image-level
revision verification is still open.

## Standalone trip sweep and bitcell companion

The array obtains `L_trip` from 33 standalone cells at the same corner.
The [bitcell bench](../sim/bitcell/bench_write.cir) reports this trip level
itself as its cell-level companion measurement. Both sweeps start each cell
at Q=1 and attempt to write 0, with BL held at a constant low level and BLB
at VDD. A higher successful BL level means that a weaker drive can write the
cell within the [fixed 1 ns pulse](write-pulse-width-decision.md).

A reference cell flips and holds if **Q < QB at both samples**. The bitcell
bench samples at 1.3 ns and 2.5 ns, the array reference cells at 1.95 ns and
3.4 ns. The first sample is during the pulse and the second is after release.

This is a looser bar than the driven cell's, which must clear ±0.5 V at the
same two sample times (see Column write checks). The two bars are kept
different on purpose: the sweep locates the level at which the cell regenerates
in the right direction, and the driven-cell check separately requires that the
write has completed. The bars differ in the archive at one corner. At
`mos_fs/1.080V/-40C` level k=15 (0.375 V) passes the reference bar (`Q − QB`
is −0.261649 V at 1.95 ns and −1.08 V at 3.4 ns) but would fail a −0.5 V bar at
1.95 ns. The recorded trip there is 0.375 V and the margin 0.374885 V. Under
the −0.5 V bar they would be 0.350 V and 0.349885 V, one grid step lower. The
other 44 corners give the same trip under either bar, and no corner's
pass/fail changes. A claim that needs the trip under the driven cell's bar
must re-reduce the archived differentials with it.

The 33 BL levels run from 0 to 0.8 V inclusive in 25 mV steps, in absolute
volts at every supply corner. The 0.8 V ceiling covers the archived grid’s
highest trip of 0.575 V (`mos_fs`, 1.32 V, 125 °C) with nine further steps.
Both reducers select the **highest passing level**, even if a lower level
failed. The [bitcell reducer](../sim/bitcell/bitcell_post.py)
flags a gap below that level with `monotonic: false`. The array records the
full pattern in `trip_flips`. Three boundary cases matter.

- If only the 0 V level flips, `L_trip` is 0 V. The cell-level margin fails
  strict positivity.
- If none of the reference cells flips, `L_trip` is `null`. The array
  margin is also `null` and the corner fails.
- If the 0.8 V level flips, the reducer flags saturation. The reported
  0.8 V is a lower bound on the highest successful level.

The bitcell reducer records a value, a null, or a measurement error.
The [bitcell run summary](../sim/bitcell/run_bitcell.sh) checks for strict
positivity.

## Monte Carlo

The statistical write-margin row (T1 item 6) remains unratified pending the
[paired PVT mismatch campaign](https://github.com/2AMLogic/sg13g2-sram/issues/359).
The deterministic grid supports only the provisional schematic-column
criterion. The existing pilot exercises the measurement and reporting flow
at one typical point.

Use the array’s 33 separate reference cells for deterministic corners.
Under local mismatch each voltage tests a different cell draw, so even a
monotonic pass pattern cannot bracket an individual cell’s trip level.
For Monte Carlo, hold one cell draw fixed across all voltage levels. The
[bitcell Monte Carlo bench](../sim/bitcell/bench_write_mc.cir) resets the same
cell before each write-0 attempt.

Across the [45 deterministic corners](../sim/array/records/20261028T144609Z/write.json),
the largest driven low on either line is 0.559375 mV. The difference between
the trip and the reported array margin is less than 0.2% of that margin at
every corner.
All 45 standalone trips match the [bitcell grid](../sim/bitcell/records/20261029T225412Z/grid_write.json)
corner for corner. The cell trip thus dominates the nominal array result. This is a statement
about the single-column bench with an ideal ground, and it inherits the
sampling limitation above: the 0.2% figure is measured against a late sample
and is not a bound on the driven low at the crossing.
The cell-only Monte Carlo bench for #68 measures write-0 trip variation.
Its Cpk, sigma-to-spec and yield describe that cell quantity. Measuring
driver variation and its correlation with the cell requires a driven-column
Monte Carlo bench.

The [driven-column pilot for #349](../sim/array/records/20261208T102955Z/record.json)
ran ten samples at `mos_tt_mismatch`, 1.20 V and 27 °C. Each sample measured
both trips on the standalone cell `Xw`. It measured the write-0 driven low
on `Xc` and the write-1 driven low on `Xd`. The trip cell and both columns
have independent local mismatch. The smaller difference is therefore a
pilot statistic assembled from three instances and lacks the correlation
between the selected cell's trip and its loaded-column drive. The pilot's
[`klt yield` input](../sim/array/records/20261208T102955Z/yield/main_samples.json)
sets an exclusive lower limit of 0 V for sigma-to-spec and empirical yield
on the lower endpoints of the margin brackets. The proposed 25 mV guard
band applies to the deterministic corner check.

For statistical signoff, run both polarities on one loaded column and
driver realization per sample. Preserve the selected cell's mismatch
parameters in the trip sweeps for both polarities, then take the smaller
of the two `L_trip − L_drv` margins. The deterministic column ties the
127 unselected cells on each bit-line pair to common `UQ`/`UQB` storage
nodes. Local mismatch breaks the identical-cell symmetry behind that
reduction. For the statistical bench, use independent storage nodes for
each unselected cell or bound the effect of the shared nodes on the
driven-low distribution against the independent-node bench. Extend mismatch
measurements across PVT and size the sample count for the desired confidence
interval. Record the adopted lower specification limit and its inclusivity
for sigma-to-spec and yield. Use the lower endpoints of the trip brackets to
count certain passes and the upper endpoints to bound possible passes,
and report the corresponding exact empirical-yield confidence bounds at
each evaluated corner. A sample that fails the functional write checks is
a failure in both counts. Account for the bracket widths in the Cpk and
sigma-to-spec intervals. [Paired write-margin measurements](https://github.com/2AMLogic/sg13g2-sram/issues/359)
tracks this campaign.

Cpk, sigma-to-spec and yield statements for #68 must state the
[trip search resolution](#trip-sweep-resolution) and account for it
when claiming finer precision.

Reusing a write-0 trip for write-1 assumes cell symmetry, which local
mismatch can break. Label any result derived this way as a symmetry-based
estimate and identify the measured polarity.
**Resolution against the origin.** `gf180-sram` replaced a linear scan with
bisection because a scan resolves the trip point only to VDD/40 and weakens
the claim. The 25 mV grid here is 4–10% of the measured trips (0.25–0.575 V),
so the same concern applies to any Cpk or sigma claim built on `L_trip`.
This record keeps the grid for the deterministic corners, where the bracket
is stated above. For #68, a sigma or yield claim must either use a finer search
or treat the 25 mV result as interval-censored, as already required above. This is not filed on `gf180-sram`,
because the origin already made that change.

The [bitcell search pilot](../sim/bitcell/README.md#write-margin-cost-pilot)
compares the grid with a 6.25 mV bracket tolerance for the cell-level
measurement.

## What this record changes

The proposed write-margin bullet in [the SRAM spec](sram.md) names the
driver-inclusive quantity measured by the existing column bench. The fixed
pulse and corner matrix are inherited from the existing SG13G2
specification. The array pass threshold is no longer the inherited strict
sign test: it is the one-step guard band in
[Guard band and net bias](#guard-band-and-net-bias). The companion bitcell
run summary keeps its strict-positivity check, which is not a signoff gate.
The spec also folds the three non-margin column write checks into the stated
corner pass rule, as the reducer already did.
