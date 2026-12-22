# SRAM characterization evidence

The [table](table.csv) lists deterministic simulated measurements and gaps for tracker #3 item 8. The 45-corner write-margin grid measures a loaded column. The access grid measures one real data slice. The full-word readback rows are bound to their record and stay `missing` until that record exists.

From the repository root, regenerate the CSV with Python’s standard library. The command reads checked-in records and writes only the table.

```sh
python3 -I sim/characterization/table.py > sim/characterization/table.csv
```

Run `python3 -I sim/characterization/test_table.py` to check regeneration, trace the worst column margin, and exercise missing and substituted inputs in a temporary directory.

## Reading a row

Filter by hierarchy, logical dimensions (words × active data bits), configuration, PVT corner, mode, polarity and metric. The grid’s middle temperature is 25 °C. Separate nominal bench runs use 27 °C.

| Hierarchy and dimensions | What the bench exercises |
| --- | --- |
| Bitcell, 1×1 | Standalone 6T cell. Hold and read SNM are the smaller butterfly eye. Write-0 is the highest passing bit-line level on the 25 mV grid. The cell PEX configuration covers four points. |
| Column, 256×1 | Two bit-line pairs with 128 cells each. The in-situ SNM bench measures read stability. The write grid includes the loaded driver. Nominal functional results distinguish the historical shared-precharge circuit from the per-pair revision. |
| Macro, 256×1 | Control, decoder, latches and one real slice at address 0x5A. The other 31 slices supply dummy loads. Read access is clock to Q[0] at 90% rising or 10% falling. Write completion is clock to the selected cell’s crossing. |
| Macro, 256×32 | Full-word write and neighbor readback through the macro port ([bench](../array/README.md#full-word-write-and-neighbor-readback-through-the-macro-port-373)). `addressed_word_readback` carries the word observed on `Q[31:0]` after each write; `preloaded_neighbor_readback` carries how many of the two preloaded neighbors read back (their words are in the record's `reads`). A mismatch is `failed` with the wrong word kept; an absent sample or an unrun corner is `missing`. Without a campaign record every row is a `missing` gap with no source. The other full-word requirements have a row for their own corner and polarity. |

`measured` means the named quantity was observed and its applicable bench check succeeded. For neighbor retention, the count records the post-write reads. A measured mismatch during preload verification fails the retention row for both write patterns. A missing preload sample leaves retention missing unless a sampled read already failed. The addressed-word rows use their own readbacks. For example, the one-slice run retained the preloaded zero for both writes at every corner, while the unselected line fell below the bench’s 0.6 V check for both writes at every corner. The table preserves both observations. All proposed spec thresholds, including the 25 mV deterministic write guard band, are provisional. [Shared-precharge results](../array/records/20261213T023102Z/SUMMARY.md)

`failed` retains the numeric observation when one exists. An unreached crossing can have a blank value and a failed status. `missing` denotes an absent observation or input. A direct gap leaves the source, field and design revision blank. For a missing catalog input those columns identify the expected record. `invalid` denotes an input that failed verification. An absent or substituted catalog file produces diagnostic rows and a nonzero generator exit. Historical bench failures and documented coverage gaps are valid report contents.

## Tracing a margin

At `mos_sf/1.080V/-40C` the schematic column has a 0.250 V standalone trip. The driven low sampled at 1.95 ns is 0.000203937 V for write-0 and 0.000189933 V for write-1. The replay reports 0.249796 V and 0.249810 V. The smaller value is the column write margin. The typical weak-driver control keeps its −0.064208 V margin and its failed verdict. Inspect both source rows from the repository root.

```sh
replay=sim/array/records/20261213T040704Z
jq '.corners[] | select(.corner_id == "mos_sf/1.080V/-40C")' "$replay/write_grid.json"
jq '.corners[] | {corner_id, trip_level_v, cases, write_margin_v, pass}' "$replay/negctl_write.json"
```

The table copies the archived reductions. Each `field` is relative to the named corner, with PEX measurements indexed by name. The [source catalog](sources.csv) binds each reduction’s SHA-256 to its bench and design revision. The design commit identifies the simulated netlist. For the December grid it is `6c154a2`. The subsequent reduction used `array_post.py` at `64ea14a`. The replay instructions reproduce both JSON files from the original fleet reports. [Grid and control replay](../array/records/20261213T040704Z/SUMMARY.md)

The 1.95 ns sample is inside the 1 ns wordline pulse. It follows the cell crossing at every grid corner for both write polarities. The weak-driver control also samples at 1.95 ns. Both of its writes fail to cross, so its two `flip_after_wl` rows have blank times and failed status. The column has device loading, ideal ground and no bit-line wire RC. At TT and FS the extracted-cell diagnostic replays a saved high-side waveform at every trial level. Its brackets apply to that prescribed waveform. The October archive has an unverified worker PDK stamp and a client/worker engine mismatch. The December campaign verifies staged model and OSDI hashes, with equal ngspice-47 banners, different binary digests and an unavailable worker-image PDK stamp. [Write-margin decision and replay limits](../../spec/write-margin-definition-decision.md)

## Gaps before item 8 signoff

- Ratify the applicable margins and timing criteria and establish which representative-column measurements satisfy them. Direct hold SNM on the loaded column is missing. [Target spec](../../spec/sram.md)
- Exercise complementary 32-bit writes through the full macro and read back the addressed word and preloaded neighbors at each claimed corner. The bench, reducer and binding exist (PR #377, this change); the campaign has not run, so the CSV lists both readback gaps for each corner and labels the writes `pattern A` and `complement of A`. The integration pilot of `records/20261222T041951Z` decides the configuration; add a `schematic,word_readback,grid` row to `sources.csv` for its `word_readback.json` (and a `weak-driver control` row for `negctl_word.json`) and regenerate. Full-macro timing and extracted wordline, bit-line and return-path effects are open. [Macro-port comparison](../../spec/write-margin-definition-decision.md#macro-port-comparison)
- Measure clock pulse widths, energy per access and standby leakage with their operating conditions. [Measurement issue #345](https://github.com/2AMLogic/sg13g2-sram/issues/345)
- Complete the PVT mismatch measurements. The ten-sample typical pilot uses a standalone trip cell and two independently mismatched driven columns. Statistical signoff needs paired polarities on the same loaded realization. [Pilot record](../array/records/20261208T102955Z/record.json) · [Measurement issue #359](https://github.com/2AMLogic/sg13g2-sram/issues/359)
