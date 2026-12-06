# Decision record: what "write margin" means

**Status**: Proposed, 2026-10-29 (not self-ratified)
**Resolves**: #71, EE-key finding F4 on #37 (write margin under-determined in `spec/sram.md`)
**Origin**: `gf180-sram` at `d0bacc0` supplies the strictly positive margin
rule. The SG13G2 benches define the voltage measurement described here.

## Question

The inherited wording asks for the minimum drive that flips the cell in a
fixed 1 ns pulse. What quantity does the column report, and what makes a
write pass?

## Array write margin

At each deterministic corner the array reports the smaller of the write-0
and write-1 values of `L_trip − L_drv`, in volts. The two polarities share
the standalone trip level (`L_trip`). Each has its own measured bit-line low
level (`L_drv`).
The [array reducer](../sim/array/array_post.py) records the two differences
as `margin_v` and their minimum as `write_margin_v`.

In the [column bench](../sim/array/bench_write.cir), the driver pulls BL
low for write-0 and BLB low for write-1. The bench samples that line at
1.95 ns, while the wordline is high. Its 50% rising and falling edges are at
1.01 ns and 2.03 ns. A positive margin means the sampled line is below the
constant low level at which the reference cell wrote successfully. Equality
gives zero margin and fails. This comparison of a transient sample with a
fixed-level sweep is a figure of merit. The bench checks the actual write
separately.

The intended corner pass rule requires all four checks for both polarities.

- The case margin is strictly positive.
- The selected cell’s Q/QB crossing occurs at `1.01 ns ≤ t < 2.01 ns`.
  This window starts at the wordline’s 50% rising edge.
- At **both** 1.95 ns (during the pulse) and 3.4 ns (after it), the selected
  cell has `Q − QB < −0.5 V` for write-0 or `Q − QB > 0.5 V` for write-1.
- At 3.4 ns the half-selected cell retains its original polarity with more
  than 0.5 V differential.

The current bench searches for the first crossing starting at 0.90 ns.
The reducer subtracts 1.01 ns, rounds the delay to four decimal places in ns
and tests only whether it is below 1 ns. With the other checks satisfied,
a crossing at 0.95 ns therefore passes with a delay of −0.06 ns. A crossing
at 2.00996 ns falls inside the intended window, but its 0.99996 ns delay
rounds to 1.0000 ns and fails. Enforcing both bounds on the unrounded delay
is tracked in [issue #325](https://github.com/2AMLogic/sg13g2-sram/issues/325).

A failed driven write keeps its numeric margin when the measurements are
available. In the [archived weak-driver control](../sim/array/records/20261028T144609Z/negctl_write.json)
at TT, 1.20 V and 25 °C, the trip level is 0.400 V. The write-0 driver
delivers 0.464208 V and the write-1 driver 0.463697 V. Both writes fail,
and the corner reports the smaller margin, **−0.064208 V**. Missing required
data also fails the corner. An error entry can omit the margin field.

The voltage margin characterizes this representative column. A macro-level
comparison of write and retention behavior requires reading back the addressed
word and verifying that neighboring data survive the write.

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

The 33 BL levels run from 0 to 0.8 V inclusive in 25 mV steps, in absolute
volts at every supply corner. Both reducers select the **highest passing
level**, even if a lower level failed. The [bitcell reducer](../sim/bitcell/bitcell_post.py)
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

Use the array’s 33 separate reference cells for deterministic corners.
Under local mismatch each voltage tests a different cell draw, so even a
monotonic pass pattern cannot bracket an individual cell’s trip level.
For Monte Carlo, hold one cell draw fixed across all voltage levels. The
[bitcell Monte Carlo bench](../sim/bitcell/bench_write_mc.cir) resets the same
cell before each write-0 attempt.

At a deterministic corner or for one fixed mismatch draw, the highest pass
and the next failure bracket the transition within 25 mV if the sweep is
monotonic, unsaturated and has at least one pass. Reporting the passing
endpoint rounds `L_trip` down. Since `L_drv` is a sampled analog voltage,
the array difference can fall between grid points. Cpk, sigma-to-spec and
yield statements for #68 must state the trip search resolution and account
for it when claiming finer precision.

To report a measured worst-polarity margin for a draw, measure write-0
and write-1 on that same draw, using each polarity’s own trip and driven
low level, then take the smaller margin. Reusing a write-0 trip for write-1
assumes cell symmetry, which local mismatch can break. Label any result
derived this way as a symmetry-based estimate and identify the measured polarity.
The [bitcell search pilot](../sim/bitcell/README.md#write-margin-cost-pilot)
compares the grid with a 6.25 mV bracket tolerance for the cell-level
measurement.

## What this record changes

The proposed write-margin bullet in [the SRAM spec](sram.md) names the
driver-inclusive quantity measured by the existing column bench. The fixed
pulse, corner matrix and strictly positive pass threshold are inherited
from the existing SG13G2 specification.
