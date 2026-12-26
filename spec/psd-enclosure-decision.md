# Decision record: pSD enclosure of the bitcell pull-up gates

**Status**: Proposed, 2026-12-26 (not self-ratified; ratification is an
operator step)
**Resolves**: the bitcell's `pSD.i` question of #395 ("enlarge pSD, or
 draw `SRAM.drawing`")

## Question

The PDK's native KLayout deck (`rule_decks/sg13g2_maximal.drc`) reports
`pSD.i`, "Min. pSD enclosure of PFET gate not inside ThickGateOx = 0.30",
twice on `layout/bitcell/sg13g2_sram_bitcell_6t.gds` (#388): once per
pull-up gate. The rule exempts shapes under the `SRAM.drawing` marker
(25/0). Fix it by enlarging pSD, or by drawing the marker?

## Answer

**Enlarge pSD. The bitcell still draws no `SRAM.drawing`.**

The pull-up row narrows to the channel necks (W = 0.15 µm) at the two
inverter gates. pSD enclosed those necks by 0.18 µm (`pSD.c`), where the
deck asks 0.30 µm on the gate side (`pSD.i`). pSD now extends
`PSD_ENC_GATE` = 0.30 µm below the pull-up row (`layout/bitcell/generate.py`),
to y = 2.12 µm in the cell frame. Nothing else in the cell moved.

Why not the marker:

1. **What the marker relaxes is not surveyed.** The full list of rules it
   scopes and whether the curated `klt drc --deck sg13g2` deck honours it are
   both unknown ([`layout/reports/sram-rule-survey.md`](../layout/reports/sram-rule-survey.md)).
   A marker drawn to silence one rule would relax an unrecorded set of
   others, and every "clean" on the cell would then mean "clean under
   rules nobody has listed".
2. **The relaxation buys nothing here.** `Cnt.c.SRAM` (Activ enclosure of
   Cont, 0.006 µm) is the one numbered relaxation, and the cell's contacts
   sit in 0.30 µm pads by construction. The density pass that would use it
   is future work with its own record.
3. **The fix is free.** The extra pSD lies over field and the two
   cross-couple gate landings, inside the n-well's extent (the well bottom
   is at 2.11 µm), so the pitch box, the area (2.870 × 3.605 µm,
   10.346 µm²) and the mirror-abutment contract are unchanged.

## Evidence

All measured 2026-12-26 in the PDK checkout `~/share/pdk/ihp-sg13g2`
(`fetched:0.3.0`), standalone KLayout 0.30.12 through `klt drc`.

- **The rule.** `sg13g2_maximal.drc`: `PGate.ext_enclosed(pSD_Nsram, 0.3.um)`,
  where `PGate` is GatPoly over p+ Activ and `pSD_Nsram` is pSD outside
  `SRAM.drawing`. The gate's enclosure is measured from the channel edge on
  every side; on this cell only the neck side was short (0.18 µm). The pad
  side had 0.48 µm.
- **The markers.** #388's record `layout/reports/drc-native-maximal-bitcell.json`:
  two `pSD.i` markers, x 1.075 .. 1.205 µm (the left inverter gate) and
  1.665 .. 1.795 µm, y 2.24 .. 2.42 µm: pSD's bottom edge against the
  pull-up row's bottom edge.
- **After the change.** `layout/reports/drc-native-395-maximal-bitcell.json`
  and `layout/reports/drc-native-395-maximal-tile2x2.json` each report
  `violation_count: 0`; `drc-native-395-main-bitcell.json` and
  `drc-native-395-main-tile2x2.json` likewise. The neighbouring rules that
  the larger pSD could have broken (`pSD.c`, `pSD.d`, `pSD.j`, `NW.c`)
  report nothing.
- **Unaffected evidence.** The change touches pSD only: no Activ, GatPoly,
  Cont or metal shape moved, so the extracted netlist and every parasitic of
  the post-layout record are those of the same geometry. Measured: the
  PDK-free `klt pex --extract-only` digest of the re-minted bitcell at the
  record's pin (klayout-tools 0.9.2) is `e5dccc84…bd544`, the
  `pdk_free_spice_sha256` of `sim/bitcell/records/20261120T230551Z/record.json`
  (`./layout/verify.sh` step 11). The PDK-bound leg was not re-run.
- **Periphery.** The periphery PMOS devices carry the same 0.18 µm
  enclosure (`layout/sram_256x32/generate.py`, `mos`: 10 of #388's 18 macro
  `pSD.i` markers; the other 8 were the array's bitcell and are gone). They
  are not changed by this record; the macro-side fixes
  of #395 (that enclosure, the metal endcap and area rules, `Act.d` and the
  off-grid fill) are still open.
