# Work Log

Chronological record of merged PRs and closed issues, maintained by the Guide
triage agent. Newest first.

## Archives

- [2026-10](work_log/WORK_LOG_2026-10.md)

## Entries

### 2026-12-22

- **PR #382**: chore(loom): resync installed Loom to v0.20.165
- **PR #379**: feat(sim/array): phase the word readback campaign behind a pilot
- **PR #380**: chore(loom): resync installed Loom to v0.20.164
- **PR #377**: feat(sim/array): add full-word macro readback bench generator

### 2026-12-21

- **PR #376**: fix: mint item 2 at the signoff pin instead of refusing it
- **PR #371**: docs: refresh the roadmap to 2026-12-21
- **Issue #375** (closed): Remove attest/mint.sh's item 2 refusal: the 0.9.2 pin mints item 2, and the recipe it prints pins 0.9.1

### 2026-12-17

- **PR #367**: Bump Repo Skills 0.26.1 -> 0.29.20

### 2026-12-16

- **PR #366**: chore(loom): resync installed Loom to v0.20.144
- **PR #365**: chore(loom): resync installed Loom to v0.20.136

### 2026-12-13

- **PR #357**: chore(loom): resync installed Loom to v0.20.125
- **PR #81**: docs(spec): pin the write-margin definition in a decision record
- **PR #363**: feat(sim): generate SRAM characterization table by measurement scope
- **PR #360**: feat(sim/array): add deterministic PVT write signoff evidence
- **Issue #361** (closed): T1 item 8 — separate measured bitcell margins from macro-level requirements
- **Issue #71** (closed): spec: write-margin definition under-specified
- **Issue #358** (closed): Collect deterministic SRAM write signoff evidence across PVT

### 2026-12-08

- **PR #353**: fix(design): resolve xschem's devices/ library from XSCHEM_SHAREDIR in xschemrc
- **PR #351**: feat(sim/array): driven-column write-margin Monte Carlo, both polarities on one draw
- **PR #350**: chore(loom): resync installed Loom to v0.20.112
- **PR #348**: fix(sim/array): fail an access corner on a non-finite voltage
- **Issue #352** (closed): design/netlist.sh --check is unrunnable on the dispatch workers: xschem cannot resolve lab_pin
- **Issue #349** (closed): Measure driven-column write margin for both polarities on the same Monte Carlo draw
- **Issue #329** (closed): characterize: dynamic and leakage power of the 256x32 macro
- **Issue #347** (closed): sim: access reducer grades a corner as passing on a non-finite (+inf) voltage

### 2026-12-07

- **PR #80**: docs: add decision record for area, min-clock-pulse, power and retention spec rows
- **PR #343**: chore(loom): resync installed Loom to v0.20.108
- **PR #342**: chore(loom): resync installed Loom to v0.20.103
- **PR #340**: fix: drop the stale klt CI-pin literal from the item-9 inventory
- **PR #341**: refactor: drop ci.yml's duplicate KLT_VERSION and its mismatch check
- **PR #336**: chore(loom): resync installed Loom to v0.20.101
- **Issue #74** (closed): spec: no area target, min-clock-pulse, power or retention rows
- **Issue #344** (closed): spec: write-margin record's netlist-closure table reads as a design change after a comments-only bench edit
- **Issue #332** (closed): Drop the klt pin copy from the item-9 inventory: a seventh synced site the 0.9.2 bump missed
- **Issue #330** (closed): Drop duplicate KLT_VERSION in ci.yml and its mismatch check
- **PR #338**: refactor: route both write verdicts through one flip_within pulse-window rule
- **PR #335**: fix: route the negative-control netlist rewrites through one weaken helper
- **Issue #337** (closed): Share the write-verdict pulse-window rule: #325 and #327 fixed the same defect in two copies
- **Issue #72** (closed): spec: internal inconsistencies in sram.md text
- **Issue #37** (closed): Post-hoc two-key ratification review of spec/sram.md as merged in #7
- **Issue #334** (closed): Route the four inline negative-control netlist rewrites through `weaken`: the shell copies' matched-nothing guards cannot fire
- **Issue #327** (closed): Column write check decides `flipped_within_1ns_pulse` from a rounded delay with no lower bound
- **Issue #325** (closed): Array write verdict accepts a crossing before wordline assertion
- **Issue #322** (closed): Consolidate macro supply-spec freshness checks and preserve local edits
- **Issue #320** (closed): Read the macro CI klayout-tools install version from the signoff helper

