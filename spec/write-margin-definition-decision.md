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

At each corner the array reports the smaller of the write-0 and write-1
values of `L_trip − L_drv`, in volts. Each polarity uses the same standalone
trip level (`L_trip`) and its own measured bit-line low level (`L_drv`).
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

Both polarities must pass all of the following checks for the corner to pass.

- The case margin is strictly positive.
- The selected cell has a measured Q/QB crossing with a delay of less than
  1 ns from the wordline’s 50% rising edge.
- At **both** 1.95 ns (during the pulse) and 3.4 ns (after it), the selected
  cell has `Q − QB < −0.5 V` for write-0 or `Q − QB > 0.5 V` for write-1.
- At 3.4 ns the half-selected cell retains its original polarity with more
  than 0.5 V differential.

A failed driven write keeps its numeric margin when the measurements are
available. In the [archived weak-driver control](../sim/array/records/20261028T144609Z/negctl_write.json)
at TT, 1.20 V and 25 °C, the trip level is 0.400 V. The write-0 driver
delivers 0.464208 V and the write-1 driver 0.463697 V. Both writes fail,
and the corner reports the smaller margin, **−0.064208 V**. Missing required
data also fails the corner. An error entry can omit the margin field.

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

For a monotonic, unsaturated sweep with a passing level, the last pass and
next failure bracket the transition within 25 mV. Reporting the last pass
rounds the trip level down. Only `L_trip` is quantised by this grid.
`L_drv` is a sampled analog voltage, so the array difference can fall
between grid points. Cpk, sigma-to-spec and yield statements for #68 must
identify the search resolution and account for it when claiming finer
precision.

The shared write-0 trip level assumes cell symmetry when applied to
write-1. Device mismatch can break that symmetry. A mismatch study using
this definition must identify the measured polarity and either measure the
opposite trip level or state the symmetry assumption when reporting both.
The [bitcell search pilot](../sim/bitcell/README.md#write-margin-cost-pilot)
compares the grid with a 6.25 mV bracket tolerance for the cell-level
measurement.

## What this record changes

The proposed write-margin bullet in [the SRAM spec](sram.md) names the
driver-inclusive quantity measured by the existing column bench. The fixed
pulse, corner matrix and strictly positive pass threshold are inherited
from the existing SG13G2 specification.
