# Decision record: area, minimum clock pulse, power and retention rows

**Status**: Proposed, 2026-10-29; rationale revised 2026-12-06 against `main` (not self-ratified)
**Resolves**: #74, "spec: no area target, min-clock-pulse, power or retention rows"
(market-key findings F2, F3 from the #37 ratification review)
**Origin**: `gf180-sram` `spec/sram.md` @ `d0bacc0` has no area, minimum
clock pulse or power row either (checked 2026-10-29); its hold SNM bullet is
the only retention statement. Finding filed on the origin: 2AMLogic/gf180-sram#293. The origin has
since added `spec/clock-pulse-bound-decision.md` (read at `9b6b11a4`), which
states that its widths are not a bound an integrator may design the macro's
clock against; the same limit is stated here (item 4).
The origin also resolved 2AMLogic/gf180-sram#293 with
`spec/area-clock-pulse-power-decision.md` (read at `8a538d27`), the direct
precedent for these three "recorded, no pass threshold" rows. Its Power row
there is "not yet measured", so the energy and standby figures here have no
origin figure to inherit or be compared with: they are first of their class.
**Figures measured**: 2026-12-08 (leakage re-run 2026-12-28) at the 45 corners of `spec/sram.md`, schematic level, on the
representative-macro DUT of `sim/array/bench_access.cir` (#345): record
`sim/macro/records/20261228T162755Z/` (`record.json`, `pulse_high.json`, `pulse_low.json`, `energy.json`,
`leak_*.json`), benches and method in `sim/macro/README.md`. Recorded, no pass threshold.

## Question

`spec/sram.md` records the comparison macro's area and minimum clock pulse in
its Reference table but sets no row for either, and has no power or retention
row. For each of area, minimum clock pulse, power and retention: is there a
target / stretch, or is the quantity recorded with no pass threshold?

## Answer

Same form as access time ("Recorded, no pass threshold"): **area, external
clock pulse and power** are **recorded, no pass threshold** at the canary
tier. No numeric target is set for any of them. The comp figures are the
reference scale, not a target.

**Retention is not in that group.** It keeps its existing criterion: hold SNM
strictly positive at every operating corner, with Monte Carlo evidence
(`spec/sram.md`). A corner with zero hold SNM fails the spec. Data-retention
voltage is a separate quantity, outside canary scope (see "Retention").

| Quantity | Form | Measured where | Pass threshold |
|---|---|---|---|
| Area | recorded | drawn macro layout (GDS/LEF) | none; reference scale only |
| Minimum clock pulse | recorded, no pass threshold: measured at the 45 corners (upper bounds on the grid, not an integrator clock bound), CLK high 1.075-3.210 ns, CLK low 2.229-2.675 ns at the 10 corners where each write polarity has a wordline pulse measured inside its write cycle (32 corners not established as pulse widths, 3 open; see item 4) | per-corner macro clock-width sweep, `sim/macro/bench_pulse_high.cir`, `bench_pulse_low.cir` | none |
| Power | recorded, no pass threshold: measured at the 45 corners for the representative-macro DUT, read 9454.5-29642.7 fJ and write 9426.7-31881.3 fJ per access, standby 12.63-17538.2 nW at the 37 corners whose supply power settled (8 corners have no standby or energy figure); comp figures quoted below as the scale | `sim/macro/bench_energy.cir`, `bench_leak_*.cir` | none |
| Retention | covered by hold SNM; data-retention voltage is an open item | hold SNM bench | hold SNM > 0 (existing row) |

## Rationale

### Area

1. The unit is stated first: **macro area (µm²) is the recorded figure**, with
   **area per bit** (macro area / 8,192) and **bitcell area** recorded
   alongside, so a buyer can compare at any of the three levels.
2. Comp figures, re-derived from the primary files in the PDK
   (`RM_IHPSG13_1P_256x32_c2_bm_bist`): LEF `SIZE 416.64 BY 118.78` and
   Liberty `area : 49488.4992` (all three corner files) give 49,488.5 µm²,
   49,488.5 / 8,192 = 6.04 µm²/bit; `BITKIT_CELL_SUB` 1.76 × 1.99 = 3.50 µm²;
   array efficiency 3.50 / 6.04 = about 58%. The macro figure includes
   periphery, bit mask and BIST, so the macro and per-bit figures are an
   equal-capacity comparison (256 × 32), not a feature-matched one, and the
   bitcell figure is a different denominator. (#76 closed;
   the earlier "unverified" caveat no longer applies.)
3. This repo's drawn figures, measured on `main` at 2026-12-06:
   `layout/bitcell/sg13g2_sram_bitcell_6t.gds` pitch box 2.870 × 3.605 µm =
   10.346 µm² (2.96× the 3.50 µm² reference,
   `layout/reports/bitcell-record.json`); `layout/sram_256x32/macro.lef`
   `SIZE 417.8800 BY 616.3950` = 257,579 µm² (5.20× the comp macro) =
   31.44 µm²/bit (an equal-capacity comparison: the LEFs give a footprint
   ratio for the delivered macros and cannot quantify a feature-matched
   ratio); array efficiency 8,192 × 10.346 / 257,579 = 0.329. These are
   recorded, not required. **Canonical area record**: the delivered
   `layout/sram_256x32/macro.lef` `SIZE`, cross-checked by
   `macro_area_um2` in [the supply-terminals report](../layout/reports/macro-record-supply-terminals.json)
   (257,579.1 µm²), which records the hashes of the delivered GDS and LEF.
   `layout/README.md` records earlier stage figures (3.57×,
   4.17×) that this one supersedes; it holds no per-bit figure.
4. A numeric target is still not set. The drawn geometry now exists, but the
   spec has no basis for a bound: the cell is a custom 6T on `sg13_lv_*`
   devices and `spec/bitcell-decision.md` expects it larger than the foundry
   cell and says the ratio is "recorded, not required". A threshold such as
   "at most comp 6.04 µm²/bit" would fail the current layout by 5×, so it is a
   product decision, not a fix. Rejected here; a numeric target may be
   proposed by a new decision record.
   This macro is a verification vehicle with 5.20× the comp's area per bit
   at equal capacity. The LEFs do not isolate the area cost of BIST or bit
   masking. The shipped `RM_IHPSG13_1P_8192x32_c4` measures 3.59 µm²/bit
   (LEF `SIZE 1520.16 BY 618.3` at 8192 × 32 bits). It uses a 4:1 column
   mux (the 256 × 32 reference uses 2:1) and omits BIST and per-bit write
   masking.
   [IHP 8192 × 32 datasheet](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/5cccb161/ihp-sg13g2/libs.ref/sg13g2_sram/doc/RM_IHPSG13_1P_8192x32_c4.txt)
5. Form follows the origin: `gf180-sram`
   `spec/area-clock-pulse-power-decision.md` also records and sets no
   threshold, and splits macro, per-bit and bitcell figures with distinct
   statuses. Sources are cited per figure above.

### Minimum clock pulse

1. Comp Liberty `A_CLK` minimum pulse width (`timing_type : "min_pulse_width"`,
   `rise_constraint`, re-derived from the three shipped `.lib` files):
   0.12 / 0.21 / 0.40 ns (fast / typ / slow).
2. The minimum is **recorded, with no pass threshold**. It was
   **uncharacterized** until the macro width-sweep bench existed; measured
   2026-12-08 (item 4). Following 2AMLogic/gf180-sram#328, sweep one `CLK` phase at a time at each PVT corner,
   holding the other phase at a stated width. Record the shortest phase
   that gives correct read data and successful writes verified by readback.
   If only the high phase is swept, leave the low phase uncharacterized.
   The measured widths feed the Liberty `min_pulse_width` constraints.
   The sweep of item 4 is a first measurement on a ratio-1.2 grid for a
   representative-macro DUT; a validated constraint for signoff STA still
   needs the whole-macro DUT and a finer grid.
3. The write-margin bench drives a **1 ns wordline plateau** directly
   ([`sim/array/bench_write.cir`](../sim/array/bench_write.cir)). In the
   enabled macro, [the control netlist](../design/control/control.spice)
   implements `ACT = CLK & !CENL` and `WLEN = ACT & delay4(ACT)`, where
   `delay4` is a four-inverter chain. The high phase bounds the available
   overlap in this logic model, and the chain delays the start of that
   overlap. Ignoring rise/fall skew in the other gates, reproducing a 1 ns
   window therefore requires `CLK` high for at least 1 ns plus the chain's
   rising-edge propagation delay. This is a one-way bound in the model.
   The sweep must observe the actual wordline, whose width also depends on
   the gates, the wordline driver, PVT and load, and verify read and write
   operation. A period alone leaves the high phase unspecified, and the
   comp's 0.40 ns limit applies to its own clock pin. Record this macro's
   measured clock and wordline widths alongside the fixed margin-bench
   pulse so any shortfall is visible.
4. **Measured** (`sim/macro/records/20261228T162755Z/`, `pulse_high.json` and
   `pulse_low.json`; every corner in the table under "Measured figures per
   corner"). Method (`sim/macro/README.md`): one `CLK` phase is swept over the
   fixed grid 0.300-3.210 ns in ratio-1.2 steps while the other is held (CLK low
   2.5 ns for the high sweep, CLK high 3 ns for the low sweep, the access
   bench's width); each grid width runs a write at word 0x5A, bit 0 and its
   readback in the next cycle at the same width; the written value alternates
   along the grid, so each width tests one polarity, and both the cell and
   `Q[0]` must change for a pass. DUT scope as in the header: the
   representative macro, not the whole array.
   - CLK high minimum (CLK low held at 2.5 ns): 1.075 ns (6 corners) to 3.210 ns (3 corners). At `mos_ss/1.080V/-40C`, `mos_ss/1.080V/25C`, `mos_ss/1.080V/125C` the minimum is the grid's top point, 3.210 ns: write-1 with its readback fails at 1.858 ns and passes from 2.675 ns; at 2.229 ns write-0 succeeded and its read is unverified, so the minimum for both polarities lies in (1.858, 3.210] ns.
   - With CLK high held at 3 ns, the CLK-low sweep returns a figure at 42 corners.
     At the three `mos_ss/1.080V` corners (−40, 25 and 125 °C), write-0 with
     readback fails through 2.229 ns and passes at 3.210 ns. Write-1 succeeds
     from 0.896, 0.896 and 0.622 ns respectively, but earlier failed reads
     left `Q[0]` at 1, so no grid width verifies the readback of a 1.
     These three corners have a lower bound of 2.229 ns and an open upper bound.

     **CLK low is established as a pulse width at 10 corners (2.229–2.675 ns).**
     The table counts corners by the write polarities for which the sweep
     measured a complete wordline pulse at that polarity's own minimum
     (`wl_width_at_min_write0_ns` and `wl_width_at_min_write1_ns` in
     `pulse_low.json`). Both the rise and the subsequent fall must occur within the write cycle.
     A dagger (†) in the per-corner table marks the 32 figures that lack this
     evidence on one or both polarities.

     | CLK-low sweep figure | Measured on both polarities | Measured on one polarity only | Measured on neither polarity |
     |---|---:|---:|---:|
     | 0.746 ns | 0 | 0 | 22 |
     | 1.858 ns | 0 | 8 | 1 |
     | 2.229 ns | 1 | 1 | 0 |
     | 2.675 ns | 9 | 0 | 0 |
     | All corners with a figure | 10 | 9 | 23 |

     At `mos_fs/1.080V/125C` (1.858 ns), the wordline rose for each polarity,
     but neither fall was captured before the sample, 0.2 ns before the next
     CLK edge. The wordline state after that sample is unknown. Establishing a
     pulse width at the † corners needs a sweep that verifies the in-cycle
     fall. The three open upper bounds preclude a worst-case CLK-low figure.
   - At the widest non-passing width below a corner's CLK-high minimum, the
     write had succeeded and the read was unverified (not shown to fail) at 30
     of 45 corners; at the other 15 `write_ok` is false and the read
     unverified.
   - Resolution: every figure here is an upper bound, assuming monotonic
     behaviour. A lower bound comes only from a demonstrated failure (the cell
     does not hold the written value, or the read is `fail`; an unverified
     read is unknown). CLK high: at all 45 corners the widest demonstrated
     failure is three grid steps below the figure (ratio 1.73), in the write-1
     polarity; write-0, which sets the figure, has no demonstrated failure at
     any corner. CLK low: the widest demonstrated failure of either polarity is
     1.73 below the figure at 20 of the 42 corners with a figure; at the other
     22 (the 0.746 ns minima) no valid narrower width shows a failure, so the
     figure is the floor of what this sweep can test and nothing bounds it from
     below. The polarity that sets the figure has no demonstrated failure at
     any corner. These say nothing about whether a CLK-low figure is a pulse
     width (previous item). Each polarity is tested on every second grid point.
     In the CLK-high sweep each polarity behaved monotonically at every corner;
     in the CLK-low sweep 1 corner shows a failure above a pass
     (`mos_tt/1.080V/125C`: the alternation after a failed read, item above),
     so its figure is the widest such failure's successor. The reference read
     passed at every corner.
   - CLK-low stimulus limit: inputs switch from 0.35 to 0.45 ns after the CLK
     fall's 50 % point, and a write's inputs switch in the low phase of the
     previous grid width. Below a 0.5 ns low phase they have not finished when
     the next edge starts to rise, so the four narrowest grid points
     (0.300-0.518 ns) test a late command, not a pulse width. They are excluded
     from the minima and from the failure bounds
     (`per_width.stimulus_valid`). At the valid points the input setup still
     differs from point to point (low width less 0.5 ns, the write's taken from
     the previous width). A re-run with a defined setup per operation is not
     done.
   - **These widths are not a bound an integrator may design the macro's clock
     against**: schematic level with no wire parasitics, one representative
     cell, no mismatch, and upper bounds on a coarse grid.
   - Bit-line load: the DUT adds no wire capacitance to any net, so only device
     capacitance loads the bit lines; wire RC for the chosen organization is
     still open (`spec/wordline-rc-decision.md`). The origin swept its `CLK`
     widths on a whole-macro netlist with a 20 fF bit-line stand-in, about 40 %
     of its extracted wire capacitance (`gf180-sram`
     `spec/clock-pulse-bound-decision.md` at `ae120d31`), so the two sets of
     widths are not like-for-like.
   - Why no CLK-low fall is seen at the 22 corners with 0.746 ns
     minima (an inference from the reference cycle, not measured at the narrow
     widths): there the wordline falls 0.708-1.309 ns after the CLK fall, later
     than the sample point (CLK low width less 0.2 ns) at all 22, and no
     earlier than the next CLK edge at 20. The wordline would overhang the
     whole low phase.
   - Divergence from the origin's criterion: the origin's width is the smallest
     that completes its `sim/macro-smoke` sequence, which includes reads after
     an idle cycle (`gf180-sram` `spec/clock-pulse-bound-decision.md` §1 at
     `ae120d31`). This sweep requires only a write and its readback, with no
     idle cycle and no requirement that the wordline fall inside its cycle, so
     a CLK-low figure at a † corner is the width that passed that test and is
     not a demonstrated pulse width. The re-run proposed above would need to
     require the in-cycle fall.
   - Wordline width (`WL[45]`, 50 % to 50 %): 1.077-3.253 ns at a corner's CLK-high
     minimum, 2.920-3.092 ns at its CLK-low minimum (only the 10 corners established above; `—` in the table elsewhere, see `record.json` `wordline_width_at_min_ns.measured_corners`), and 2.862-3.120 ns
     at the 3 ns reference, where the wordline rises 0.682-1.628 ns after the CLK edge.
     Through the macro's control and decoder the wordline window is the CLK
     high phase shifted, not shortened by the delay: its width is the CLK high
     width plus the fall delay less the rise delay, and at the 3.000 ns
     reference the fall lags the CLK fall by 0.708-1.565 ns over the 45
     corners (0.708-1.309 ns at the 22 above). At the 3.000 ns reference it is wider than the
     CLK high phase at 25 of the 45 corners and narrower at 20. The
     write-margin bench's
     1 ns plateau is a wordline driven directly on a loaded column
     (`sim/array/bench_write.cir`), a different quantity from the macro's
     clock pin.
5. Comparison with the comp's 0.12 / 0.21 / 0.40 ns: both are minimum pulse
   widths at a clock pin between the 50 % points, but the DUT (the shipped
   whole macro with BIST and bit mask, at three diagonal corners, against this
   representative-macro DUT at 45 corners), the pass criterion (the comp's
   Liberty characterization against this sweep's write-and-readback test with
   the other phase held at one stated width and the inputs switching 0.3 ns
   after the CLK fall) and the resolution differ. No better-or-worse claim is
   made on the pulse widths. The comp's tCKH is a pin constraint with clock-to-DOUT
   (3.09 ns typ) separate, while this sweep grades the read by sampling `Q[0]`
  0.2 ns before the next edge (2.3 ns after the CLK fall in the high sweep, so
  the read may finish in the low phase) and does not measure clock-to-output,
  so the ratios are not like-for-like: 9.0x (1.075 / 0.12 ns, `mos_ff/1.320V/-40C` against the comp's fast corner at -55 C), 7.4x (1.548 / 0.21 ns, typ) and 8.0x (3.210 / 0.40 ns, slow; 3.210 ns is an upper bound there). A minimum cycle is not recorded: the
   phases were never minimised in one run. Both minima are for one nominal cell
   (word 0x5A, bit 0) with no mismatch; an array minimum is set by the worst of
   8,192 cells, a gap this record does not close. The only public comp stating a
   minimum clock low time is GF180MCU (180 nm, 1.8-5.0 V, 512 x 8): direction only.

### Power

Simulated 2026-12-08 (leakage 2026-12-28) for the representative-macro DUT (#345; figures below,
every corner in the table under "Measured figures per corner", record
`sim/macro/records/20261228T162755Z/`). Power is **recorded, with no pass threshold**;
a whole-macro measurement remains an open item. The definition `sim/macro`
applies:

- Dynamic energy: use the access-time bench to integrate supply power
  (`VDD × Isupply`, current drawn by the DUT) over one read or one write.
  Subtract the settled standby power for the same DUT, PVT corner and
  initial stored pattern multiplied by the duration of the access window.
  For each result, state the DUT scope (column, array or macro), integration
  window, address and data transitions, and output load. A column-only
  measurement omits macro loads and control energy.
- Standby leakage: initialize a stated stored pattern. With `CLK` low,
  drive `CEN` high so the transparent enable latch takes the inactive
  value. Raise `CLK` once to hold `CENL` high, then keep `CLK` high and
  all inputs static. After the clock and latch transients settle, measure
  the supply current `Istandby`. Report the current and the standby power
  `VDD × Istandby` (in nW). Each result names the stored pattern.
- Corners: the 45-corner set in `spec/sram.md`. `mos_ff`, 125 °C, 1.32 V is
  the candidate worst leakage corner and must be among those recorded; the
  reported maximum is the measured maximum across the grid, not an assumed
  corner.

Comp figures, from the shipped macro's datasheet (`libs.ref/sg13g2_sram/doc/
RM_IHPSG13_1P_256x32_c2_bm_bist.txt`, "Power Characteristics", the same file
`spec/sram.md` reads for organization and area):

| Quantity | wc (1.08 V, 125 °C) | bc (1.32 V, −55 °C) | tc (1.20 V, 25 °C) |
|---|---|---|---|
| Leakage power | 653.3 nW | 234.8 nW | 99.0 nW |
| Total typical power | 30.36 µW/MHz | 46.53 µW/MHz | 37.73 µW/MHz |

Measured (`energy.json`, `leak_zeros.json`, `leak_one1.json`, `leak_ones.json`;
windows and stimuli in `sim/macro/README.md`), no pass threshold:

- Staleness exception for both energy figures: the run simulated
  `sim/array/bench_access.cir` at `sha256:72b5c240...`; the tree holds
  `sha256:41e0554f...`. The change (commit `6c154a2`) adds only ideal monitor
  sources (four voltage-controlled, one behavioral), which draw no current from
  the VDD source the energy is integrated from. This is argued from the netlist,
  not re-simulated (the fleet refused the re-run on 2026-12-25,
  `batch_no_capacity`, and again on 2026-12-26); `record.json` `closure_exceptions` carries both hashes.
  The request changed too: the recorded run carried 24 `.meas` cards and
  `macro_post.energy_measurements()` now emits 38 (the same commit added two
  `twl_fall_*` and twelve `hs_*` half-select cards to the access bench's list).
  The six `e_*` energy cards are the same.
- Read energy per access (mean of the `read0` and `read1b` accesses):
  9454.5 fJ (`mos_ss/1.080V/125C`, lowest of the 37 corners with a figure) to 29642.7 fJ (`mos_ff/1.320V/-40C`). Write energy per access
  (mean of `write0` and `write1b`): 9426.7 fJ (`mos_ss/1.080V/125C`) to 31881.3 fJ (`mos_ff/1.320V/-40C`).
  DUT scope: the representative macro (bit slice 0 with its 256 cells, 62
  bitcells of the selected wordline as load, the other 31 I/O as load: 318 of
  the macro's 8,192 cells). Integration window: one 8 ns clock period opening
  3.5 ns before the access's CLK edge, holding the cycle's input transitions,
  the access and the precharge recovery after the CLK fall. Transitions:
  address constant at 0x5A, `D[0]` toggling, `Q[0]` following the read data.
  Output load: none beyond the out latch. Standby subtraction: the same corner
  and stored pattern, 8 ns of it.
- The leakage runs sample no storage node: each pattern label names how the
  cells were initialized (`.ic`), not a state witnessed in the measurement
  window. A re-run with cell-state witnesses is open.
- Settling: each corner and pattern integrates 22-30 ns and 30-38 ns, and has a
  figure (the 30-38 ns one) only where the two agree within 1 %. 37 corners
  pass. **8 corners have unsettled supply power and no standby or energy figure**:
  `mos_ss/1.080V/-40C`, `mos_ss/1.080V/25C`, `mos_ss/1.200V/-40C`, `mos_ss/1.320V/-40C`, `mos_tt/1.200V/-40C`, `mos_sf/1.080V/-40C`, `mos_sf/1.200V/-40C`, `mos_fs/1.200V/-40C`. No longer transient has been run for them. Records before
  `20261228T162755Z` integrated 6-14 ns, while the supply power was still
  settling; their standby figures are superseded.
- Standby leakage over the 37 settled corners, per stored pattern: 12.63 nW
  (`mos_ss/1.200V/25C`) to 17538.2 nW (17.54 uW, `mos_ff/1.320V/125C`) for
  zeros, one1 and ones alike; the three patterns agree within 3.196 nW at every
  settled corner. The lowest-leakage corners may be among the 8 without a
  figure, so 12.63 nW is not a floor. The measured maximum is 17538.2 nW at the
  candidate worst corner `mos_ff`, 125 C, 1.32 V. Standby current, zeros
  pattern: 10.52 nA to 13.29 uA.

These figures give the reference scale. **This repo's figures are the DUT's,
recorded with no pass threshold.** The comp's leakage is the whole shipped
macro's (BIST and bit mask included, 8,192 cells) at three diagonal corners;
the comp's total typical power is a whole-macro toggle event in uW/MHz. This
repo's are 318 cells and periphery over 45 corners, and an energy per access
under the window, transition and load definitions above. DUT scope and event
definitions are not matched, so no like-for-like better-or-worse claim is made.
At the three comp corners this 318-cell DUT reads
0.59-0.78x the comp's whole-macro leakage (382.8 vs 653.3 nW at ss/1.08V/125C;
162.2 vs 234.8 nW at ff/1.32V/-40C; 77.4 vs 99.0 nW at tt/1.20V/25C) and
0.31-0.69x its energy per toggle (read and write means of 9.45 and 9.43 vs 30.36 pJ at
ss/1.08V/125C; 29.64 and 31.88 vs 46.53 pJ at ff/1.32V/-40C; 17.06 and 18.08 vs 37.73 pJ at
tt/1.20V/25C). The fast-corner pairs are 15 C apart (-40 C here, -55 C for the comp).
These are the DUT's figures and no bound on the whole macro is claimed, in either
direction: the DUT is not a plain subset of it. Both bit lines of each of the 62
wordline-load cells are tied to VDD (`sim/array/array_post.py`), while in the
macro the same cells sit on precharged bit lines that can discharge during an
access, so the current through an existing cell changes too. The measured
maximum, 17.54 uW (ff/1.32V/125C), has no comp counterpart. A like-for-like
comparison needs a whole-macro DUT and a matched event definition.

### Measured figures per corner

Record `sim/macro/records/20261228T162755Z/`, all 45 corners, schematic level, the
representative-macro DUT. CLK and wordline widths in ns between the 50 %
points; energies in fJ per access (read: mean of `read0` and `read1b`, write:
mean of `write0` and `write1b`); standby power in nW. Each minimum is a grid
point (ratio 1.2); the wordline width is `WL[45]` at that corner's minimum
for each sweep. The table is `python3 -I sim/macro/macro_post.py table
sim/macro/records/20261228T162755Z`, and `sim/macro/test_macro_post.py` fails if this
text drifts from the latest record.

<!-- macro-figures:begin (sim/macro/macro_post.py table sim/macro/records/<UTC>) -->
| Corner (process / VDD / temperature) | CLK high minimum | CLK low minimum | Wordline width at the minimum, high / low sweep | Read energy | Write energy | Standby power, zeros / one1 / ones |
|---|---|---|---|---|---|---|
| `mos_tt/1.080V/-40C` | 2.229 | 2.675 | 2.226 / 3.000 | 11135.8 | 11388.0 | 13.92 / 13.92 / 13.92 |
| `mos_tt/1.080V/25C` | 2.229 | 2.675 | 2.224 / 3.001 | 11317.1 | 11721.9 | 55.03 / 55.03 / 55.03 |
| `mos_tt/1.080V/125C` | 2.229 | 2.229 † | 2.277 / — | 11317.0 | 11773.1 | 2408.38 / 2408.38 / 2408.38 |
| `mos_tt/1.200V/-40C` | 1.548 | 1.858 † | 1.538 / — | — | — | — / — / — |
| `mos_tt/1.200V/25C` | 1.548 | 1.858 † | 1.548 / — | 17061.7 | 18077.0 | 77.43 / 77.43 / 77.43 |
| `mos_tt/1.200V/125C` | 1.548 | 0.746 † | 1.590 / — | 16399.3 | 17633.3 | 2922.93 / 2922.93 / 2922.93 |
| `mos_tt/1.320V/-40C` | 1.548 | 0.746 † | 1.566 / — | 25101.2 | 26720.2 | 43.14 / 43.14 / 43.14 |
| `mos_tt/1.320V/25C` | 1.548 | 0.746 † | 1.579 / — | 24403.7 | 26202.3 | 114.80 / 114.80 / 118.00 |
| `mos_tt/1.320V/125C` | 1.548 | 0.746 † | 1.617 / — | 22811.6 | 24890.1 | 3519.03 / 3519.03 / 3519.03 |
| `mos_ss/1.080V/-40C` | 3.210 | — | 3.197 / — | — | — | — / — / — |
| `mos_ss/1.080V/25C` | 3.210 | — | 3.194 / — | — | — | — / — / — |
| `mos_ss/1.080V/125C` | 3.210 | — | 3.253 / — | 9454.5 | 9426.7 | 382.78 / 382.78 / 382.78 |
| `mos_ss/1.200V/-40C` | 2.229 | 2.675 | 2.231 / 3.006 | — | — | — / — / — |
| `mos_ss/1.200V/25C` | 2.229 | 2.675 | 2.238 / 3.014 | 14277.2 | 14676.4 | 12.63 / 12.63 / 12.63 |
| `mos_ss/1.200V/125C` | 2.229 | 2.675 | 2.284 / 3.062 | 13905.4 | 14348.9 | 469.87 / 469.87 / 469.87 |
| `mos_ss/1.320V/-40C` | 1.548 | 1.858 † | 1.563 / — | — | — | — / — / — |
| `mos_ss/1.320V/25C` | 1.548 | 1.858 † | 1.565 / — | 20584.4 | 21683.3 | 21.78 / 21.78 / 21.78 |
| `mos_ss/1.320V/125C` | 1.548 | 0.746 † | 1.592 / — | 19397.0 | 20569.4 | 574.99 / 574.99 / 574.99 |
| `mos_ff/1.080V/-40C` | 1.548 | 1.858 † | 1.561 / — | 13699.6 | 14400.6 | 57.10 / 57.10 / 57.10 |
| `mos_ff/1.080V/25C` | 1.548 | 0.746 † | 1.575 / — | 13780.9 | 14637.6 | 369.83 / 369.83 / 369.83 |
| `mos_ff/1.080V/125C` | 1.548 | 0.746 † | 1.625 / — | 13475.8 | 14543.2 | 12140.26 / 12140.26 / 12140.31 |
| `mos_ff/1.200V/-40C` | 1.075 | 0.746 † | 1.077 / — | 20730.1 | 22098.1 | 96.51 / 96.51 / 96.51 |
| `mos_ff/1.200V/25C` | 1.548 | 0.746 † | 1.587 / — | 20353.8 | 21892.6 | 496.14 / 496.14 / 496.14 |
| `mos_ff/1.200V/125C` | 1.548 | 0.746 † | 1.630 / — | 19264.1 | 21055.5 | 14644.76 / 14644.76 / 14644.76 |
| `mos_ff/1.320V/-40C` | 1.075 | 0.746 † | 1.111 / — | 29642.7 | 31881.3 | 162.23 / 162.23 / 162.23 |
| `mos_ff/1.320V/25C` | 1.075 | 0.746 † | 1.120 / — | 28586.9 | 31047.3 | 674.87 / 674.87 / 674.87 |
| `mos_ff/1.320V/125C` | 1.075 | 0.746 † | 1.146 / — | 26406.8 | 29179.8 | 17538.23 / 17538.23 / 17538.23 |
| `mos_sf/1.080V/-40C` | 2.229 | 2.675 | 2.318 / 3.091 | — | — | — / — / — |
| `mos_sf/1.080V/25C` | 2.229 | 2.675 | 2.318 / 3.092 | 10562.7 | 10805.9 | 100.22 / 100.22 / 100.22 |
| `mos_sf/1.080V/125C` | 2.229 | 0.746 † | 2.364 / — | 10604.3 | 10952.7 | 4048.44 / 4048.44 / 4048.44 |
| `mos_sf/1.200V/-40C` | 1.548 | 1.858 † | 1.612 / — | — | — | — / — / — |
| `mos_sf/1.200V/25C` | 1.548 | 2.229 | 1.621 / 3.084 | 15956.8 | 16842.7 | 135.98 / 135.98 / 135.98 |
| `mos_sf/1.200V/125C` | 1.548 | 0.746 † | 1.663 / — | 15412.9 | 16483.3 | 4922.19 / 4922.19 / 4922.19 |
| `mos_sf/1.320V/-40C` | 1.075 | 0.746 † | 1.129 / — | 23553.8 | 25001.6 | 50.13 / 50.13 / 50.13 |
| `mos_sf/1.320V/25C` | 1.075 | 0.746 † | 1.137 / — | 22892.9 | 24513.9 | 185.07 / 185.07 / 185.07 |
| `mos_sf/1.320V/125C` | 1.548 | 0.746 † | 1.677 / — | 21476.6 | 23387.4 | 5930.88 / 5930.88 / 5930.88 |
| `mos_fs/1.080V/-40C` | 2.229 | 2.675 | 2.143 / 2.920 | 12007.1 | 12360.3 | 15.36 / 15.36 / 15.36 |
| `mos_fs/1.080V/25C` | 2.229 | 2.675 | 2.144 / 2.924 | 12121.8 | 12577.8 | 57.06 / 57.06 / 57.06 |
| `mos_fs/1.080V/125C` | 2.229 | 1.858 † | 2.204 / — | 12020.0 | 12608.0 | 2290.95 / 2290.95 / 2290.95 |
| `mos_fs/1.200V/-40C` | 1.548 | 1.858 † | 1.487 / — | — | — | — / — / — |
| `mos_fs/1.200V/25C` | 1.548 | 1.858 † | 1.488 / — | 18201.1 | 19318.5 | 86.67 / 86.67 / 86.67 |
| `mos_fs/1.200V/125C` | 2.229 | 0.746 † | 2.240 / — | 17324.4 | 18641.4 | 2762.78 / 2762.78 / 2762.78 |
| `mos_fs/1.320V/-40C` | 1.548 | 0.746 † | 1.523 / — | 26787.3 | 28502.6 | 55.51 / 55.51 / 55.51 |
| `mos_fs/1.320V/25C` | 1.548 | 0.746 † | 1.533 / — | 25852.2 | 27760.9 | 135.17 / 135.17 / 135.17 |
| `mos_fs/1.320V/125C` | 1.548 | 0.746 † | 1.566 / — | 23994.9 | 26145.8 | 3308.60 / 3308.60 / 3308.60 |

† CLK low minimum not established as a pulse width: for at least one write polarity, no wordline rise and fall were both measured inside the write cycle at that polarity's own minimum (see the decision record, item 4).

Corners without a figure, with the reason:
- CLK low minimum at `mos_ss/1.080V/-40C` (no grid width verifies both polarities at this corner: write-1 with readback is not verified at any grid width: its readback cannot be told from a stuck output because Q already held the read value after the earlier failed reads (the write itself passes from 0.896 ns))
- CLK low minimum at `mos_ss/1.080V/25C` (no grid width verifies both polarities at this corner: write-1 with readback is not verified at any grid width: its readback cannot be told from a stuck output because Q already held the read value after the earlier failed reads (the write itself passes from 0.896 ns))
- CLK low minimum at `mos_ss/1.080V/125C` (no grid width verifies both polarities at this corner: write-1 with readback is not verified at any grid width: its readback cannot be told from a stuck output because Q already held the read value after the earlier failed reads (the write itself passes from 0.622 ns))
- read/write energy at `mos_tt/1.200V/-40C` (read_energy_j: no standby-subtracted energy for read0, read1b; write_energy_j: no standby-subtracted energy for write0, write1b; )
- read/write energy at `mos_ss/1.080V/-40C` (read_energy_j: no standby-subtracted energy for read0, read1b; write_energy_j: no standby-subtracted energy for write0, write1b; )
- read/write energy at `mos_ss/1.080V/25C` (read_energy_j: no standby-subtracted energy for read0, read1b; write_energy_j: no standby-subtracted energy for write0, write1b; )
- read/write energy at `mos_ss/1.200V/-40C` (read_energy_j: no standby-subtracted energy for read0, read1b; write_energy_j: no standby-subtracted energy for write0, write1b; )
- read/write energy at `mos_ss/1.320V/-40C` (read_energy_j: no standby-subtracted energy for read0, read1b; write_energy_j: no standby-subtracted energy for write0, write1b; )
- read/write energy at `mos_sf/1.080V/-40C` (read_energy_j: no standby-subtracted energy for read0, read1b; write_energy_j: no standby-subtracted energy for write0, write1b; )
- read/write energy at `mos_sf/1.200V/-40C` (read_energy_j: no standby-subtracted energy for read0, read1b; write_energy_j: no standby-subtracted energy for write0, write1b; )
- read/write energy at `mos_fs/1.200V/-40C` (read_energy_j: no standby-subtracted energy for read0, read1b; write_energy_j: no standby-subtracted energy for write0, write1b; )
- standby power, zeros pattern at `mos_tt/1.200V/-40C` (supply power not settled: 24.8078 nW then 25.5727 nW in successive windows)
- standby power, zeros pattern at `mos_ss/1.080V/-40C` (supply power not settled: 3.9193 nW then 4.7803 nW in successive windows)
- standby power, zeros pattern at `mos_ss/1.080V/25C` (supply power not settled: 7.6551 nW then 8.9483 nW in successive windows)
- standby power, zeros pattern at `mos_ss/1.200V/-40C` (supply power not settled: 6.8686 nW then 6.6280 nW in successive windows)
- standby power, zeros pattern at `mos_ss/1.320V/-40C` (supply power not settled: 12.1894 nW then 12.5801 nW in successive windows)
- standby power, zeros pattern at `mos_sf/1.080V/-40C` (supply power not settled: 19.1915 nW then 19.8863 nW in successive windows)
- standby power, zeros pattern at `mos_sf/1.200V/-40C` (supply power not settled: 31.2966 nW then 31.8742 nW in successive windows)
- standby power, zeros pattern at `mos_fs/1.200V/-40C` (supply power not settled: 29.6720 nW then 30.2570 nW in successive windows)
- standby power, one1 pattern at `mos_tt/1.200V/-40C` (supply power not settled: 24.7150 nW then 25.4800 nW in successive windows)
- standby power, one1 pattern at `mos_ss/1.080V/-40C` (supply power not settled: 3.9193 nW then 4.7803 nW in successive windows)
- standby power, one1 pattern at `mos_ss/1.080V/25C` (supply power not settled: 7.6551 nW then 8.9482 nW in successive windows)
- standby power, one1 pattern at `mos_ss/1.200V/-40C` (supply power not settled: 6.8686 nW then 6.6280 nW in successive windows)
- standby power, one1 pattern at `mos_ss/1.320V/-40C` (supply power not settled: 12.1894 nW then 12.5801 nW in successive windows)
- standby power, one1 pattern at `mos_sf/1.080V/-40C` (supply power not settled: 19.1915 nW then 19.8863 nW in successive windows)
- standby power, one1 pattern at `mos_sf/1.200V/-40C` (supply power not settled: 31.2966 nW then 31.8742 nW in successive windows)
- standby power, one1 pattern at `mos_fs/1.200V/-40C` (supply power not settled: 29.7620 nW then 30.3470 nW in successive windows)
- standby power, ones pattern at `mos_tt/1.200V/-40C` (supply power not settled: 24.8078 nW then 25.5727 nW in successive windows)
- standby power, ones pattern at `mos_ss/1.080V/-40C` (supply power not settled: 3.9193 nW then 4.7803 nW in successive windows)
- standby power, ones pattern at `mos_ss/1.080V/25C` (supply power not settled: 7.6551 nW then 8.9483 nW in successive windows)
- standby power, ones pattern at `mos_ss/1.200V/-40C` (supply power not settled: 6.8607 nW then 6.6200 nW in successive windows)
- standby power, ones pattern at `mos_ss/1.320V/-40C` (supply power not settled: 12.1894 nW then 12.5801 nW in successive windows)
- standby power, ones pattern at `mos_sf/1.080V/-40C` (supply power not settled: 19.1915 nW then 19.8863 nW in successive windows)
- standby power, ones pattern at `mos_sf/1.200V/-40C` (supply power not settled: 31.2966 nW then 31.8743 nW in successive windows)
- standby power, ones pattern at `mos_fs/1.200V/-40C` (supply power not settled: 29.6720 nW then 30.2570 nW in successive windows)
<!-- macro-figures:end -->

### Retention

"Retention" is split into two meanings so neither is dropped:

1. **Hold stability** is already a spec row: hold SNM, strictly positive at
   every corner, plus Monte Carlo (`spec/sram.md`, "What must be measured").
   That is the retention row for the supply range the spec covers.
2. **Data-retention voltage** (the lowest supply at which the cell holds)
   and any retention-mode/low-power rail are **non-goals for the canary
   tier**: the spec has one supply range, 1.08-1.32 V, and no sleep mode.
   Recorded as an open item, not a target.

## Open items

| Item | Status | Owner |
|---|---|---|
| Numeric area target | open; drawn figures recorded above, no bound proposed | array layout issue (`spec/sram.md`); a new decision record if a bound is proposed |
| Macro minimum clock pulse | CLK high measured at the 45 corners; CLK low swept at the 45 corners and established at 10 (32 not established, 3 without a figure; item 4). Representative-macro DUT, ratio-1.2 grid (`sim/macro/records/20261228T162755Z/`); the whole-macro DUT, a finer grid and the Liberty `min_pulse_width` emission remain open | Liberty generation and characterization issues |
| Dynamic and leakage power | run at the 45 corners for the representative-macro DUT, with energy and standby figures at 37 (8 corners unsettled) (`sim/macro/records/20261228T162755Z/`); the whole-macro scope and the Liberty power tables remain open | Liberty generation |
| Macro benches in the attested cold start | `sim/macro/` is outside it (`attest/item9.json`): the attested cold-start outcome predates these benches and `sim/macro/run_macro.sh` has not completed all six grids in one unassisted run, so the figures above are not covered by T1 item 9's cold start | sim harness |
| Data-retention voltage | non-goal at the canary tier | none |

## What this record changes

`spec/sram.md` gains one "Recorded" bullet in "What must be measured" for
area, minimum clock pulse and power, a retention note pointing at hold SNM,
and open-item rows. `spec/sram.md` stays Proposed; no ratified row is
relaxed and the Reference table is not edited.

Wording note: "recorded, no pass threshold" is the same form as the access
time row. `spec/access-time-target-decision.md` (Proposed) has since proposed a
typical-corner access-time threshold relative to the comp. This record does
not follow it: it sets no threshold for area, minimum clock pulse or power,
because no ratified or proposed basis exists for a bound on them, and records
that divergence for the reviewers rather than silently inheriting either
form.

## References

- `spec/sram.md` Reference table; `spec/bitcell-decision.md`;
  `spec/write-pulse-width-decision.md`
- `gf180-sram` `spec/sram.md` @ `d0bacc0`; origin finding filed as 2AMLogic/gf180-sram#293
- #73 (access time), #75 (view and corner scope), #76 (comp verification, closed)
- `layout/README.md`, `layout/reports/bitcell-record.json`,
  `layout/sram_256x32/macro.lef`; `design/control/control.spice`;
  `spec/access-time-target-decision.md`; 2AMLogic/gf180-sram#328
- #345; `sim/macro/README.md`; `sim/macro/records/20261228T162755Z/record.json`