### 2026-12-06

- **PR #77**: docs(spec): record two-key review outcome for sram.md
- **PR #331**: fix: gate column write flips on the unrounded half-open pulse window
- **PR #328**: fix: gate array write flips on the unrounded half-open pulse window
- **PR #78**: docs: make spec/sram.md internally consistent on corners, signoff, open items, typical point
- **PR #84**: sim: record bitcell write flip time and 0.5/1/2 ns pulse sweep
- **Issue #69** (closed): spec: confirm the 1 ns write-pulse window
- **PR #64**: refactor: share SPICE post-processor helpers in sim/lib/common/post_common.py
- **Issue #56** (closed): Consolidate duplicated helpers across sim/*_post.py into one shared module
- **PR #209**: build: re-vendor build-osdi.sh and read OpenVAF tag via --print-pins
- **Issue #208** (closed): Re-vendor build-osdi.sh at the new owner hash and read pins from --print-pins
- **PR #323**: fix: make supply-spec freshness checks read-only and byte-exact
- **PR #321**: fix: read the macro CI klayout-tools pin from the signoff helper

### 2026-12-05

- **PR #317**: chore(loom): resync installed Loom to v0.20.92
- **PR #315**: chore(loom): resync installed Loom to v0.20.87

### 2026-12-04

- **PR #314**: refactor: centralize klt signoff-pin reader in scripts/klt_pin.sh
- **Issue #313** (closed): Single helper for the klt signoff-pin read copied in six scripts
- **PR #308**: chore(loom): resync installed Loom to v0.20.84

### 2026-12-03

- **PR #307**: fix: build each array-check word list once and render the record from it
- **Issue #306** (closed): Build the array-check command once so the recorded tolerance matches the run

### 2026-12-02

- **Issue #296** (closed): Remove dangling worktree:return npm script from package.json
- **PR #298**: fix: remove dangling worktree:return script from package.json
- **Issue #256** (closed): chore: resync Loom installed surfaces — pick up deterministic *(held)* WORK_PLAN suffix (follow-up from #245)
- **Issue #242** (closed): Judge docs-only fast path is unreachable: its WORK_LOG check reads a nonexistent `gh pr view --json baseRepository` field
- **PR #292**: fix: remove the no-op npm lint script
- **Issue #290** (closed): Remove the npm lint placeholder that always reports success
- **PR #288**: fix: replace placeholder check:all script with npm test
- **Issue #287** (closed): Run the repository test suite from npm run check:all

### 2026-12-01

- **PR #281**: refactor: collapse test_macro.py netlist-extraction wrappers into one _probe_nets helper
- **Issue #276** (closed): Remove duplicated helpers and unreachable routing scaffolding in layout/sram_256x32
- **PR #280**: fix: report a drifted derived-clip label as FAIL in generate-array-check --check
- **Issue #279** (closed): generate-array-check.sh --check: report a drifted derived-clip provenance label as FAIL, not a traceback
- **PR #278**: refactor: unify the two embedded Python blocks in generate-array-check.sh
- **Issue #274** (closed): Unify the two embedded Python blocks in layout/reports/generate-array-check.sh

### 2026-11-30

- **PR #272**: chore(loom): resync installed Loom to v0.20.59

### 2026-11-29

- **PR #270**: chore: resync installed Loom surfaces

### 2026-11-24

