# Work Plan

Snapshot of GitHub label state as of the last merged Guide docs-maintenance
PR — it may lag live labels until the next docs-maintenance PR merges and
refreshes this file. Date the snapshot with `git log -1 -- WORK_PLAN.md`.
Only the region between the markers is machine-generated.

<!-- guide:plan-body:start -->
_Generated: 2026-12-29T18:54:30Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

_None._

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

_None._

## Important

`loom:important`; taken before unlabelled work.

- **#30**: T1 item 4 (LVS clean): klt lvs of the full macro vs the item-1 netlist
- **#31**: T1 item 11 (power delivery): klt erc supply spec for the macro rails *(held)*
- **#68**: spec: margins row has no Monte Carlo evidence *(held)*
- **#88**: Macro layout: route periphery, array-to-column-path and pins so the macro is extractable
- **#230**: T1 item 6, pilot: size the write-margin Monte Carlo cost at small n and move the level search onto klt's built-in bisection (feeds the #68 budget decision)
- **#359**: Measure worst-polarity write margin on one mismatched SRAM column
- **#372**: Expose all 32 write-mask pins in the generated GDS, socket and LEF *(held)*
- **#373**: Measure full-word write and neighbor readback at all 45 PVT corners *(held)*
- **#374**: Compare schematic and extracted macro measurements for T1 item 7 *(held)*

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

_None._

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

_None._

## In Progress

Issues currently being built (`loom:building`).

- **#30**: T1 item 4 (LVS clean): klt lvs of the full macro vs the item-1 netlist
- **#126**: netlist: scalar WEN vs the origin's per-bit WEN[31:0]; Views row ratified by #79 assumes the per-bit interface
- **#230**: T1 item 6, pilot: size the write-margin Monte Carlo cost at small n and move the level search onto klt's built-in bisection (feeds the #68 budget decision)
- **#359**: Measure worst-polarity write margin on one mismatched SRAM column
- **#395**: layout: fix PDK-native DRC violations on the pin-routed macro

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

_None._

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides), and PRs marked `*(draft: not queued)*` are drafts the Champion queue skips.

_None._

## Proposed

Issues carrying `loom:curated`.

- **#30**: T1 item 4 (LVS clean): klt lvs of the full macro vs the item-1 netlist *(curated)*
- **#68**: spec: margins row has no Monte Carlo evidence *(curated)* *(held)*
- **#88**: Macro layout: route periphery, array-to-column-path and pins so the macro is extractable *(curated)*
- **#126**: netlist: scalar WEN vs the origin's per-bit WEN[31:0]; Views row ratified by #79 assumes the per-bit interface *(curated)*
- **#230**: T1 item 6, pilot: size the write-margin Monte Carlo cost at small n and move the level search onto klt's built-in bisection (feeds the #68 budget decision) *(curated)*
- **#359**: Measure worst-polarity write margin on one mismatched SRAM column *(curated)*
- **#373**: Measure full-word write and neighbor readback at all 45 PVT corners *(curated)* *(held)*
- **#395**: layout: fix PDK-native DRC violations on the pin-routed macro *(curated)*

## Proposed (Architect / Hermit)

- **#372**: Expose all 32 write-mask pins in the generated GDS, socket and LEF *(architect)* *(held)*
- **#374**: Compare schematic and extracted macro measurements for T1 item 7 *(architect)* *(held)*
- **#402**: Isolate transient simulation requests in each run’s work directory *(hermit)* *(held)*
- **#416**: Share the 2x2 bitcell tile LVS reference between verification and report minting *(hermit)*
- **#420**: Move the duplicated _num / _err / _join_continuations / _sha256 post-processing helpers into post_common *(hermit)*
- **#425**: Route macro and extracted-write single requests through run_klt *(hermit)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 0 |
| Very important | 0 |
| Important | 9 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 0 |
| In Progress (`loom:building`) | 5 |
| Held, no other bucket | 1 |
| PRs awaiting review | 0 |
| Approved PRs awaiting merge | 0 |
| Curated | 8 |
| Architect / Hermit proposals | 6 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
