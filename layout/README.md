# layout

Bitcell layout for the SG13G2 6T SRAM (issue #27) and the macro layout generator
(issue #28), both T1 checklist item 2. Macro DRC (#29) and [macro LVS](#macro-lvs-issue-30-t1-item-4) (#30) are in the sections below, as is [power delivery](#power-delivery-t1-item-11-issue-31) (#31).

## Entry points

| What | Command |
|---|---|
| Regenerate the bitcell and the 2x2 tile | `uv run --with klayout python3 layout/bitcell/generate.py` |
| Tests and GDS byte check (read-only for the bitcell streams), then DRC / extract / LVS | `./layout/verify.sh` |
| Re-mint the evidence reports | `./layout/reports/generate.sh` |
| Re-run the full-macro LVS with its negative controls and device census (~10 min) | `./layout/reports/generate-lvs-macro.sh` |
| Generator tests (CI runs these: `layout-tests` in `ci.yml`; the slow macro tests in `layout-macro-tests.yml`, on `main` and PRs touching the macro) | `cd layout/bitcell && uv run --with pytest --with klayout pytest test_bitcell.py` |
| Regenerate the pin-routed candidate GDS and socket (`layout/sram_256x32/pin-routed-native/`) | `uv run --with klayout==0.30.12 python3 layout/sram_256x32/generate.py` |
| Mint the pin-routed candidate views, socket check, LEF, point-to-net extraction, DRC and ERC evidence and `macro-record-signals-native.json` | `./layout/reports/generate-macro-signals.sh` |
| Regenerate the signoff GDS in scratch space and print its digest for item 2 | `./layout/reports/generate-macro-bitcell-psd.sh --gds-hash` |
| Re-mint the #395 signoff GDS, socket, LEF, DRC, ERC and `macro-record-bitcell-psd.json` (~15 min) | `./layout/reports/generate-macro-bitcell-psd.sh` |
| Run both native decks on the committed bitcell, tile and pin-routed macro (requires standalone KLayout ≥ 0.29.11 and `PDK_ROOT`) | `OUT_PREFIX="$(mktemp -d)/drc-native" ./layout/reports/generate-drc-native.sh` |
| Check `macro.lef` against `macro.gds` (frame, drawn ports, supply ports open from above; seconds, no klt or PDK) | `cd layout/sram_256x32 && uv run --with pytest --with klayout pytest -q test_lef_frame.py` |
| Regenerate the macro supply spec (`macro.supply.json`, from the generator constants) | `uv run --with klayout python3 layout/sram_256x32/supply_spec.py` |
| Check the macro supply spec is current (read-only; what `verify.sh` step 12 and the ERC mint run first) | `uv run --with klayout python3 layout/sram_256x32/supply_spec.py --check` |
| Re-mint the as-built macro ERC report (`erc-macro.json`, pinned klt 0.9.2, ~20 s) | `./layout/reports/generate-erc-macro.sh` |

`layout/reports/generate-macro.sh` minted the unrouted macro's `macro-record.json` (#28) and `macro-record-taps.json`, and was removed once it could only refuse to overwrite them. Both records still name it as `record_command`; recover the script with `git show cbf61db:layout/reports/generate-macro.sh`.

The same rule removed the per-stage scripts whose records no longer match the committed GDS/LEF/socket (each ran `generate.py`, rebuilding the current layout, then wrote an older-stage record). The records stay as append-only evidence and still name them as `record_command`; recover a script with `git show <commit>:layout/reports/<name>`:

- `generate-macro-routed.sh`: `git show edf86e5:layout/reports/generate-macro-routed.sh`
- `generate-macro-rails.sh`: `git show 235e7a3:layout/reports/generate-macro-rails.sh`
- `generate-macro-leafnets.sh`: `git show bb986a3:layout/reports/generate-macro-leafnets.sh`
- `generate-macro-latchnets.sh`: `git show a1d6291:layout/reports/generate-macro-latchnets.sh`
- `generate-macro-decoder.sh`: `git show 50289f1:layout/reports/generate-macro-decoder.sh` (superseded by `generate-macro-blbm.sh`; its #105 record stays as evidence of that older layout)
- `generate-macro-blbm.sh`: `git show 58a3959:layout/reports/generate-macro-blbm.sh` (superseded by `generate-macro-supply-terminals.sh`; its #159 record stays as evidence of that older layout)
- `generate-macro-supply-terminals.sh`: `git show 54ef18f:layout/reports/generate-macro-supply-terminals.sh` (superseded by `generate-macro-lef-frame.sh`, #391; its #231 record stays as evidence of that older layout)
- `generate-macro-lef-frame.sh`: `git show c85d35e:layout/reports/generate-macro-lef-frame.sh` (superseded by `generate-macro-bitcell-psd.sh`, #395; its #391 record `macro-record-lef-frame.json` stays as evidence of that older layout)
- `generate-macro-fanout.sh`: `git show 9f17662:layout/reports/generate-macro-fanout.sh` (superseded by `generate-macro-joins.sh`, #401; its #107 record, reports and `fanout/` views stay as evidence of that layout)
- `generate-macro-joins.sh`: `git show 8a1451d:layout/reports/generate-macro-joins.sh` (superseded by `generate-macro-signals.sh`, #108; `macro-record-joins.json`, `drc-` / `erc-macro-joins.json` and the `joins/` views stay as evidence of that layout)

The bitcell and the 2x2 tile are also clean under the PDK's own KLayout decks since #395 ([PDK-native DRC](#pdk-native-drc-issues-388-395)); the bitcell's `pSD.i` finding was fixed by enlarging pSD, not by drawing `SRAM.drawing` ([decision record](../spec/psd-enclosure-decision.md)).

The #107 candidate uses that bitcell and has its views under `layout/sram_256x32/fanout/`; #401 joined every
split device terminal (views under `layout/sram_256x32/joins/`, record `layout/reports/macro-record-joins.json`).
The #108 view is under `layout/sram_256x32/pin-routed/`. The current generator builds on its
point-to-net pin routing and writes the #395 native DRC candidate to `layout/sram_256x32/pin-routed-native/`.
The verification script also checks the archived views against their records.
See the [pin routing history](#pin-routed-candidate-issue-108).

Friction filed: 2AMLogic/klayout-tools#4605 (`.include` path with a hyphen truncated in `klt lvs`; the tile reference is inlined as a workaround).

Committed outputs: `layout/bitcell/sg13g2_sram_bitcell_6t.gds` (cell
`sg13g2_sram_bitcell_6t`) and `layout/bitcell/sg13g2_sram_bitcell_tile2x2.gds`
(2x2 mirror-abutment tile). GDS sha256s, the generator command, the deck
content hash and the area record are in `layout/reports/bitcell-record.json`
(re-minted for the #395 bitcell; `generate.sh` runs at the signoff pin since #395).

## What the cell is

Drawn from `design/bitcell/bitcell.spice`: four `sg13_lv_nmos` W = 0.30 µm /
L = 0.13 µm (pull-downs and access), two `sg13_lv_pmos` W = 0.15 µm /
L = 0.13 µm. Every geometry value is a named constant in `generate.py` citing
the SG13G2 rule it derives from; none is copied from the `gf180-sram` origin
or from the foundry `BITKIT_*` cells (`spec/bitcell-decision.md` item 6).
Layers: Activ, GatPoly, Cont, Metal1, pSD, NWell. No Metal2 and no
`SRAM.drawing`.

**Tie decision: ties are in-cell.** A full-width p-substrate tie (VSS) and
n-well tie (VDD) sit inside the cell, each inset 0.105 µm from its edge, with
the VSS/VDD Metal1 risers running to the edge. Mirror copies merge the risers
and the tie strips, so supplies are continuous along a row and a column
without a separate tap cell. The extraction and LVS netlist therefore need no
tap ports (the reference `bitcell.spice` is matched as it stands). The cost is
height; the shipped array uses an external `BITKIT_TAP` instead.

NWell and pSD extend past the pitch box (by their enclosure of the edge tie
strips) and overlap in mirrored neighbours. The pitch box is the `prBoundary`
(189/4) rectangle; `klt stats` on the whole stream reports the larger bounding
box. Area is quoted from the pitch box.

## Results (klt 0.9.2 at the signoff pin, released deck `sg13g2` v0.9.2, hash `sha256:cf6dfead…`)

| Check | Cell | 2x2 tile | Report |
|---|---|---|---|
| `klt drc --deck sg13g2` | clean, 0 violations | clean, 0 violations | `drc-bitcell.json`, `drc-tile2x2.json` |
| `klt extract` | 6 devices (4 nfet W 0.30 / 2 pfet W 0.15, all L 0.13), 7 pins | 24 devices | `extract-bitcell.json` |
| `klt lvs` vs `bitcell.spice` | match, 0 mismatches | match vs four `bitcell` instances (reference flattened, disclosed `topology.flattened` warning) | `lvs-bitcell.json`, `lvs-tile2x2.json` |

**Area**: 2.870 × 3.605 µm = 10.346 µm², **2.96×** the 3.50 µm² reference
(`BITKIT_CELL_SUB`, 1.76 × 1.99 µm). Recorded, not a requirement; the cell is
drawn to ordinary rules with margin, with in-cell ties and single-layer
Metal1 cross-coupling, and is not density-optimised.

### Coverage gaps (what "clean" does not mean)

- The curated deck declares 63 rules (23 apply to the bitcell's layers). It carries no GatPoly
  end-cap (Gat.c), no Cont-on-GatPoly to Activ (Cnt.e), no Cont-to-gate (Cnt.f), no pSD
  enclosure or spacing to n+ Activ (pSD.c/d/e), and no Activ area rule, and none of the
  endcap (`*.c1`), metal area (`M*.d`) or off-grid rules (#395). Those are met by
  construction from the PDK's `sg13g2_tech_default.json` and `sg13g2_maximal.drc` values but are
  **not checked by the curated deck** (`verify.sh` checks the hash-bound native reports).
- Both native KLayout decks are replayable. Their results for the archived and current macros are in [PDK-native DRC](#pdk-native-drc-issues-388-395).
- Layers 5/1 (GatPoly label), 8/25 (Metal1 text) and 189/4 (prBoundary) carry
  no rules. NW.b1 (net-aware well spacing) is reported unchecked by the engine.
- Unmodeled by the deck: LU.a, LU.c, LU.c1, LU.d, LU.d1, Pad.* (listed in the
  record).
- The DRC and LVS above say nothing about SRAM-specific behaviour (read
  stability, write margin); the cell is only checked for rule and netlist
  correctness. Q/QB labels are used in the single-cell run; the tile leaves
  them anonymous.

## PDK-native DRC (issues #388, #395)

The [repaired pin-routed macro](sram_256x32/pin-routed-native/macro.gds) passes both
unmodified PDK v0.3.0 entry decks. Its GDS SHA-256 is
`443c8066acf041870d900a95660901baa4aed47214895216b995b29189ffc208`.

| Pin-routed macro | Main (590 categories) | Maximal (272 categories) |
|---|---:|---:|
| #108, GDS `0d1a9a2e…` | 0 | 12,857 |
| #395, GDS `443c8066…` | [0](reports/drc-native-pin-routed-main-macro.json) | [0](reports/drc-native-pin-routed-maximal-macro.json) |

Both reports confirm full category coverage with no skipped rules. The bitcell and 2×2
tile also pass both decks. Moving one diffusion contact in the bitcell triggers `Cnt.f`
once in the [negative control](reports/drc-native-pin-routed-maximal-negctl.json).
The #388 and PR #400 records below identify the earlier signoff stream.

The outline changed from 417.880 × 756.735 µm to 509.500 × 742.350 µm.
The row decoder now places the wordline-driver bank beside the two predecoders on the
same row. The new macro area is 378,227.3 µm², an increase of 62,002.9 µm² (19.61%).

At the signoff tool pin, [curated DRC](reports/drc-macro-signals-native.json) and
[ERC](reports/erc-macro-signals-native.json) report zero findings and ERC finds one island
per supply. The [extraction record](reports/macro-record-signals-native.json) connects all
76 signal pins and both supply pins, checks 84 inter-block nets and 320 array-interface
nets, and counts 51,948 MOS devices. The socket and LEF expose scalar `WEN`.

The repaired periphery keeps 0.30 µm of pSD beyond each PMOS gate and uses 0.30 × 0.41 µm
body-tie active regions. The router reserves the directional Via2 endcaps on both Metal2
and Metal3. It uses 0.34 × 0.43 µm Metal2 terminal pads and 0.38 µm square stacked rail
landings to meet minimum area. The decoder joins existing child-port metal on either
layer. Latch rail heights follow the body-tie rows, and adjacent wordline lanes carry
independent tracks so their endcaps clear one another.

The PDK v0.3.0 rules are split between two entry files under
`$PDK_ROOT/ihp-sg13g2/libs.tech/klayout/tech/drc/`, so both were run:
`ihp-sg13g2.drc` (**main**, sha256 `0620b737…`, 590 rule categories) and
`rule_decks/sg13g2_maximal.drc` (**maximal**, sha256 `95166123…`, 272 categories). Only the
maximal deck carries the endcap, area, `Act.d` and `pSD.i` rules; only the main deck carries the
off-grid rule.

With `PDK_ROOT` pointing to a directory containing the v0.3.0 `ihp-sg13g2` tree,
replay both decks on the committed views and check the displaced-contact control with

```sh
OUT_PREFIX="$(mktemp -d)/drc-native" ./layout/reports/generate-drc-native.sh
```

The script reads the expected categories from the two committed PR #400 lists. Each report names its
input SHA-256, deck, options and tool revisions. The deck log records the time and memory use of
each run. `./layout/reports/generate-drc-native.sh --check` checks the reports against the current
GDS files and category lists. It uses `uv` and the KLayout 0.30.12 Python module to regenerate the
displaced bitcell in scratch and compare its SHA-256 with the control report's input. To replay one of
the historical macro views, set `MACRO_GDS` to its path and choose a fresh `OUT_PREFIX`.

- **Options**: deck var `threads=2`; every other switch at the deck default (deep mode, FEOL,
  BEOL, offgrid, angle, pin, forbidden and recommended rules on).
- The native runner uses klt `0.10.12.dev16+g9ff9a5764e1a`, the commit recorded in
  `provenance.klt_reinstall_spec` for #388 and PR #400. The standalone KLayout application
  is 0.30.12 and the Python module is 0.30.14. The reports record both versions.
- **Coverage**: each report asserts the declared rule list
  (`drc-native-395-{main,maximal}.categories.txt`, taken from a run on an empty layout). A rule in
  that list with no entry in `rule_counts` ran and found nothing.
- **Counts are hierarchical** (one marker per cell, not per instance). Reports list at most 200
  markers; `violation_count` and `rule_counts` are the full totals.
- **Not run**: the density and antenna decks (`run_drc.py` runs density by default; both are
  separate files and were out of #388's scope).
- The macro maximal run has exceeded klt's 300 s default timeout on a loaded host (under a
  minute otherwise), so the script passes `--timeout-s 3000`. On the PR #400 mint it crashed the
  engine once (KLayout SIGSEGV in a deep-mode worker thread at `threads=2` under host load,
  [klayout-tools#11340](https://github.com/2AMLogic/klayout-tools/issues/11340)) and the script
  stopped after the main-deck set and the two small maximal runs; `drc-native-395-maximal-macro.json`
  and `drc-native-395-maximal-negctl.json` were then produced with the script's own two
  invocations and its `Cnt.f` check, which printed its PASS line.

| Archived layout | Main, #388 → PR #400 | Maximal, #388 → PR #400 |
|---|---|---|
| bitcell | 0 -> 0 | 2 -> 0 |
| 2x2 tile | 0 -> 0 | 8 -> 0 |
| macro | 2 -> 2 | 9,248 -> 9,240 |

**Negative control** (`drc_native_negative_control.py`, `drc-native-395-maximal-negctl.json`): a
scratch copy of the bitcell with one diffusion contact moved 0.10 um toward a gate reports one
`Cnt.f`; the committed bitcell reports none. The moved contact also trips `Cnt.h`, `M1.c` and
`M1.c1`.

### The bitcell's `pSD.i` (#395, fixed)

`pSD.i` asks 0.30 um of pSD around the PFET gate (GatPoly over p+ Activ) on every side. The
pull-up row narrows to W = 0.15 um at the two inverter gates, and pSD enclosed those channel necks
by 0.18 um. pSD now extends `PSD_ENC_GATE` = 0.30 um below the pull-up row
(`layout/bitcell/generate.py`); the pitch box, the area and the mirror-abutment contract are
unchanged, and the PDK-free extraction digest of `sim/bitcell/records/20261120T230551Z` reproduces
on the new cell. The cell still draws no `SRAM.drawing`; the alternatives are weighed in
[`spec/psd-enclosure-decision.md`](../spec/psd-enclosure-decision.md).

### Findings on the archived signoff macro

Every remaining finding is a real violation of an ordinary rule; none needs chip-level context.
The rules were read from `sg13g2_maximal.drc` and measured on small test layouts run with the deck
itself (so the semantics below are the deck's, not the manual's):

- **Endcap (`V1.c1`, `M2.c1`, `V2.c1`, `M3.c1`, `V3.c1`, `V4.c1`; 0.05 um).** A via needs 0.05 um
  of metal beyond it on **both sides of at least one axis**; the plain enclosure rules (`V*.c`,
  `M*.c`) only ask 0.005 .. 0.01 um. A 0.19 um via at the end of a 0.20 um wire has 0.005 um on
  three sides and fails. This is what the router's, the wordline lanes', the bit-line stacks' and
  the rails' vias do.
- **Area (`M1.d` 0.09 um2, `M2.d`..`M5.d` 0.144 um2, `Act.d` 0.122 um2).** A merged polygon under
  the minimum is a violation, so a landing pad that nothing else joins must be large enough alone:
  0.20 um squares (0.04 um2), the rails' 0.29 um pads (0.084 um2) and the 0.30 um tie Activ
  (0.09 um2) are not.
- **`pSD.i` on the periphery PMOS** (`mos` in `layout/sram_256x32/generate.py`): the same 0.18 um
  enclosure around the PFET gates, 0.30 um required.
- **`metal2_drw_Offgrid`** (main deck, 2 in `write_driver`): the router's same-net gap fill
  inserts the clipped edge pair's bounding box, whose corners can be off the 5 nm grid.

| Rule | #388 on the macro | Where |
|---|---|---|
| `M3.d` | 2,745 | the rails' 0.29 um Metal3 stack pads (`rails`), the router's 0.20 um via pads |
| `V2.c1` | 2,376 | Via2 at the ends of 0.20 um wires: router, wordline lanes and contact column, bit-line stacks, rails |
| `M3.c1` | 1,748 | the same vias seen from Metal3 |
| `M2.d` | 822 | isolated 0.20 and 0.29 um Metal2 pads: router landings, wordline stubs, bit-line stacks, seam-0 pads |
| `M2.c1` | 712 | Via1 under a 0.20 um Metal2 landing pad |
| `V1.c1` | 253 | Via1 on a 0.21 um pad over a 0.26 um gate pad, or in a one-contact source/drain bar, or in the wordline contact column |
| `M1.d` | 233 | 0.26 um gate pads, one-contact source/drain bars, the wordline contact column's 0.26 um pad |
| `V3.c1` | 202 | the rails' Via3 on a 0.29 um Metal3 pad |
| `M4.d` | 128 | the rails' 0.29 um Metal4 pads at the trunks |
| `pSD.i` | 10 (18 in #388; the other 8 were the array's bitcell) | the periphery PMOS devices |
| `Act.d` | 11 | the periphery tie Activ, 0.30 x 0.30 um |
| `metal2_drw_Offgrid` | 2 | the router's gap fill in `write_driver` |

An earlier sizing experiment on the signoff stream tried a 0.40 um square (`PAD`, 0.16 um2) on both metals
of every Via2 / Via3 / Via4 landing wherever nothing else joins the pad; the 0.42 um-pitch lanes run
0.05 um past the via at each end instead; a 0.32 um Metal1 square (`M1_PAD`) on every device
terminal with the Via1 on the terminal point; a 0.29 um Metal2 landing pad under each Via1; a
0.36 um tie Activ; the gap-fill box grown outward to the grid. With it the leaf cells (inverters,
gates, latches, `wl_driver`) are clean under the maximal deck. That experiment stopped at macro
scale because the router's via pads need 0.41 um of clearance from other nets on both layers and 0.60 um
from any other via, which closes the Metal2 pockets of the `wl_drivers` ports to the hierarchical
router, and the rails' tie stubs run out of room (one tie finds no path to a lane). The partial
work is on branch `wip/issue-395-macro-pads`.

### Curated against native on the archived signoff stream

Columns give #395 native counts as bitcell / tile / macro. The curated deck reports no violation
on any of the three, so **no finding is "found by both"**. Rules not listed found nothing natively.

| Rule | Curated deck | Native deck: count | Outcome |
|---|---|---|---|
| `Gat.c` end-cap | not covered | maximal: 0 / 0 / 0 | checked natively, passes |
| `Cnt.e` Cont on GatPoly to Activ | not covered | main: 0 / 0 / 0 | checked natively, passes |
| `Cnt.f` Cont to gate | not covered | maximal: 0 / 0 / 0 | checked natively, passes (control above) |
| `pSD.c`, `pSD.c1` pSD enclosure of p+ Activ | not covered | maximal `pSD.c`, main `pSD.c1`: 0 / 0 / 0 | checked natively, passes |
| `pSD.d`, `pSD.d1` pSD to n+ Activ | not covered | maximal: 0 / 0 / 0 | checked natively, passes |
| `pSD.e` abutted-tie overlap | not covered | maximal: 0 / 0 / 0 | checked natively, passes |
| `Act.d` Activ area | not covered | maximal: 0 / 0 / 11 | **only native**: signoff-stream violation |
| `pSD.i` pSD enclosure of the PFET gate | not covered | maximal: 0 / 0 / 10 | **only native**: bitcell fixed (#395, decision record); signoff-stream periphery affected |
| `M1.d`..`M5.d` metal area | not covered | maximal: 0 / 0 / 233, 822, 2,745, 128 | **only native**: signoff-stream violations |
| `M2.c1`, `M3.c1` metal endcap over the via below | not covered (basic enclosure only) | maximal: 0 / 0 / 712, 1,748 | **only native**: signoff-stream violations |
| `V1.c1`, `V2.c1`, `V3.c1` metal endcap under the via above | not covered (basic enclosure only) | maximal: 0 / 0 / 253, 2,376, 202 | **only native**: signoff-stream violations |
| `metal2_drw_Offgrid` 5 nm grid | not covered (Cont grid only) | main: 0 / 0 / 2 (`write_driver`) | **only native**: signoff-stream violation |
| `NW.b1` net-aware well spacing | unchecked | main: 0 / 0 / 0 | checked natively, passes |
| `LU.*` latch-up | unmodeled | main `LU.b`, maximal `LU.a`, `LU.c*`, `LU.d*`: 0 / 0 / 0 | checked natively, passes |
| density, antenna | not covered | not run | **not covered** by either |

How the native-only findings sort:

- **Real violations**: metal area and endcap, off-grid, `Act.d`, and `pSD.i` in the periphery
  PMOS cells of that signoff view (table above).
- **Needs chip-level context**: none of the findings. Density, which would, was not run.
- **Needs an SRAM-layer decision**: no longer; the bitcell's `pSD.i` is fixed without the marker.

## `SRAM.drawing` (25/0)

The cell does not use the marker. See `layout/reports/sram-rule-survey.md`.

## Reports are append-only evidence

Files in `layout/reports/` are not edited to change a result. A re-run after a
layout or klt change is committed as a new result with the reason in the
commit message.

## Macro (`layout/sram_256x32/`, issue #28)

`generate.py` builds top cell `macro` (128 rows x 64 columns, mux 2; the directory
name follows the 256 x 32 capacity) from `design/macro/macro.spice`. Outputs:
`macro.gds`, `macro.socket.json` (the descriptor `klt lef-abstract` consumes) and
`macro.lef` (`--obs-mode coarse`, PDK `ihp-sg13g2`). Hashes, flattened counts,
area and the klt/deck identity are in `layout/reports/macro-record.json`.

- **Array**: the bitcell of `layout/bitcell/generate.py`, as cell `bitcell`
  (unlabelled; same geometry as `sg13g2_sram_bitcell_6t`). 8192 instances via
  `bl_pair` (128) x 64 columns in 32 `bit_slice`. Odd rows mirror in Y, odd
  columns in X. No edge or corner dummies: ties are in-cell.
- **Periphery**: every other subcircuit is a cell of the netlist's name made of real
  transistors at the netlist's W/L (Activ, GatPoly, Cont, Metal1, NWell, pSD), net
  names as Metal1 labels. Column-path cells sit under their bit-line pair at the
  slice pitch; the decoder, control and address latch sit left of the array; the
  data and output latches sit below the column path.
- **Signal pins**: 0.5 um Metal2 squares on the boundary (D/Q on the bottom edge, A, CEN,
  CLK, GWEN, WEN on the left), labelled on Metal2 text. `klt socket-check`
  passes; every LEF pin reports `geometry_source: drawn`.
- **Supply ports** (#391): LEF `VDD` and `VSS` are the two Metal5 trunks (0.8 um wide, right of
  the array). No `OBS` covers them on Metal5 or above, so a parent power grid can drop a via
  stack onto them from TopMetal1. That is a property of the abstract: no parent PDN has been run
  or DRC-checked against it. The `VDD`/`VSS` Metal2 squares on the left edge are still drawn and
  labelled, but in this layout they are on no rail; the pin-routed candidate below connects them
  (#108). They are not LEF ports.
- **Frame** (#391): `macro.gds`, `macro.socket.json` and `macro.lef` share one frame, the macro
  bounding box lower-left at (0, 0) (`ORIGIN 0 0`, `FOREIGN macro 0 0`), so a flow that places
  the GDS cell by its own origin puts the metal where the LEF says. The generator builds with the
  array at the origin and `write_gds` moves only the written copy. The LEF is written by the
  signoff-pinned klt (`KLT_VERSION` in `.github/workflows/signoff.yml`, 0.9.2 for the committed
  file), which is what `./layout/verify.sh` step 6 reproduces it with.
- **Area**: 314.59 x 561.855 um = 176,754 um2, **3.57x** the shipped macro's
  49,488.5 um2 (recorded, no threshold). The bitcells alone are 84,757 um2.

### Array-interface routing (issue #94, seam 3 of #88)

The wordlines and bit lines are now wired to the periphery; `layout/reports/macro-record-routed.json`
is the new record (`macro-record.json` is unchanged).

- **Wordlines** (128): GatPoly landing pad left of the array edge, Cont, Metal1, Via1, Metal2,
  Via2, Metal3 along the row, a private Metal2 lane per wire in the decoder-to-array gap,
  a private Metal3 track per wire above its decoder terminal row, and Via1 on the first
  `wl_driver` device on `WL` (its PMOS drain, `XMPD`).
- **Bit lines** (128): a Via1/Via2 stack on a Metal1 pad abutting the bottom of each stripe
  (the stripe is unchanged), a Metal3 lane at the stripe's x, and a Metal2 jog to one `BL`/`BLB`
  terminal of the precharge and of the column mux.
- Terminal coordinates come from the generator's placement record, every width/spacing/via size is
  a named constant citing its `klt deck rules` id, and all of it is Metal2/Metal3/Via1/Via2.
- **Area**: the 128 lanes at 0.42 um pitch widen the decoder-to-array gap from 3.0 to
  55.34 um: 364.9 x 565.805 um = 206,462 um2, **4.17x** the shipped macro (was 3.57x). Recorded,
  not a requirement.
- **Evidence** (array interface only; reference comparison is #30): the layout net trace in
  `test_macro.py` connects 128/128 wordlines (poly row to driver terminal) and 128/128 bit-line
  nets (stripe to both terminals), with no short among those 256 nets; `klt extract` agrees
  (128 wordline nets, each with 128 access gates; 128 bit-line nets carrying the macro,
  precharge and mux labels). `klt drc --deck sg13g2` reports no violation (the 522 `nwell.space.1` of
  the 0.5 um packing were cleared by `PACK_GAP` 0.65 um, #29). The tests delete one Via2 / Via1 and
  assert the trace then fails.

### What this macro is not (read before citing it)

This section describes the signoff stream, `layout/sram_256x32/macro.gds` (the #395 layout). The
[pin-routed candidate](#pin-routed-candidate-issue-108) below is the current layout; what is said
here about missing routing holds for the signoff stream only.

It is **partly routed**. The array interface (wordlines, bit lines) is wired; every
periphery transistor carries a body tie (n+ Activ in the PMOS well; p+ Activ in pSD for NMOS)
with a Metal1 pad labelled with the netlist bulk net (#88 step 1, `macro-record-taps.json`); and
every tie, every periphery supply D/S pad (#231, `macro-record-supply-terminals.json`; current: `macro-record-bitcell-psd.json`) and every bitcell VDD/VSS riser reaches its VDD or VSS rail (#88 step 2, #92, re-planned
in #102; `macro-record-rails.json`). Every signal net inside the periphery cells is routed
(#104-#106, #105, #159: `macro-record-blbm.json`). The `VDD`/`VSS` Metal2 squares are **not connected to the
rails** (the LEF supply ports are the Metal5 trunks instead, #391), and there is no signal wiring between the blocks
and none to the signal pins. The LEF signal pins are drawn Metal2 but are not connected to the logic, so
the macro is not LVS-able yet. The wordline label on GatPoly text (5/1) sits mid-cell, off the
poly row, and is not read by `klt extract`; the wordline nets take their names from the driver
labels. Routing the rest is #95, done in the three candidates below; #30 (LVS) and #31 (power ERC)
run on the pin-routed candidate. Under
the PDK-native decks the macro is still **not** DRC clean (its bitcell is, since #395; see
[PDK-native DRC](#pdk-native-drc-issues-388-395)). `klt array-check` **has** now been run -- see "Array regularity" below for what it
does and does not establish.

### Pin-routed candidate (issue #108)

The following candidates record the routing steps of #95. The current generator adds the #395 native geometry repairs to the #108 pin-routed candidate.

- **Fan-out candidate** (#107, `layout/sram_256x32/fanout/`, `macro-record-fanout.json`, minted by the
  since-removed `generate-macro-fanout.sh`): the 84 inter-block nets are wired by a reserved-track channel router
  (`route_fanout`); every block escapes its ports to an edge pin. 417.880 x 718.535 um (300,261.4 um2). Its signal
  pins were still labelled Metal2 squares on no net, and its ERC carried the two detached supply squares.
- **Array-interface candidate** (#401, `layout/sram_256x32/joins/`, `macro-record-joins.json`): both drains of
  each wordline driver, the local bit lines and the internal slice links are connected. The pin-routed candidate
  repeats the extraction on all 320 nets, including 1,152 device terminals and 256 array-side probes.
- **Pin-routed candidate** (#108, `layout/sram_256x32/pin-routed/`, `macro-record-signals.json`, minted by
  the version of `generate-macro-signals.sh` at `8a329550`): every pin square is wired to its net.

**What the pin routes are.** After the #107 routing and the rails, `route_pin_escapes` brings the macro's own
ports out of their blocks in the space the rails left (a second maze pass over each block; the #107 nets and the
rail stubs are fixed obstacles): the address latch's inputs `A[7:0]`, `CEN`, `GWEN`, `WEN` off its left edge beside
the fan-out's escapes, and the data latch's `D[31:0]` and the output latch's `Q[31:0]` off their right edges. `route_pins` then wires each square as reserved tracks: a left-edge pin runs on Metal3 to a
private Metal2 lane west of the fan-out's west lanes and up to its escape row; `CLK` ends on its own trunk; a `D` /
`Q` pin rises straight from its square on Metal2 and turns west on Metal3 into its escape. The `VDD` / `VSS` Metal2
squares reach their Metal5 trunks on Metal4 lanes of their own. Every shape is checked against everything already
drawn before it is committed, and `pin_report` lists each pin's route. The latch blocks' children are now packed
5 um apart (`LATCH_PACK_GAP`, was 4) so that all 75 escapes fit after the rail stubs; that is the only change to
the latch packing compared with #107. The array-interface joins from #401 are included.

- **Pin assignment**: `D[i]` / `Q[i]` moved east of the latch blocks they connect to, along the bottom edge under
  the empty space east of those blocks (`DQ_PIN_CLEAR`, `DQ_PIN_PITCH`), no longer under slice *i*. The left-edge
  pins keep their places. The 6.5 um strip beside each latch block is left to the rails' straight stubs
  (`reserved_for_pin_routes` keeps the rails out of the pin lanes beyond it); the D / Q entries cross it on rows
  `route_pin_escapes` picks clear of the rails' Metal3. The socket and LEF are generated from the same list and carry exactly the `.subckt macro`
  port set, 78 ports, with the supply ports on the Metal5 trunks (#391).
- **Area**: 417.880 x 756.735 um = 316,224.4 um2, **6.39x** the shipped macro's 49,488.5 um2 and
  15,963.0 um2 (5.32%) over the #107 baseline 417.880 x 718.535 um (300,261.4 um2). Recorded, no threshold.

**Evidence** (`layout/reports/macro-record-signals.json`, klt 0.9.2, released deck): the record hashes the GDS,
socket and LEF and the generator inputs; `klt extract --deck sg13g2` with point-to-net probes puts each of the 76
signal pin squares (Metal2 at the socket coordinates) on one cluster per port with all its Metal1 device terminals.
The flattened `macro.spice` and the placement record identify 306 terminals, including 92 on `CLK` across three
blocks. All pin, terminal, supply square and trunk probes use the committed GDS frame in µm, with the lower-left
corner at (0, 0). No two ports share a cluster; the 84 inter-block nets are still one cluster each with no
short, as in the #107 record; each supply square shares a cluster with its trunk; the extracted device count equals
the flattened schematic's (`devices`). `klt drc` is clean (`drc-macro-signals.json`), `klt socket-check` passes,
and `klt erc` is **clean** for the first time (`erc-macro-signals.json`): no findings, one island per supply,
unlabelled remainder 0. `./layout/verify.sh` checks each routed macro's ERC input against its GDS and
compares the findings and island counts with its connectivity record. For #108 it checks the five
input digests pinned at `8a329550`. For #395 it hashes the current files. Both checks cover the
socket port set and terminal clusters. Steps 6 and 7 regenerate the #395 views byte for byte.

`test_macro.py` traces every pin square to its device terminals through the flat Metal1-Metal3 stack (both ends of
each bus: `A[7]`, `A[0]`, `D[31]`, `D[0]`, `Q[31]`, `Q[0]`), and has teeth: erasing one lane segment (`A[7]`,
`D[31]`, `Q[0]`) or one turn via (`A[0]`, `D[0]`, `Q[31]`) of a pin's route in a test copy, the square and its label
still in place, opens exactly that pin. Removing only the Via1 at `XDL/XL[0]/XMPI:S` disconnects the PMOS while
the NMOS still reaches `D[0]`. The tests also replay the recorded probes on the committed GDS. Erasing the Via4 of
the `VDD` square's lane floats only that square.

**Remaining work** (the record's `not_drawn`): the per-bit `WEN[31:0]` interface (#126, PR #130), and `DOUTB[i]`, dangling by design.
Nothing else is known to be undrawn: with #108 the macro is routed. [Macro LVS](#macro-lvs-issue-30-t1-item-4)
matches the pin-routed stream; [power delivery](#power-delivery-t1-item-11-issue-31) (#31, item 11) cites the same stream. The archived #108 view
passed curated DRC. The native results for its successor are in
[PDK-native DRC](#pdk-native-drc-issues-388-395).

### Macro LVS (issue #30, T1 item 4)

`layout/reports/lvs-macro.json` is `match` (0 errors): the pin-routed GDS (`pin-routed/macro.gds`) against
`design/macro/macro.spice`, with all 78 boundary ports paired to their own names and `VDD` and `VSS` each paired to
their own reference net in `net_correspondence` (the pairings #31 consumes). `power_connectivity.status` is
`unchecked`: that separate check covers gate-level references only, so the ordinary pairings are the supply evidence.
`lvs-macro-record.json` binds the GDS, schematic, derived netlists, reports, decks and tool versions by hash.

**Note the stream.** Items 2 and 3 in the manifest still cite the partly routed `layout/sram_256x32/macro.gds`;
item 4 is measured on the pin-routed candidate.

**How it is decomposed.** A flat compare of the 51,948 devices reached no verdict (30 minutes, klayout-tools 0.10.14),
so the bitcell is a black box in the macro compare (2,796 peripheral devices + 8,192 instances):

| What | Covered by |
|---|---|
| Periphery and wiring to the five terminals of each abstract bitcell | `lvs-macro.json` compares the abstracted macro to the reduced schematic |
| Standalone bitcell and its five boundary pin positions | `lvs-macro-bitcell.json` compares the standalone cell against the schematic. The generator checks its geometry against the macro's bitcell definition before abstracting it |
| In-place bitcell devices and wiring | The flat extraction contains 51,948 devices. The census pairs all 2,796 peripheral transistors by location, class and W/L, then pairs the 1,321 nets at their corresponding terminals. Each of the 8,192 bitcells must reach its expected bit-line pair, decoder output and supplies through those nets |

Cutting the flat device graph at the peripheral nets leaves six transistors and two private storage nodes per
cell. Each group's class, W/L, gate, bulk and channel connections must match the item 1 bitcell, with one group
at each of the 64 × 128 crossings. The two private nodes can exchange names.

The reference used in the compare (`macro-lvs-reference.spice`) is generated from `macro.spice`. Before dropping
`Q` and `QB`, the generator checks KLayout's parsed connectivity at every bitcell call. Each storage net must
have exactly one subcircuit pin and no parent port or device terminal.

**Negative controls** (scratch copies, one top-cell via removed; both must give `mismatch` and name what was opened):
the Via2 under the `CLK` pin, and one wordline's Via1 landing, which is a connection into the black-boxed array.
The signoff job runs small regression fixtures for grounded or misdirected wordlines, changes in device class
or dimensions, storage-node aliases and stale or missing evidence bindings.

**MOS voltage class.** The design uses only `sg13_lv_nmos` and `sg13_lv_pmos`, and the compared netlists carry
only `NFET` / `PFET`. The generator therefore requires both sides to be all low-voltage: every MOS in the schematic
names an LV model, and neither GDS has any shape on `ThickGateOx` (44/0), the deck's only HV marker, in any cell.

**Geometry parameters and ports.** The reduced reference keeps only W and L of a MOS call, so the generator
requires `ng=1` and `m=1`, rejects any other parameter that is not a junction parasitic, and rejects parameters on
hierarchical calls. The schematic's `macro` ports must equal the socket's 78, the compare sets
`strict_top_level_pin_count`, and the record fails on a pin present on only one side.

**Flat-extraction warnings.** `census_extraction.warnings` in `lvs-macro-record.json` counts them by category and
says what each one affects. A warning of an unlisted category, or another ignored layer, fails the record.

**Correspondence hints.** `options.anchor_top_level_pins` ties each port by name and `options.derive_net_anchors`
asserts 1,243 further net pairs derived from connectivity. The report's three warnings record these two and the
reference flattening.

**Tool versions, and what that changes.** The signoff pin (0.9.2) has neither `layout.abstract_cell_pins` nor
`options.derive_net_anchors`, so the macro extraction and compare use klayout-tools 0.10.14 (KLayout 0.30.14), whose
released `sg13g2` deck (`sha256:789879d4...`) differs from the pin's (`sha256:cf6dfead...`). The bitcell report and
the census's flat extraction stay on 0.9.2 and its deck, and 0.9.2 runs `signoff` on the result.
The pinned `lvs --check` is not run: it reports `drifted` (exit 3) on both reports, which record no input paths
for it to re-hash, and the macro report also differs from the pin in tool version. The generator ends with
0.10.14's `lvs --check --rerun` on the macro report.

**Binding the GDS to signoff.** The macro report compares the saved netlist
(`macro-lvs-extracted.spice`) because the in-memory comparison reached no verdict. The report and manifest
identify that netlist by hash. Both the signoff CI job and
`./layout/verify.sh` step 8 run `python3 -I layout/reports/lvs_macro.py check`. It requires the GDS, schematic,
socket, generator, derived netlists and reports at their expected paths and checks their hashes against the
record. It also checks that the flat and abstract extractions identify the committed pin-routed GDS.

#### Supply rails (issue #92, re-planned in #102)

The decoder-to-array gap is the 55.34 um wordline fan-out (`WL_FANOUT_GAP`): 128 Metal2 lanes
at `LANE_PITCH` 0.42 um and the Metal3 runs at each wordline y. The rails therefore do not use
it, and `RAIL_LANE_PITCH` (4 um, the rail lane pitch) is named apart from `LANE_PITCH`.

- **Periphery ties**: Via1 and a Metal2 pad on each tie; a Metal2 stub (placed clear of the
  signal Metal2 and of the tie pads, read from the layout) to a Via2/Metal3 pad/Via3 landing on a
  **Metal4 lane** (4 um pitch, VDD/VSS interleaved, one set per floorplan region). The Metal3 pad
  is the only Metal3 a rail adds, and it is placed 0.21 um clear of the signal Metal3.
- **Trunks**: two Metal5 stripes right of the array (VSS inner, VDD outer). Lanes reach them
  through Via4; the lanes cross the wordline gap on Metal4 only.
- **Array**: Metal1 pad and Via1 on the risers, a Metal2 strap at every row seam (even VSS, odd
  VDD; the mirror abutment merges the risers there) that continues right of the array to its
  trunk through Via2/Metal3/Via3/Metal4/Via4. Seam 0 sits on the bit-line Via1/Via2 stacks below
  the array, so it is a pad per column plus a Metal4 strap instead of a full-width Metal2 strap.
- **Interaction with the routing**: the tie Metal2 pads are obstacles for the bit-line jogs and
  the wordline terminal stubs (a stub jogs right when a pad sits beside it); without that, 231
  periphery ties had a bit-line Metal2 wire through their pad.
- **Check** (`rails_check.py`, `test_macro.py`, `./layout/verify.sh` step 9): 2796 of 2796 ties and
  8192 + 8192 risers on their own rail, none on the other, no VDD-VSS short in a flat
  Metal1-Metal5 connectivity analysis; zero rail shapes on Metal1-Metal3 or Via1-Via3 inside the
  wordline gap (a test inserts one Via2 and asserts the check then fires); the 128 wordline and
  128 bit-line nets stay distinct. `klt drc --deck sg13g2` is clean with Metal4/Metal5/Via3/Via4
  rules now checked (they had no geometry before).
- **Not covered**: no current or electromigration analysis of the rail widths; the Via1 sits
  directly over the tie Cont and the curated deck does not test stacking; extraction-level
  netlist comparison is in "Macro LVS" above. Area 417.960 x 588.365 um = 245,913.0 um2, **4.97x** the reference
  (trunks widen x by 3.08 um; the D/Q pins sit 0.5 um outside the content).

### Macro DRC (issue #29, T1 item 3)

`layout/reports/drc-macro.json`, minted by `layout/reports/generate-drc-macro.sh`
(issue #251) with **released `klayout-tools==0.9.2` through `uvx`** — the signoff pin
(`KLT_VERSION` in `.github/workflows/signoff.yml`), never
the host klt, whose dev build ships an unreleased deck (that is how #246's record
drifted — see the history note below): `status: clean`, `violation_count: 0`, deck
`sg13g2` hash `sha256:cf6dfeadf75bd95bf89beb0a64e06ed43b65f6ff782df10ae200ea200a73d8e9`
(released, v0.9.2), input hash `sha256:5d2e4e48…ac7f`, the macro with every leaf-cell
signal net (#159) and every periphery supply D/S pad (#231) routed (plus the array interface
wordlines and bit lines on Metal2/Metal3/Via1/Via2, periphery body ties, supply rails on
Metal4/Metal5/Via3/Via4). **This is a clean DRC of what is drawn**: inter-block signal
routing and pin routing are not drawn (see above), so no rule is exercised on them.

**Provenance note (2026-11-24, #251): minted at the signoff pin;
`provenance.klayout_version_mismatch: true`.** `uvx` resolves the klayout wheel
fresh, so the pin's engine floats ahead of the klayout this klayout-tools build
was tested against (minted under klayout **0.30.14** vs tested 0.30.12). The
verdict is unaffected — `status: clean`, `violation_count: 0`, and `klt drc
--check` at the same pin reports `match` (hash binding; `verify.sh` step 8 runs
this cheap mode at the pin) — but per klt's own warning the report counts, deck
content hash and `rules_skipped` may differ from a record minted under the
tested engine, even for an unchanged layout (the input hash above still binds
this GDS). The float is the repo's established pin policy —
`generate-array-check.sh` carries the same caveat for its record — so a re-run
after PyPI ships a newer klayout wheel can change that one provenance field.

Record history: the 2026-11-17 record (host klt `0.9.3.dev234`, released deck,
`klayout_version_mismatch: true` from a host-klayout skew) and #246's re-mint
(host klt `0.9.3.dev5094`, **unreleased** deck `b2634caf…539ea8`, hash-bound to
the same GDS) were both minted with whatever klt the worker had on PATH; #251
replaced them with this pinned, released-deck record so the evidence is
reproducible from the pin by anyone. The worker-image skew behind the original
mismatch (klayout resolving ahead of the pinned klt) is tracked as 2am#7369;
host tools are not changed from this repo (issue #195).

The latest record (issue #395, `layout/reports/macro-record-bitcell-psd.json`, minted by
`layout/reports/generate-macro-bitcell-psd.sh`) carries the bitcell with the larger pSD inside the
array; no periphery device, wire or pin changed, and the size is unchanged. The #391 record
(`layout/reports/macro-record-lef-frame.json`, minted by `layout/reports/generate-macro-lef-frame.sh`,
since removed) moved the written stream into the LEF frame and declared the Metal5 trunks as the
supply ports. The #231 record
(issue #231, `layout/reports/macro-record-supply-terminals.json`, minted by
`generate-macro-supply-terminals.sh`, since renamed to the #391 mint script) joins all 1,038 VDD and 620 VSS periphery
supply D/S pads to their assigned supply rails (`net_count` 20,288 -> 18,630; `erc-macro.json`
islands 1,040 -> 2 on VDD and 622 -> 2 on VSS, leaving only each supply's internal rail network and
detached boundary pin square, #108). The #159 record (`layout/reports/macro-record-blbm.json`)
joined the column mux's `BLBM`, the last undrawn leaf-cell net (#104 left it undrawn: the bit-line
jogs and lanes left it no Metal3 crossing; `route_bitlines`
now keeps every jog clear of each `BLBM` terminal band before the jogs are placed, and `route_leaf`
joins the net in the freed Metal3 under the jog lane). All twelve leaf cells total 54 routed
nets, none undrawn; the eight `HIER_ROUTED` cells stay at 114 nets (none undrawn; supply and
wordline nets excluded); the macro DRC is still clean. The #159, #105
(`macro-record-decoder.json`) and earlier records are append-only evidence of their own layouts.
Fan-out between blocks and pins are not drawn.

The first run was not clean: 522 `nwell.space.1` violations, the periphery packer
put PMOS wells 0.5 um apart against the 0.62 um minimum (NW.b). Fixed in the
generator (`PACK_GAP` 0.65 um); no rule was waived and the deck was not trimmed.
The GDS, LEF, socket, `macro-record-routed.json` and item 2 envelope were regenerated
(`macro-record.json`, the unrouted #28 record, is append-only and unchanged).
The routed array interface was added by #94 on `main`; re-running the DRC on it at 0.65 um is clean.
The supply rails (#102) were first drawn with four `metal2.width.1` violations (a stub overlapping
its tie pad by 0.045 um left a sliver); the stub now keeps `M2.b` clear of its own pad or merges with
it, and the rerun is clean. `macro-record-routed.json` records the macro before the rails and is not rewritten.

Coverage, quoted from the report's `coverage` block (released 0.9.2 deck; #246's
host-build record on the unreleased deck checked 48 rules and named five more
`deck_scope` chapters — the upper-landing containment rules
`metal1.enclosing.cont.1`, `metal2.enclosing.via1.1`, `metal3.enclosing.via2.1`,
`metal4.enclosing.via3.1`, `metal5.enclosing.via4.1` exist only in that deck, its
`x` chapter is renamed `Offgrid`, and it lists `pSD.c`/`c1`/`d`/`d1` as unchecked
where the 0.9.2 deck does not name them at all — a disclosed deck difference, not
a layout regression):

- `layers_in_stream_without_rules`: `5/1`, `8/25`, `10/25`, `67/25`, `189/4`
- `deck_scope`: `Act`, `Cnt`, `Gat`, `M1`, `M2`, `M3`, `M4`, `M5`, `MIM`, `NW`,
  `TM1`, `TM2`, `TV1`, `TV2`, `V1`, `V2`, `V3`, `V4`, `pSD`, `x` (the 0.9.2
  deck's unnamed chapter label, quoted verbatim)
- `rules_skipped` (20, all `no_applicable_geometry` under `inapplicable`):
  `metal5.enclosing.mim.1`, `metal5.enclosing.topvia1.1`, `mim.enclosing.topvia1.1`,
  `nwell.enclosing.nactiv.1`, `nwell.enclosing.nactiv.dig.1`,
  `nwell.enclosing.nactiv.hv.1`, `nwell.space.nactiv.1`, `nwell.space.nactiv.dig.1`,
  `nwell.space.nactiv.hv.1`, `topmetal1.enclosing.topvia1.1`,
  `topmetal1.enclosing.topvia2.1`, `topmetal1.space.1`, `topmetal1.width.1`,
  `topmetal2.enclosing.topvia2.1`, `topmetal2.space.1`, `topmetal2.width.1`,
  `topvia1.space.1`, `topvia1.width.1`, `topvia2.space.1`, `topvia2.width.1`
- `unchecked_rules` (1): `NW.b1` — the minimum PWell width between NWell regions
  of different nets (1.80 um) is net-aware and this engine has no net-aware
  spacing check, so wells on different nets closer than 1.80 um are not flagged;
  only the geometric `nwell.space.1` (0.62 um) ran.

The other 43 rules were checked (`rules_checked`), including Metal1-Metal5
width/space, Via1-Via4 width/space, Via/Metal enclosure up to Via4 and the NWell-to-P+ Activ
rules. Unchecked as a result: TopMetal1/2, MIM, TopVia1/2, the NWell-to-N+ Activ rules (no
geometry), `NW.b1` (net-aware, above), and every density, antenna and latch-up rule (the deck
carries none; `unmodeled_rules` lists LU.* and Pad.*). Periphery devices use bitcell-derived
rule constants.

### Array regularity (issue #160)

`klt array-check` on the committed `layout/sram_256x32/macro.gds` (8192 bitcells, 128 rows x 64
columns) -> `layout/reports/array-check-macro.json`, minted by
`layout/reports/generate-array-check.sh`; `./layout/verify.sh` step 10 re-runs the same
invocations through that script's `--check` mode (issue #247), which asserts the abutment and
symmetry expectations in both modes, so the mint and the check cannot drift apart.

The check is run with **released `klayout-tools==0.9.1` through `uvx`**, not the host klt and not
the `klayout-tools==0.9.2` this repo pins for signoff. The repo deliberately carries two klt pins
for different purposes: the report pin stays at 0.9.1 because that is the release recorded in the
committed report's provenance (`provenance.klt_version` in `layout/reports/array-check-macro.json`),
so re-running the generator reproduces the committed record with the same released tool that minted
it. No workflow invokes `array-check`, so step 10 cannot turn CI red.

**Two abutment configurations are `clean` (`violation_count: 0`):**

- the 32 `bit_slice` columns along x, `--pitch 5.74 --count 32 --tolerance 0.48`
- the 128 `bitcell` placements of one column along y, `--pitch 3.605 --count 128 --tolerance 0.27`,
  after `klt clip --cell bl_pair` isolates a column (see the limitation below)

**Those tolerances are measured shared-edge overlap, not slack.** Mirror abutment makes adjacent
cells *share* an edge by design -- the row seam merges the bitcell VDD/VSS risers and the column
seam merges the two `bl_pair` halves, both already described under "Supply rails". At
`--tolerance 0` the same runs report exactly those shared edges as overlaps: 0.27 um / 0.15 um at
the row seam plus a 0.15 um length error, and 0.48 um at the column seam. A sweep of the row-seam
value gives 64 violations at 0.15 um and `clean` at 0.27 um. The values are therefore the geometry,
not a fudge -- but a blanket `--tolerance` is symmetric, so see the coverage limits below.

**The translation-symmetry run is recorded as a characterized result, not a pass.** One clipped
column under `--translate '0,7.21' --layers '[[1,0],[5,0],[8,0],[10,0]]'` reports **8 residuals**,
all inside two y bands, and the array interior is residual-free:

| y band (um) | residuals | why it is not a defect |
|---|---|---|
| 7.065 .. 7.355 | 5 (1/0 x1, 8/0 x2, 10/0 x2) | the finite-array end: under a +7.21 um shift no partner geometry exists beyond the last mirrored pair, so the edge cannot be symmetric |
| 461.440 .. 461.585 | 3 (1/0 x1, 8/0 x2) | seam 0, already recorded above as special -- it sits on the bit-line Via1/Via2 stacks below the array, so it is a pad per column plus a Metal4 strap instead of the full-width Metal2 strap every other seam gets |

Layer 5/0 has no residual. `verify.sh` step 10 asserts the count **and** both bands, so a change
that breaks interior symmetry fails there instead of being absorbed. **Do not raise `--tolerance`
to make this run report `clean`** -- that would disable the regression guard while appearing to
pass it; a genuinely changed array mints a new append-only record instead.

**What this does not cover:**

- **No connectivity.** `array-check` is purely geometric -- no PDK deck, no compact models, no
  SPICE. That the abutting risers are *electrically* joined is `macro-record-blbm.json`, and
  reference-netlist comparison is #30.
- **No design rules.** DRC is `drc-macro.json` (above).
- **Not the array as a whole.** The abutment mode is one-dimensional, so no invocation covers the
  128 x 64 array in one pass: the two clean runs cover one column along y and the 32 slices along
  x, and nothing checks the two axes jointly. Pointed at the whole macro with `--cell bitcell` it
  finds all 8192 placements while measuring length along a single column, making
  `length == count x pitch` unsatisfiable at any pitch/count, and coincident cross-column
  placements project as spurious full-cell overlaps. The committed 2x2 tile
  (`layout/bitcell/sg13g2_sram_bitcell_tile2x2.gds`) is the minimal reproducer and is recorded as
  such; `klt clip` is the only way to scope the check today.
- **A tolerance cuts both ways.** The 0.27 um / 0.48 um above would equally mask an *unintended*
  gap or overlap up to the same size anywhere in the array. The seam values are justified by
  measurement; the check itself cannot tell an intended shared edge from a defect of equal size.
- **Periphery excluded.** Only `bitcell`, `bl_pair` and `bit_slice` placements are checked.

**Tool gaps filed upstream** (the friction protocol): `2AMLogic/klayout-tools#5698` covers the
1-D abutment model on a 2-D array (unsatisfiable at every pitch/count, with full-cell-width false
overlaps on a geometrically perfect array), the absence of a shared-edge / expected-overlap concept
distinct from a measurement tolerance, and `array-check --format json` omitting the `provenance`
block its sibling verbs emit plus leaving `file` unanchored -- which is why the mint script adds
provenance itself.

### Power delivery (T1 item 11, issue #31)

The manifest's item 11 cites a same-layout pair on `pin-routed/macro.gds` (top `macro`, SHA-256 `0d1a9a2e…`):

- **ERC**: [`reports/erc-macro-signals.json`](reports/erc-macro-signals.json) against `macro.supply.json`
  (SHA-256 `267a32f1…`), klayout-tools 0.9.2, released `sg13g2` deck (`sha256:cf6dfead…`).
- **LVS**: [`reports/lvs-macro.json`](reports/lvs-macro.json), the item 4 report ([Macro LVS](#macro-lvs-issue-30-t1-item-4)).
  It compares the extracted netlist `ae997f5e…`, which `lvs-macro-record.json` binds to the GDS above, and pairs
  top-level `MACRO` `VDD` with `VDD` and `VSS` with `VSS`.

**Result.** VDD and VSS are each one of one expected island, with zero unlabelled islands on the owned Metal4 and
Metal5 roles. There are no findings: no open supply, no VDD-VSS short (metal or substrate) and no missing tie.
Both tie classes (`nwell_vdd`, `psub_vss`) are checked and none is skipped.

**Coverage.** `psub_vss` is declared as the complement of NWell, because SG13G2's p bulk draws no layer, so its well
side is asserted (`checked_by_well_assertion`; the signoff record names it). No deck conductor or drawn text layer
in the stream is undeclared (`layers_in_stream_without_declaration: []`). That list does not cover every drawn
layer: the `prBoundary` polygon on 189/4 is not declared in the supply spec. Antenna checks are **not** run (no `--pdk`,
`--omit-antenna-tables`), so the report's overall `status` is `not_checked` and `klt erc` exits 4; item 11 grades
`erc_status`, which is `clean`. IR drop and electromigration are outside this item.

**Reproduce** (repo root). The `klayout==0.30.12` pin makes the output byte-identical to the committed report;
other KLayout versions differ in `provenance.klayout_version`.

```
klt() { uvx --from klayout-tools==0.9.2 --with klayout==0.30.12 klt "$@"; }
klt erc --validate-spec layout/sram_256x32/macro.supply.json
klt erc layout/sram_256x32/pin-routed/macro.gds layout/sram_256x32/macro.supply.json \
    --top macro --deck sg13g2 --omit-antenna-tables --format json \
    | cmp - layout/reports/erc-macro-signals.json
klt erc --check layout/reports/erc-macro-signals.json
python3 -I layout/reports/check_macro_erc.py layout/sram_256x32/pin-routed/macro.gds \
    layout/reports/erc-macro-signals.json layout/reports/macro-record-signals.json
python3 -I layout/reports/lvs_macro.py check
python3 -I scripts/test_manifest_pins.py
```

The last command, also run by the signoff job, reads the manifest-selected reports: item 11 must reuse item 4's LVS
citation, and the ERC's GDS hash and the LVS netlist hash must be the two sides of the extraction in
`lvs-macro-record.json`.

Then regenerate the signoff record as in [`manifests/README.md`](../manifests/README.md). The ERC negative controls
described below run on the partly routed `macro.gds`; they and the rail reachability tests are unchanged.

### Supply ERC (`klt erc`, issue #229)

`klt erc` runs on the full 8,192-cell macro against the supply spec
`layout/sram_256x32/macro.supply.json`, minted by `layout/sram_256x32/supply_spec.py`
and re-minted by `./layout/reports/generate-erc-macro.sh` into
`layout/reports/erc-macro.json`:

```
uvx --from klayout-tools==0.9.2 klt erc layout/sram_256x32/macro.gds \
    layout/sram_256x32/macro.supply.json --top macro --deck sg13g2 \
    --omit-antenna-tables --format json
```

The klt pin is the signoff pin (`KLT_VERSION` in `.github/workflows/signoff.yml`; the
report's `provenance.klt_version` records it). `--omit-antenna-tables` is part of the
record: with no `--pdk` every antenna verdict is `unchecked` and the all-ungraded
`gates[]` table of the 17,269 gate nets is ~45 MB; omitting it (klayout-tools #3011's
purpose) keeps every finding, verdict and the exit code identical while making the report
committable (1.3 MB). `klt erc --check layout/reports/erc-macro.json` reproduces it from
the committed inputs (`./layout/verify.sh` step 12); `macro.supply.json` is generated
from the layer/via/tap constants of both `generate.py` files, never hand-copied, and
`test_erc_controls.py::test_supply_spec_is_current` fails if the two drift apart. Every
freshness check is read-only (`supply_spec.py --check`, compared byte for byte, issue
#322): only the no-argument command above rewrites the spec.

**What the spec declares.** Stackup GatPoly(gate, Activ as `active_layer`) → Metal1..Metal5
with Cont/Via1..Via4 as the vias; Activ is deliberately no conductor role (a wire-model
conductor there would short every transistor's source to its drain through the channel).
VDD and VSS are `kind: "supply"` owning Metal4/Metal5 — the only layers the rails draw —
which turns on the unlabelled-remainder measurement. Both tie classes are declared:
`nwell_vdd` (Cont inside NWell, no pSD over it, not on poly) and `psub_vss` (Cont under
pSD on the substrate, declared as `well_complement_of` NWell because SG13G2's p bulk draws
no layer). The tap is the **Cont square**, not the tie Activ strip: `connect_to` wires a
tap to its role by plan-view overlap, and a conductor that merely crosses a full-width tie
strip without a contact would falsely weld the supplies together in the tie graph — the
friction is filed as 2AMLogic/klayout-tools#6998, and the Cont-based tap is the workaround.

**What it covers:** supply-net connectivity through the whole declared stack (island
count per supply against the label resolution), the unlabelled remainder on the rail-only
layers, VDD-VSS shorts on the metal graph, the substrate-continuity pass (the sg13g2 deck
declares `nBuLay`; none is drawn, so VSS taps share the substrate while every VDD tap sits
inside a drawn well -- no merge, no disclosure), `erc.missing_tie` per merged well shape,
and `erc.floating_gate` per gate net. **Run cost at this size** (8,192 cells, 17,269 gate
nets, klt 0.9.2, one core of an 8-vCPU AWS runner): 19.6 s wall, 345 MB peak RSS. No
tool gap to file.

**As built, the report is honestly red** (this is the signoff stream; the
[pin-routed candidate](#pin-routed-candidate-issue-108) is clean, `erc-macro-signals.json`):
`erc_status: violations` (exit 3) with exactly
two findings, `erc.unconnected_net` for each supply, and **no** `islands`,
`unlabelled_allowed_boxes` or any other declaration was used to quiet it:

| supply | islands | composition | owning issue |
|---|---|---|---|
| VDD | 2 | 1 rail network (trunk + lanes + risers + tie pads + 1038 periphery D/S pads) + 1 boundary pin square | pin square: #108 (connected in the pin-routed candidate) |
| VSS | 2 | 1 rail network (trunk + lanes + risers + tie pads + 620 periphery D/S pads) + 1 boundary pin square | pin square: #108 (connected in the pin-routed candidate) |

Before #231 (`macro.gds` `e0a06f5f…`, `macro-record-blbm.json`), the 1,038 VDD and 620 VSS
periphery supply S/D terminal bars were isolated single-Metal1 islands (1,040 VDD and 622 VSS
total islands); #231 joined them to their assigned supply rails (`macro-record-supply-terminals.json`),
leaving zero isolated Metal1 D/S islands and only the detached Metal2 boundary pin square per
supply (#108). `erc.missing_tie` is **clean** (every merged well shape, including the array's 64
odd-seam n-well bands, has a tap reaching its supply), no `erc.supply_short`, no
`erc.floating_gate`, unlabelled remainder 0 on both supplies.

**Negative controls** (`erc_controls.py`, `test_erc_controls.py`, CI:
`layout-macro-tests.yml`, local: `./layout/verify.sh` step 12): a variant with the VSS
Metal5 trunk cut once (in the widest gap between its Via4 landings) reports VSS 3
islands -- exactly one more -- with VDD, the unlabelled remainder and every tie unchanged;
a variant with the bitcell n-well tie removed reports 64 `erc.missing_tie` findings on
`nwell_vdd` (one per merged array well band) with the island picture unchanged; a variant
removing only the tie's Activ (Cont and metal left) must also report `erc.missing_tie`,
since both tap definitions require active diffusion. Each
control differs from as-built by its injected defect only, and the tests read the as-built
baseline from the committed report, so a re-minted record re-arms them. Recorded with the
controls: cutting **one array strap** is invisible to the net-level check by design -- the
rail mesh is redundant (every riser is strapped at 64 seams), which is a property of the
rail design, not a spec gap; the trunk is the rail whose severance the check can see.

**Comparison with `rails_check.py`** (issue #229 step 5): `klt erc` now covers the
presence of a body tie (as `erc.missing_tie`: a Cont over active diffusion with the right
well/implant markers, wired to the *right* supply per well region), the VDD-VSS short (as `erc.supply_short`, plus the substrate pass) and adds the
island/unlabelled measurements, but the two checks give different guarantees: `erc.missing_tie` says a tap exists and
reaches *a* correctly labelled island of its supply -- it does not say that island still
connects to the Metal5 trunk (with all 296 Via4s removed, the trunk-based trace of
`rails_check.py` reaches 0 Metal1 polygons while ERC reports connectivity violations but no
`psub_vss` missing tie). Trunk reachability stays with `rails_check.py`, so
`rails_check.py` stays and no removal follow-up is filed:

- the wordline-gap keep-out (no rail shape below Metal4 inside the fan-out corridor) is a
  region-scoped placement assertion `klt erc` cannot express -- filed as the generic tool
  gap 2AMLogic/klayout-tools#6999;
- the per-probe enumeration (8192 + 8192 riser probes, 2796 tie pads, each against both
  rails) is finer-grained than net-level ERC: a single severed, unlabelled Metal1 riser
  fragment is invisible to the island count and to the Metal4/Metal5 unlabelled
  measurement, and `test_macro.py` keeps catching it.