- **PR #265**: docs: sync ROADMAP item 3 DRC rule count to 43
- **Issue #262** (closed): ROADMAP.md item-3 rule count will go stale again when PR #259 merges (48 -> 43), and nothing owns the re-sync
- **PR #259**: layout: mint drc-macro.json at the released 0.9.2 pin via a generator
- **Issue #251** (closed): Macro DRC evidence of record is minted against an unreleased deck, and four pSD rules moved into the coverage-gap list
- **PR #261**: docs: correct DRC rules-checked count in ROADMAP item 3 to 48
- **Issue #260** (closed): ROADMAP.md item-3 rule count is stale against drc-macro.json (says 42, record says 43)
- **PR #258**: layout: remove superseded generate-macro-blbm.sh report script
- **Issue #255** (closed): Remove generate-macro-blbm.sh: superseded record script that would overwrite its own evidence
- **Issue #245** (closed): WORK_PLAN.md *(held)* markers are not reproducible from the checked-in Guide generator
- **PR #254**: fix: skip # comment lines in both python TABLE parsers like the bash arm
- **Issue #253** (closed): generate-array-check.sh: the TABLE python parsers crash on a comment line the bash parser tolerates
- **PR #252**: fix: verify recorded array-check commands and by_layer residuals in --check
- **Issue #249** (closed): generate-array-check.sh --check does not verify the record's documented invocation args or summary against the live run
- **PR #248**: fold verify.sh array-check re-runs into generate-array-check.sh --check
- **Issue #247** (closed): Consolidate duplicated klt array-check runs between layout/verify.sh and generate-array-check.sh
- **PR #246**: feat: route periphery supply D/S pads to their assigned supply rails
- **Issue #231** (closed): Route isolated periphery source and drain pads to their supply rails

### 2026-11-23

- **PR #236**: layout: add macro supply spec, as-built klt erc report and negative controls
- **Issue #229** (closed): T1 item 11, pre-work: commit the klt erc supply spec, as-built ERC report and negative controls for the macro (split from #31)
- **PR #240**: fix: grade nonpositive write margins fail and pin verify.sh step 11 to the record's klt pin
- **Issue #234** (closed): measure_pex.py grades a zero write margin as pass; verify.sh step 11 hardcodes the klt pin

### 2026-11-22

- **PR #232**: feat: measure bitcell post-layout margins with klt pex (T1 item 7, bitcell half)
- **Issue #228** (closed): T1 item 7, first increment: klt pex on the LVS-matched 6T bitcell (schematic-vs-extracted read SNM, hold SNM and write margin)

### 2026-11-21

- **PR #235**: feat(sim): add a batch pilot for write-margin search costs

### 2026-11-20

- **PR #226**: layout: skip the discarded maze setup in route_leaf's pad-only pass
- **PR #225**: test: share the reference macro build across GDS checks
- **Issue #224** (closed): Skip discarded maze setup in the column-path pad pass
- **Issue #223** (closed): Reuse the session macro build in the GDS byte checks

### 2026-11-19

- **PR #220**: docs: record the item 9 roadmap block as discharged at the 0.9.2 pin
- **PR #218**: docs: align three live signoff-pin cross-references with committed provenance
- **PR #216**: docs: align layout/ signoff-pin prose with the 0.9.2 pin; drop mint.sh pin-sync line numbers for a grep
- **PR #215**: docs: pin README.md out of Guide docs maintenance; document item-10 re-sign policy
- **PR #214**: fix: decide mint --skip-local-only from inventory content, not text
- **Issue #219** (closed): Reassess the roadmap’s item 9 blocker against the 0.9.2 refresh and the three held PRs
- **Issue #217** (closed): Three live 0.8.0 signoff-pin cross-references remain outside #212's three-file scope
- **Issue #212** (closed): Pin bump to 0.9.2 left stale 0.8.0 signoff-pin prose in layout/ and stale line numbers in mint.sh's pin_sync_set()
- **Issue #211** (closed): attest/mint.sh gates --skip-local-only on a textual grep of inventory JSON formatting
- **Issue #152** (closed): Pin README.md in Guide docs maintenance and document the item-10 re-sign procedure
- **PR #178**: chore: bump the signoff klayout-tools pin to 0.9.2 and refresh the attestation evidence
- **Issue #172** (closed): Bump CI's KLT_VERSION pin from 0.8.0 to 0.9.2 so attestation envelopes can be regenerated without a fleet submit

