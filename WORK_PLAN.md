# Work Plan

Snapshot of GitHub label state as of the last merged Guide docs-maintenance
PR — it may lag live labels until the next docs-maintenance PR merges and
refreshes this file. Date the snapshot with `git log -1 -- WORK_PLAN.md`.
Only the region between the markers is machine-generated.

<!-- guide:plan-body:start -->
_Generated: 2026-12-07T07:02:25Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

- **#80**: docs: add decision record for area, min-clock-pulse, power and retention spec rows *(held: champion ratification hold)*
- **#81**: docs(spec): pin the write-margin definition in a decision record *(held: champion ratification hold)*
- **#336**: chore(loom): resync installed Loom to v0.20.101 *(held: champion merge-risk hold)*

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

- **#107**: layout: route global control fan-out and per-slice DL/DOUT

## Important

`loom:important`; taken before unlabelled work.

- **#30**: T1 item 4 (LVS clean): klt lvs of the full macro vs the item-1 netlist *(held)*
- **#31**: T1 item 11 (power delivery): klt erc supply spec for the macro rails *(held)*
- **#68**: spec: margins row has no Monte Carlo evidence *(held)*
- **#88**: Macro layout: route periphery, array-to-column-path and pins so the macro is extractable
- **#95**: layout: macro periphery signal nets and pin connection *(held)*
- **#108**: layout: connect macro pins, signals record, verify and README *(held)*
- **#230**: T1 item 6, pilot: size the write-margin Monte Carlo cost at small n and move the level search onto klt's built-in bisection (feeds the #68 budget decision) *(held)*

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

- **#107**: layout: route global control fan-out and per-slice DL/DOUT
- **#330**: Drop duplicate KLT_VERSION in ci.yml and its mismatch check
- **#332**: Drop the klt pin copy from the item-9 inventory: a seventh synced site the 0.9.2 bump missed

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

_None._

## In Progress

Issues currently being built (`loom:building`).

- **#71**: spec: write-margin definition under-specified
- **#74**: spec: no area target, min-clock-pulse, power or retention rows
- **#126**: netlist: scalar WEN vs the origin's per-bit WEN[31:0]; Views row ratified by #79 assumes the per-bit interface

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

_None._

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides).

- **#80**: docs: add decision record for area, min-clock-pulse, power and retention spec rows — closes #74 *(held: champion ratification hold)*
- **#81**: docs(spec): pin the write-margin definition in a decision record — closes #71 *(held: champion ratification hold)*
- **#336**: chore(loom): resync installed Loom to v0.20.101 *(held: champion merge-risk hold)*

## Proposed

Issues carrying `loom:curated`.

- **#30**: T1 item 4 (LVS clean): klt lvs of the full macro vs the item-1 netlist *(curated)* *(held)*
- **#68**: spec: margins row has no Monte Carlo evidence *(curated)* *(held)*
- **#71**: spec: write-margin definition under-specified *(curated)*
- **#74**: spec: no area target, min-clock-pulse, power or retention rows *(curated)*
- **#88**: Macro layout: route periphery, array-to-column-path and pins so the macro is extractable *(curated)*
- **#107**: layout: route global control fan-out and per-slice DL/DOUT *(curated)*
- **#126**: netlist: scalar WEN vs the origin's per-bit WEN[31:0]; Views row ratified by #79 assumes the per-bit interface *(curated)*
- **#230**: T1 item 6, pilot: size the write-margin Monte Carlo cost at small n and move the level search onto klt's built-in bisection (feeds the #68 budget decision) *(curated)* *(held)*
- **#330**: Drop duplicate KLT_VERSION in ci.yml and its mismatch check *(curated)*
- **#332**: Drop the klt pin copy from the item-9 inventory: a seventh synced site the 0.9.2 bump missed *(curated)*

## Proposed (Architect / Hermit)

_None._

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 3 |
| Very important | 1 |
| Important | 7 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 3 |
| In Progress (`loom:building`) | 3 |
| Held, no other bucket | 3 |
| PRs awaiting review | 0 |
| Approved PRs awaiting merge | 3 |
| Curated | 10 |
| Architect / Hermit proposals | 0 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
