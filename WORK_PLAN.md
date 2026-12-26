# Work Plan

Snapshot of GitHub label state as of the last merged Guide docs-maintenance
PR — it may lag live labels until the next docs-maintenance PR merges and
refreshes this file. Date the snapshot with `git log -1 -- WORK_PLAN.md`.
Only the region between the markers is machine-generated.

<!-- guide:plan-body:start -->
_Generated: 2026-12-25T18:04:58Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

_None._

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

- **#107**: layout: route global control fan-out and per-slice DL/DOUT *(held)*

## Important

`loom:important`; taken before unlabelled work.

- **#30**: T1 item 4 (LVS clean): klt lvs of the full macro vs the item-1 netlist *(held)*
- **#31**: T1 item 11 (power delivery): klt erc supply spec for the macro rails *(held)*
- **#68**: spec: margins row has no Monte Carlo evidence *(held)*
- **#88**: Macro layout: route periphery, array-to-column-path and pins so the macro is extractable
- **#95**: layout: macro periphery signal nets and pin connection *(held)*
- **#108**: layout: connect macro pins, signals record, verify and README *(held)*
- **#230**: T1 item 6, pilot: size the write-margin Monte Carlo cost at small n and move the level search onto klt's built-in bisection (feeds the #68 budget decision) *(held)*
- **#359**: Measure worst-polarity write margin on one mismatched SRAM column
- **#391**: layout: sram_256x32 macro.gds is offset from macro.lef by (-230.9, -154.81) um; supply pins are obstructed from above

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

_None._

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

_None._

## In Progress

Issues currently being built (`loom:building`).

- **#126**: netlist: scalar WEN vs the origin's per-bit WEN[31:0]; Views row ratified by #79 assumes the per-bit interface
- **#345**: Measure min clock pulse, read/write energy and standby leakage for the ratified sram record
- **#359**: Measure worst-polarity write margin on one mismatched SRAM column
- **#388**: Run the PDK's KLayout DRC deck on the bitcell, 2x2 tile and macro and compare it with the curated deck
- **#391**: layout: sram_256x32 macro.gds is offset from macro.lef by (-230.9, -154.81) um; supply pins are obstructed from above

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

- **#354**: WIP: inter-block fan-out routing (issue #107, prior builder work)
- **#355**: feat(sim/macro): record minimum clock pulse, energy per access and standby leakage at 45 corners
- **#364**: feat: pair single-column write-margin Monte Carlo across PVT *(held)*
- **#396**: layout: record PDK-native DRC on the bitcell, 2x2 tile and macro (#388)

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides).

_None._

## Proposed

Issues carrying `loom:curated`.

- **#30**: T1 item 4 (LVS clean): klt lvs of the full macro vs the item-1 netlist *(curated)* *(held)*
- **#68**: spec: margins row has no Monte Carlo evidence *(curated)* *(held)*
- **#88**: Macro layout: route periphery, array-to-column-path and pins so the macro is extractable *(curated)*
- **#107**: layout: route global control fan-out and per-slice DL/DOUT *(curated)* *(held)*
- **#126**: netlist: scalar WEN vs the origin's per-bit WEN[31:0]; Views row ratified by #79 assumes the per-bit interface *(curated)*
- **#230**: T1 item 6, pilot: size the write-margin Monte Carlo cost at small n and move the level search onto klt's built-in bisection (feeds the #68 budget decision) *(curated)* *(held)*
- **#345**: Measure min clock pulse, read/write energy and standby leakage for the ratified sram record *(curated)*
- **#359**: Measure worst-polarity write margin on one mismatched SRAM column *(curated)*
- **#373**: Measure full-word write and neighbor readback at all 45 PVT corners *(curated)* *(held)*
- **#388**: Run the PDK's KLayout DRC deck on the bitcell, 2x2 tile and macro and compare it with the curated deck *(curated)*
- **#391**: layout: sram_256x32 macro.gds is offset from macro.lef by (-230.9, -154.81) um; supply pins are obstructed from above *(curated)*

## Proposed (Architect / Hermit)

- **#372**: Expose all 32 write-mask pins in the generated GDS, socket and LEF *(architect)* *(held)*
- **#374**: Compare schematic and extracted macro measurements for T1 item 7 *(architect)* *(held)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 0 |
| Very important | 1 |
| Important | 9 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 0 |
| In Progress (`loom:building`) | 5 |
| Held, no other bucket | 2 |
| PRs awaiting review | 4 |
| Approved PRs awaiting merge | 0 |
| Curated | 11 |
| Architect / Hermit proposals | 2 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