### 2026-11-18

- **PR #204**: ci: add merge_group trigger to the required-check workflows
- **Issue #203** (closed): Merge queue: add the merge_group trigger to the required-check workflow(s)

### 2026-11-17

- **PR #200**: chore: remove superseded generate-macro-decoder.sh, repoint README at the blbm script
- **Issue #199** (closed): Remove generate-macro-decoder.sh: superseded by generate-macro-blbm.sh, and README points at it
- **PR #197**: chore(loom): resync installed Loom to v0.19.1306
- **PR #196**: docs: explain klayout_version_mismatch on drc-macro.json in layout README
- **Issue #195** (closed): drc-macro.json is the first record minted with klayout_version_mismatch: true (host klayout 0.30.13 vs klt expecting 0.30.12)
- **PR #194**: layout: join the column_mux BLBM net, the last undrawn leaf-cell net
- **Issue #159** (closed): layout: join the column_mux BLBM net, the one undrawn leaf-cell net

### 2026-11-16

- **PR #189**: chore(loom): resync installed Loom to v0.19.1302

### 2026-11-15

- **PR #185**: test: pin obstacle clear-side probes to the 0.22 margin boundary
- **Issue #184** (closed): Obstacle margin assertions pin clear/clear3 to (0.21, 0.23], not exactly 0.22
- **PR #183**: test: pin obstacle M2/M3 spacing margins with boundary assertions
- **PR #180**: fix: scope new_record's cleanup trap to the caller's declared scratch requests
- **PR #179**: fix: reject an aimed MazeRouter.connect whose goal set is not the singleton toward
- **Issue #182** (closed): attest/mint.sh refuses to re-mint items 1/9; its blocker lifted in klayout-tools 0.9.2
- **Issue #176** (closed): test_obstacle_clear3_and_cross_layer_independence does not pin clear3's M3.b spacing margin
- **Issue #173** (closed): MazeRouter.connect: guard that `toward` is consistent with `goals`
- **Issue #171** (closed): new_record's cleanup trap uses a directory-wide .*.json glob, so two run scripts sharing a sim/ directory can delete each other's in-flight scratch request
- **PR #170**: layout: remove 6 dead rule constants from the layout generators
- **PR #175**: docs: align README status, maturity ladder and repro steps with the signoff record
- **PR #174**: refactor: extract the rails obstacle model and unify the tie-to-lane search
- **Issue #167** (closed): Remove 6 dead rule constants from the layout generators: 3 restate a value a live constant's comment already carries
- **Issue #161** (closed): docs: README status says no layout exists; bring it in line with the signoff record
- **Issue #163** (closed): Gen.rails is 222 lines of closure scope: tie-to-lane search written twice, tie_maze takes 16 parameters to borrow it
- **PR #162**: refactor(router): one maze search for both of route_net's modes
- **PR #158**: docs: roadmap as of 2026-11-13
- **Issue #154** (closed): Unify MazeRouter.connect and connect_to: ~30 lines of the search loop are duplicated verbatim

### 2026-11-14

- **PR #169**: docs: state WORK_PLAN.md snapshot semantics in header prose
- **PR #168**: feat(attest): add pinned mint script for item 10 attestation envelope
- **PR #166**: test(layout): record klt array-check on the macro array and assert it in verify.sh
- **PR #164**: refactor(sim): fold duplicated run-script scaffolding into harness/common
- **Issue #160** (closed): layout: run klt array-check on the macro and commit the report
- **Issue #157** (closed): Consolidate the duplicated setup, record-dir and batch-submit scaffolding across sim/*/run_*.sh
- **Issue #156** (closed): WORK_PLAN.md header calls a stale snapshot "current" label state (the generator is measured correct)
- **Issue #155** (closed): Add a pinned mint script for the attest/ attestation envelopes
- **Issue #153** (closed): CI: a README.md edit breaks the item-10 attestation, so the docs lane deadlocks
- **Issue #105** (closed): layout: route decoder cell internals

