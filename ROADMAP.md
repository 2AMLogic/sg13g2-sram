# Roadmap

A fixed 1 kB (256 x 32) single-port 1RW SRAM macro on IHP SG13G2 at 1.2 V, ported
from `gf180-sram` with the PDK as the variable; the array, macro LVS and view
generation are the klayout-tools surface under test. The deliverable is T1
(sim-validated) on the klayout-tools evidence tiers (#3): all 11 items graded
`met` in `manifests/sg13g2-sram.signoff.json`, which needs a fully routed macro
that is DRC and LVS clean and a ratified spec met at all 45 PVT corners with
Monte Carlo and post-layout evidence. Every tool gap found on the way is filed on
klayout-tools ([`CLAUDE.md`](CLAUDE.md), friction protocol).

Status as of 2026-12-21, `main` @ `d9a7c12`. Issue and PR states are as read from
the tracker on that date. This file orders the work and names what holds it; the
evidence of record is the signoff record, `layout/reports/`, `sim/*/records/` and
`spec/`. `WORK_PLAN.md` is the generated label view, not direction.

## Where it stands

`manifests/sg13g2-sram.signoff.json` is the verdict of record: **5 of 11 T1 items
met, `tier: null`**, unchanged in count since the last revision of this file.

| T1 item | Grade | Evidence or gap |
|---|---|---|
| 1 Design sources | met | `design/` up to `design/macro/macro.spice`; `attest/item1.envelope.json` |
| 2 Layout | met | generated `layout/sram_256x32/macro.gds`, LEF, socket; `attest/item2.envelope.json` |
| 3 DRC clean | met | `layout/reports/drc-macro.json`: clean at the 0.9.2 signoff pin, 43 rules checked, 20 inapplicable; coverage gaps in [`layout/README.md`](layout/README.md) |
| 4 LVS clean | unmet | macro is partly routed, so not LVS-able (#30) |
| 5 Corners vs a ratified spec | unmet | 45-corner records exist; [`spec/sram.md`](spec/sram.md) is Proposed, not ratified |
| 6 Monte Carlo | unmet | ten-sample driven-column pilot at typical conditions (#349). The standalone bitcell campaign (#68) and paired loaded-column campaign (#359) remain open. |
| 7 Post-layout verification | unmet | bitcell half done (#228); the macro run needs item 4 |
| 8 Characterization report | unmet | table exists ([`sim/characterization/`](sim/characterization/README.md), #361) with its gaps listed; needs items 5 to 7 |
| 9 Testbenches shipped | met | `attest/item9.envelope.json`, cold start `sim/run_all.sh` |
| 10 Repo hygiene | met | `attest/item10.envelope.json` |
| 11 Power delivery | unmet | as-built ERC reports detached VDD/VSS pins (#229). Item 11 needs clean ERC after the pin connections (#108) and supply pairing from item 4 (#30). |

**Layout**, per `layout/reports/macro-record-supply-terminals.json`: array
interface, body ties, supply rails, every leaf-cell and in-block signal net
(`column_mux` `BLBM` joined, #159) and all 1,038 VDD and 620 VSS periphery supply
pads (#231) are routed. `not_drawn`: signal nets between the blocks, inter-block
fan-out, signal pin routing, and the VDD/VSS pin connection to the rails. As
built, `layout/reports/erc-macro.json` carries two `erc.unconnected_net` findings
(VDD, VSS), the detached pin squares that #108 owns. `klt array-check` has been
run (#160, `layout/reports/array-check-macro.json`). Size 417.88 x 616.395 um
(257,579 um2, 5.20x the shipped macro; recorded, no threshold,
[`spec/area-pulse-power-decision.md`](spec/area-pulse-power-decision.md)).

**Simulation**, all schematic-level ([`sim/array/README.md`](sim/array/README.md)):
the October 45-corner grid passes with worst in-situ read SNM 145 mV, worst write
margin 250 mV and slowest read-of-1 access 3.2241 ns. The December write grid
(#358, `sim/array/records/20261213T040704Z/`) passes all 45 corners under the
provisional 25 mV guard band, worst 249.80 mV, weak-driver control detected.

The **two-key spec review** (#37) closed after the EE key returned
`request-changes` and the market key returned `uncompetitive`. PRs #77, #78,
#80, #81 and #84 addressed several findings. Issues #37, #69, #71, #72 and #74
closed December 7–13. EE finding #68 remains open for
standalone bitcell read SNM, hold SNM and write-margin Monte Carlo evidence.
`spec/sram.md` still reads Proposed and
[`spec/ratification-review-decision.md`](spec/ratification-review-decision.md)
still reads "Awaiting operator disposition". On the README's maturity ladder the
repo is past "array assembled" in layout terms and formally at "spec proposed".

The item 9 re-attestation block recorded here on 2026-11-13 is discharged at the
klayout-tools 0.9.2 pin (#172, #219), and the PRs it held, bar #130, have merged.

## Now

Each of these has an open PR. None is moving without the step named.

1. **Route global control fan-out and per-slice DL/DOUT** (#107, PR #354,
   `loom:very-important`). Operator ruling on the PR, 2026-12-21: widen the slice
   margin or pitch so the escape routes its ports with the body-tie pads
   honoured; the area cost is accepted; do not touch the signoff evidence or
   relax the body-tie rule. Done when the nets named in #107 are each one
   connected net with no short under `klt extract` and `./layout/verify.sh`
   passes. The PR's generator tests are red and it carries `loom:operator`.
2. **Paired write-margin Monte Carlo across PVT** (#359, PR #364). Both write
   polarities on one mismatched column realization, with bracket-aware confidence
   intervals; the statistical write-margin row stays unratified until it lands
   (`spec/sram.md`, Statistical treatment). Remaining: a batch record of the
   corrected bench (45 corners x 40 draws, 16 weak-driver controls, two same-seed
   repeats), which needs a batch-enabled submitter.
3. **Clock pulse, energy per access and standby leakage** (#345, PR #355).
   The representative bench covers 318 of 8,192 cells. Across 45 corners it
   reports CLK-high sweep results, read and write energy per access, and
   standby leakage. It establishes a CLK-low minimum at 20 corners. At 22 the
   sweep does not establish a pulse width, and at three it gives no figure.
   CLK-low evidence at those 25 corners, whole-macro characterization, and Liberty
   constraints and power tables remain open. The PR conflicts with `main`
   and carries `loom:operator`. [Pulse and power record on PR #355](https://github.com/2AMLogic/sg13g2-sram/blob/2a173c7047f48ca5230a40cc3f43933d73cbee7e/spec/area-pulse-power-decision.md#L125-L131)
4. **Per-bit `WEN[31:0]` in the macro netlist** (#126, PR #130). The Views row
   assumes the per-bit interface; the netlist exposes a scalar `WEN`. Held on an
   operator ruling whose premise has changed (see Open direction questions).

## Next

In dependency order after #107:

- **Connect macro pins, signals record, verify, README** (#108). Done when every
  pin square is on its labelled net, VDD/VSS reach the rails, and a signals
  record lists expected vs connected nets. Closes #95 and #88.
- **Layout pins for per-bit `WEN[31:0]`**: after PR #130; the generator and LEF
  draw one `WEN` pin today. Needs an issue, or #108 rescoped.
- **Macro LVS, T1 item 4** (#30): `klt lvs` of the extracted macro against
  `design/macro/macro.spice` reports `status: match` with `power_connectivity`
  not `mismatch`.
- **Power delivery, T1 item 11** (#31). Connect the detached VDD and VSS pins
  to their rails in #108, then pair both supplies in the macro LVS report
  (#30). Rerun `klt erc` on that same layout and cite the clean report
  alongside the LVS pairing.
- **Macro post-layout re-run, T1 item 7**: the spec benches on the extracted
  macro netlist, recorded beside the schematic results
  (`sim/bitcell/records/20261120T230551Z/record.json`, `not_established`).
- **Wordline and bit-line wire-RC check**
  ([`spec/wordline-rc-decision.md`](spec/wordline-rc-decision.md)), and the
  cell-end write measurements with column wire resistance, capacitance and the
  VSS return that the 25 mV guard band still needs (`spec/sram.md`): both need
  parasitic extraction of the routed macro.
- **Full-word macro benches**: complementary 32-bit writes and readback through
  the full macro at each claimed corner
  ([`sim/characterization/README.md`](sim/characterization/README.md), gaps).
- **Generator cleanup** (#277): recheck once the fan-out PR resolves, since it
  edits the same file.

## Later

- **Spec ratification (an operator step), then T1 items 5 and 8.**
- **Standalone bitcell Monte Carlo, T1 item 6** (#68). Use the write-margin
  cost pilot (#230) to choose the campaign budget. Measure read SNM, hold SNM
  and write margin on the standalone bitcell with a recorded seed, sample
  count, negative control and `klt yield` reports.
- **Liberty at all 45 corners, CDL and Verilog views.** Question first: can the
  klt Liberty flow emit more than one corner per run, and characterize a
  sequential macro
  ([`spec/views-and-liberty-corners-decision.md`](spec/views-and-liberty-corners-decision.md))?
  A gap is filed on klayout-tools, not worked around here.
- **Fix the macro's PDK-native DRC findings** (#395). The bitcell and the 2x2
  tile are clean under the PDK's own decks since #395 (the bitcell's `pSD.i`,
  [`spec/psd-enclosure-decision.md`](spec/psd-enclosure-decision.md)); the
  macro's metal endcap, metal area, `Act.d` and off-grid findings remain, with
  the fix direction and its two open blockers in
  [`layout/README.md`](layout/README.md#pdk-native-drc-issues-388-395).
- **Signoff envelope and table tools.** When there is a multi-record corner
  sweep to render, re-import the scripts from `gf180-sram` and adapt them to
  `sim/<block>/records`. [Signoff tooling decision](spec/signoff-tooling-decision.md)
- **The remaining ladder rungs** in [`README.md`](README.md): abstract and
  Liberty views generated and checked, shuttle seat, measured silicon.

## Blocked and waiting

| Item | Blocker |
|---|---|
| PR #354 (#107) | `loom:operator` hold; red generator tests at its head |
| PR #355 (#345) | `loom:operator` hold; merge conflict; a stale dirty worktree of its branch (PR comment, 2026-12-19) |
| PR #364 (#359) | batch run on the paired loaded column, using the pinned PDK |
| #230 | batch run of the standalone bitcell cost pilot, using the pinned PDK |
| PR #130 (#126) | operator re-rule of the 2026-11-06 item 9 ruling |
| #108, #95, #88 | #107 |
| #30 | #108 |
| #31, macro post-layout, wire-RC | #30 |
| #68 | #230 (standalone bitcell campaign budget) |
| T1 items 5 and 8 | spec ratification by the operator |

#150 is an auto-maintained digest, not a work item.

## Not planned

- Wrapping or copying the shipped `sg13g2_sram` macro or its `BITKIT_*` cells;
  it is the comparison point only ([`README.md`](README.md)).
- BIST and the foundry macro's pin interface (`spec/sram.md`, Ports).
- Reimplementing a free SRAM generator; a parameterized generator and a 1RW1R
  port are stretch rows, after the fixed instance is DRC/LVS clean.
- A numeric area, clock-pulse or power pass threshold: recorded only
  (`spec/area-pulse-power-decision.md`).

## Open direction questions

1. The two-key review (#37) is closed and `spec/sram.md` is still Proposed. Which outstanding measurements, if any, does the operator need before ruling on ratification? Open work includes EE finding #68 on standalone bitcell margins, #359 on paired loaded-column writes, and the pulse and power measurements tracked in #345.
2. PR #130 stays `loom:blocked` on the 2026-11-06 ruling that item 9 could not be regenerated under the 0.8.0 pin; at 0.9.2 `attest/mint.sh 9` is a refresh. Is the block lifted so the per-bit `WEN[31:0]` netlist can be rebased and reviewed?
3. The Monte Carlo records for #230 and PR #364 need a submitter with batch-fleet access, which the workers that picked them up did not have. Where should those runs be launched?
4. The README's maturity ladder ends at "shuttle seat" and "measured silicon", and nothing else in the repository plans for either. Is a tapeout in scope for this macro after T1, or is T1 the end state?
5. Tracker #3 is `loom:triage` with a checklist that predates the signoff record. Should it be rewritten from the signoff record, or closed in favour of the record and this file?
