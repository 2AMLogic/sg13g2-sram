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
| Minimum clock pulse | uncharacterized, for publication in Liberty | per-corner macro clock-width sweep (bench pending) | none |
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
2. The minimum is **recorded, with no pass threshold**. It is
   **uncharacterized** until a macro width-sweep bench exists. Following
   2AMLogic/gf180-sram#328, sweep one `CLK` phase at a time at each PVT corner,
   holding the other phase at a stated width. Record the shortest phase
   that gives correct read data and successful writes verified by readback.
   If only the high phase is swept, leave the low phase uncharacterized.
   The measured widths feed the Liberty `min_pulse_width` constraints.
   Until the sweep is run, there is no validated constraint for signoff STA.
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

### Power

Not measured, and no value is invented. Power is **recorded, with no pass
threshold**, and is an open item. A measurable definition, to be applied by
the characterization issue that owns Liberty power tables:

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

These figures give the reference scale. **This repo's power is unmeasured
and has no pass threshold.** The comp's total typical power is for a
whole-macro toggle event. A numerical comparison with this macro's energy
per read or write requires a common DUT scope, event definition (including
transitions and load) and treatment of standby energy.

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