### 2026-11-12

- **PR #148**: Bump Repo Skills 0.25.10 -> 0.26.1

### 2026-11-07

- **PR #143**: Bump Repo Skills 0.25.1 -> 0.25.10

### 2026-11-06

- **PR #141**: ci: run layout generator tests in CI
- **PR #139**: chore: remove superseded per-stage macro-record scripts
- **Issue #140** (closed): Run the layout generator tests (test_bitcell.py, test_macro.py) in CI
- **Issue #117** (closed): Remove superseded macro-record scripts generate-macro-routed.sh and generate-macro-rails.sh
- **Issue #102** (closed): Re-plan supply-rail routing around the wordline fan-out gap (PR #99 vs #94/#97)

### 2026-11-05

- **PR #136**: docs: remove column INVENTORY.md duplicated by attest/item1.json
- **Issue #135** (closed): Remove design/column/INVENTORY.md: merged into attest/item1.json by #24

### 2026-11-04

- **PR #82**: docs(spec): propose physical organization and wire-RC check
- **Issue #70** (closed): spec: no wire-RC check or physical organization
- **PR #85**: docs: propose access-time pass threshold relative to the shipped comp
- **Issue #73** (closed): spec: no access-time target value

### 2026-11-01

- **PR #128**: docs: move Views row to Re-derived in porting plan
- **Issue #89** (closed): spec/porting-plan.md: Deliverables row still says inherited after views decision
- **PR #79**: docs: record Verilog/CDL as target views and Liberty at all 45 corners
- **Issue #75** (closed): spec: Verilog and CDL views are only stretch; Liberty corner count unspecified
- **PR #123**: Bump Repo Skills 0.24.7 -> 0.25.1

### 2026-10-31

- **PR #121**: feat: route the decoder nets on main's router, one HIER_ROUTED for eight cells
- **Issue #119** (closed): Rebase decoder-net routing (PR #116) onto main's leaf-cell router

### 2026-10-30

- **PR #115**: feat: route latch and control nets between leaf cells
- **Issue #106** (closed): layout: route latch and control block internals
- **PR #112**: feat: net-aware Metal2/Metal3 router and leaf-cell signal nets with flat-net resolution
- **Issue #104** (closed): layout: signal router core, flat-net resolution and leaf-cell nets
- **PR #110**: chore: remove generate-macro.sh, which always refuses to run
- **Issue #100** (closed): Remove layout/reports/generate-macro.sh: always refuses to run
- **PR #99**: feat: wire periphery ties and bitcell risers to VDD/VSS rails
- **Issue #92** (closed): layout: macro supply rails and tie-to-rail connection
- **PR #91**: fix: clear macro NWell spacing and add full-array DRC evidence for item 3
- **Issue #29** (closed): T1 item 3 (DRC clean): klt drc on the full macro with coverage disclosed
- **PR #97**: feat: route macro wordlines and bit lines between array and periphery
- **Issue #94** (closed): layout: macro array-to-column-path and wordline routing
- **PR #96**: feat: add per-device body ties to the macro periphery
- **Issue #93** (closed): layout: macro supply rails and tie-to-rail connection
- **PR #83**: docs: verify SRAM comp row against primary Liberty/LEF/datasheet
- **Issue #76** (closed): spec: verify comp data against primary Liberty/LEF
- **PR #87**: feat: add SG13G2 macro layout generator, GDS, LEF and item 2 attestation
- **Issue #28** (closed): T1 item 2 (layout): 256x32 macro layout generator, GDS and LEF
- **PR #86**: feat: add SG13G2 6T bitcell generator with 2x2 tile and DRC/LVS evidence
- **Issue #27** (closed): T1 item 2 (layout): generated 6T bitcell layout with cell-level DRC/LVS pre-check

