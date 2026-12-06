# Decision record: area, minimum clock pulse, power and retention rows

**Status**: Proposed, 2026-10-29; rationale revised 2026-12-06 against `main` (not self-ratified)
**Resolves**: #74, "spec: no area target, min-clock-pulse, power or retention rows"
(market-key findings F2, F3 from the #37 ratification review)
**Origin**: `gf180-sram` `spec/sram.md` @ `d0bacc0` has no area, minimum
clock pulse or power row either (checked 2026-10-29); its hold SNM bullet is
the only retention statement. Finding filed on the origin: 2AMLogic/gf180-sram#293.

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
| Minimum clock pulse | recorded, characterization output | Liberty characterization; a width-sweep bench is not built | none |
| Power | open item, not measured; comp figures quoted below as the scale | characterization issue (#329) | none |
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
   `macro_area_um2` in `layout/reports/macro-record-blbm.json`
   (257,579.1 µm²). `layout/README.md` records earlier stage figures (3.57×,
   4.17×) that this one supersedes; it holds no per-bit figure.
4. A numeric target is still not set. The drawn geometry now exists, but the
   spec has no basis for a bound: the cell is a custom 6T on `sg13_lv_*`
   devices and `spec/bitcell-decision.md` expects it larger than the foundry
   cell and says the ratio is "recorded, not required". A threshold such as
   "at most comp 6.04 µm²/bit" would fail the current layout by 5×, so it is a
   product decision, not a fix. Rejected here; a numeric target may be
   proposed by a new decision record.
   **Buyer-facing statement: density is not a claim for this block.** At 5.20×
   the comp's area per bit (and wider like-for-like, since the comp carries
   BIST and a bit mask), this macro is a verification vehicle, not an
   area-competitive part. The shipped family reaches 3.59 µm²/bit at scale
   (`RM_IHPSG13_1P_8192x32_c4`, LEF `SIZE 1520.16 BY 618.3`).
5. Form follows the origin: `gf180-sram`
   `spec/area-clock-pulse-power-decision.md` also records and sets no
   threshold, and splits macro, per-bit and bitcell figures with distinct
   statuses. Sources are cited per figure above.

### Minimum clock pulse

1. Comp Liberty `A_CLK` minimum pulse width (`timing_type : "min_pulse_width"`,
   `rise_constraint`, re-derived from the three shipped `.lib` files):
   0.12 / 0.21 / 0.40 ns (fast / typ / slow).
2. It is **recorded, with no pass threshold**. It is **uncharacterized** for
   this macro: no bench exists. The origin defines it as a measured quantity,
   the shortest `CLK` width at which the macro still completes a correct read
   or write (2AMLogic/gf180-sram#328). This repo defines it the same way once
   a bench exists: a width sweep judged by successful reads and writes, per
   corner, holding the opposite clock phase at a stated width. If only the high
   time is swept, the low time is recorded as uncharacterized. Until then the Liberty `min_pulse_width`
   entry, if generated, is a characterization artifact and not evidence.
   **Stated plainly: until that bench exists the delivered Liberty ships
   without a validated `min_pulse_width` constraint**, and an integrator must
   not take any such entry as a signoff STA constraint. The comp publishes
   0.12 / 0.21 / 0.40 ns; this macro publishes no value.
3. Relation to the fixed 1 ns write pulse: the write pulse is the
   **testbench wordline window** used to measure write margin; the minimum
   clock pulse is a property of the finished macro's clock path. They are
   different quantities and neither bounds the other. The macro's internal
   wordline enable is gated by a delayed copy of the clock inside `XCTL`
   (`design/control/control.spice`), so external clock high time and internal
   wordline duration differ by path delays that vary with PVT and load.
   The comp's 0.40 ns constraint is a different quantity (an external
   clock-pin constraint) and neither corroborates nor contradicts the 1 ns
   window. A period check does not fix the high phase: the same period admits
   a short or a long high time, and the internal wordline enable is generated
   from the overlap of the clock and its delayed copy, so no ranking between
   the two numbers is inferred. When the macro's own
   minimum pulse is measured, it is recorded next to the write pulse; if the
   write needs more than the measured minimum allows, that is reported as a
   finding, not absorbed by editing either number.

### Power

Not measured, and no value is invented. Power is **recorded, with no pass
threshold**, and is an open item. A measurable definition, to be applied by
the characterization issue that owns Liberty power tables:

- Dynamic: energy per read and per write access, from the same column or
  array testbench that produces access time.
- Leakage: standby supply current with `CEN` deasserted, array holding a
  stated data pattern. Standby current depends on stored state, temperature
  and off-device bias, so each figure names its pattern.
- Corners: the 45-corner set in `spec/sram.md`. `mos_ff`, 125 °C, 1.32 V is
  the candidate worst leakage corner and must be among those recorded; the
  reported maximum is the measured maximum across the grid, not an assumed
  corner.
- Each energy figure names its DUT scope (column, array or macro) and its
  integration window; a column-only measurement omits macro loads and
  control energy.

Comp figures, from the shipped macro's datasheet (`libs.ref/sg13g2_sram/doc/
RM_IHPSG13_1P_256x32_c2_bm_bist.txt`, "Power Characteristics", the same file
`spec/sram.md` reads for organization and area):

| Quantity | wc (1.08 V, 125 °C) | bc (1.32 V, −55 °C) | tc (1.20 V, 25 °C) |
|---|---|---|---|
| Leakage power | 653.3 nW | 234.8 nW | 99.0 nW |
| Total typical power | 30.36 µW/MHz | 46.53 µW/MHz | 37.73 µW/MHz |

These are the reference scale for the two quantities defined above, not a
target. Marked: **this repo's power not measured; no pass threshold.** The
comp's total power figure is per toggle event on the whole macro; whatever
scope this repo's energy figure uses (column, array or macro) is stated next
to it and not compared across scopes.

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
| Macro minimum clock pulse | open, uncharacterized; needs a width-sweep bench | Liberty generation and characterization issues |
| Dynamic and leakage power | open, not measured | #329 |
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
