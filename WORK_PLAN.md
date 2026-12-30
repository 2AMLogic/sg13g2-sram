# Work Plan

Snapshot of GitHub label state as of the last merged Guide docs-maintenance
PR — it may lag live labels until the next docs-maintenance PR merges and
refreshes this file. Date the snapshot with `git log -1 -- WORK_PLAN.md`.
Only the region between the markers is machine-generated.

<!-- guide:plan-body:start -->
_Generated: 2026-12-30T22:13:05Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

_None._

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

- **#374**: Compare schematic and extracted macro measurements for T1 item 7

## Important

`loom:important`; taken before unlabelled work.

- **#68**: spec: margins row has no Monte Carlo evidence *(held)*
- **#359**: Measure worst-polarity write margin on one mismatched SRAM column
- **#372**: Expose all 32 write-mask pins in the generated GDS, socket and LEF *(held)*
- **#373**: Measure full-word write and neighbor readback at all 45 PVT corners *(held)*

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

_None._

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

- **#359**: Measure worst-polarity write margin on one mismatched SRAM column — open PR #364 (held)

## In Progress

Issues currently being built (`loom:building`).

- **#126**: netlist: scalar WEN vs the origin's per-bit WEN[31:0]; Views row ratified by #79 assumes the per-bit interface

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

_None._

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides), and PRs marked `*(draft: not queued)*` are drafts the Champion queue skips.

_None._

## Proposed

Issues carrying `loom:curated`.

- **#68**: spec: margins row has no Monte Carlo evidence *(curated)* *(held)*
- **#126**: netlist: scalar WEN vs the origin's per-bit WEN[31:0]; Views row ratified by #79 assumes the per-bit interface *(curated)*
- **#359**: Measure worst-polarity write margin on one mismatched SRAM column *(curated)*
- **#373**: Measure full-word write and neighbor readback at all 45 PVT corners *(curated)* *(held)*

## Proposed (Architect / Hermit)

- **#372**: Expose all 32 write-mask pins in the generated GDS, socket and LEF *(architect)* *(held)*
- **#374**: Compare schematic and extracted macro measurements for T1 item 7 *(architect)*
- **#416**: Share the 2x2 bitcell tile LVS reference between verification and report minting *(hermit)*
- **#420**: Move the duplicated _num / _err / _join_continuations / _sha256 post-processing helpers into post_common *(hermit)*
- **#425**: Route macro and extracted-write single requests through run_klt *(hermit)*
- **#428**: Verify bitcell GDS without overwriting tracked streams *(hermit)*
- **#431**: Share the fleet bucket redaction rule between stderr and word-readback JSON *(hermit)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 0 |
| Very important | 1 |
| Important | 4 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 0 |
| In Progress (`loom:building`) | 1 |
| Held, no other bucket | 1 |
| PRs awaiting review | 0 |
| Approved PRs awaiting merge | 0 |
| Curated | 4 |
| Architect / Hermit proposals | 7 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