### 2026-10-28

- **PR #65**: refactor: share one run_klt helper across the sim run scripts
- **Issue #61** (closed): Consolidate duplicated run_klt helper across sim/*/run_*.sh (3 diverging copies)
- **PR #63**: docs: link gf180-sram issue for parents[2] default-root finding
- **Issue #62** (closed): Follow-on from PR #59: file the common/ layout parents[2] finding on gf180-sram
- **PR #60**: chore: drop unused vendored env_provenance.py and record departure
- **Issue #33** (closed): Remove env_provenance.py: dead vendored gf180 helper with no callers
- **PR #59**: chore: remove unrunnable vendored sign-off tooling and record the departure
- **Issue #36** (closed): Remove mint_sim_envelope.py and render_signoff_table.py: unrunnable vendored gf180 sign-off tooling (~660 LOC)
- **PR #58**: chore: drop vendored design-evidence-tiers.md, use klt-bundled copy
- **Issue #41** (closed): Remove vendored design-evidence-tiers.md: klt 0.8.0 bundles it (~1055 LOC)
- **PR #55**: feat: add array-level benches, testbench inventory and item 9 attestation
- **Issue #26** (closed): T1 item 9 (testbenches shipped): array read/write and access-time benches, inventory and --attest 9
- **PR #53**: feat: decoder, control, latch and macro-top schematics with item 1 attestation
- **Issue #24** (closed): T1 item 1 (design sources): row decoder, control timing and 256x32 macro top netlist + attest 1
- **PR #51**: feat: record write-driver width sweep and justify driver sizing
- **Issue #23** (closed): T1 item 1 (design sources): column path schematics (precharge, column mux, sense amp, write driver)
- **PR #49**: feat: batch-set write-driver width sweep and sizing summary for the column
- **PR #47**: fix: define each column subckt once by including only column.spice in the benches
- **Issue #46** (closed): Remove duplicated sub-block subckt definitions in the column deck (benches include them twice)

### 2026-10-27

- **PR #45**: chore: alias check:ci to npm test to remove drifted duplicate chain
- **PR #44**: feat: per-pair precharge enables keep the unselected bit-line pair precharged
- **PR #42**: feat: record nominal column bench on the batch fleet; fix netlist cwd and comment wrapping
- **PR #40**: docs: install two-key ratification keys and open post-hoc review record
- **Issue #43** (closed): Column bench: unselected-mux bit lines collapse to ~0.07 V while WL is high (needs per-pair precharge enable)
- **Issue #38** (closed): Collapse package.json check:ci into 'npm test': hand-copied chain already drifted
- **PR #34**: feat: column path schematics, derived netlists and nominal bench (bench not yet run)
- **PR #32**: docs: README spec table, reproduction steps and item 10 attestation (klt 0.8.0)
- **Issue #25** (closed): T1 item 10 (repo hygiene): README reproduction steps and spec table, klt signoff --attest 10

### 2026-10-23

- **PR #21**: feat: 6T bitcell reference cell with hold/read SNM and write margin over 45 corners
- **Issue #18** (closed): design+sim: SG13G2 6T bitcell schematic and hold/read SNM + 1 ns write-margin bench (typical corner, then the 45-corner grid)
- **PR #6**: chore: vendor gf180-sram PDK-free harness via reuse.lock.json and test it in CI
- **PR #19**: ci: add klt signoff manifest and byte-compare workflow
- **Issue #4** (closed): Port of gf180-sram: take the PDK-independent sim harness and CI checkers by pinned reference (reuse.lock.json)
- **Issue #17** (closed): T1 item 10: commit a klt signoff block manifest, vendored checklist and a signoff CI job as the verdict of record

