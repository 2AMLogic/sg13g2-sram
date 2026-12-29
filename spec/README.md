# spec

Proposed specification for the SG13G2 SRAM macro. Nothing here is ratified
until an operator approves the PR that landed it.

| File | What it is |
|---|---|
| [`sram.md`](sram.md) | The target spec: every parameter as target / stretch, the 45-corner set, the reference row for the shipped macro |
| [`porting-plan.md`](porting-plan.md) | Every item inherited from `gf180-sram` (with its commit) or re-derived (with the reason) |
| [`bitcell-decision.md`](bitcell-decision.md) | The first question: is the SG13G2 bitcell usable standalone? |
| [`write-pulse-width-decision.md`](write-pulse-width-decision.md) | The fixed write-pulse width for write margin |
| [`write-margin-definition-decision.md`](write-margin-definition-decision.md) | What write margin means: unit, sign, resolution, flip criterion, no-flip rule, which bench is signed off |
| [`area-pulse-power-decision.md`](area-pulse-power-decision.md) | Area, external clock pulse and power: recorded, no pass threshold; retention keeps its positive hold-SNM criterion; open items |
| [`wordline-rc-decision.md`](wordline-rc-decision.md) | Proposed physical row/column organization and the required wire-RC check |
| [`access-time-target-decision.md`](access-time-target-decision.md) | Proposed access-time pass threshold: typical clock-to-Q no worse than the comp's 3.05 ns |
| [`signoff-tooling-decision.md`](signoff-tooling-decision.md) | Sign-off envelope and table tooling from `gf180-sram` is not ported |
| [`ratification-review-decision.md`](ratification-review-decision.md) | Post-hoc two-key review of `sram.md` as merged in #7: keys run 2026-10-29 on #37: EE request-changes, market uncompetitive; spec stays Proposed |
| [`views-and-liberty-corners-decision.md`](views-and-liberty-corners-decision.md) | Verilog and CDL become target views; Liberty is delivered at all 45 corners |
| [`psd-enclosure-decision.md`](psd-enclosure-decision.md) | The bitcell's `pSD.i` finding is fixed by enlarging pSD, not by drawing `SRAM.drawing` |
