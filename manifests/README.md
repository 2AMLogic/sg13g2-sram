# manifests

Graded signoff record for the `sg13g2-sram` block (tracker #3).

- `sg13g2-sram.json` - block manifest (`kind: analog`, per `spec/sram.md`). `evidence["1"]`, `evidence["2"]`, `evidence["3"]`, `evidence["4"]`, `evidence["9"]`, `evidence["10"]` and `evidence["11"]` cite the item 1, 2, 3, 4, 9, 10 and 11 evidence (item 4 cites `layout/reports/lvs-macro.json`, pinned to the hash of the extracted netlist it compares, `layout/reports/macro-lvs-extracted.spice`, taken from the pin-routed GDS -- not the stream items 2 and 3 cite; see `layout/README.md` "Macro LVS"; item 3 cites the `klt drc` report `layout/reports/drc-macro.json` directly, pinned to the macro GDS hash; `attest/item1.envelope.json`, `attest/item2.envelope.json` (the pinned `content_hash` is the macro GDS's; minted with `klt signoff --attest 2 --input layout/sram_256x32/macro.gds` -- the committed envelope records the released klayout-tools `0.9.1` that minted it, and grades met at the current grading pin, the paragraph below; re-mints go through `./attest/mint.sh 2` at that pin), `attest/item9.envelope.json`, `attest/item10.envelope.json`; the pinned `content_hash` is the inventory's); every other item is uncited and grades `unmet`.
- Item 11 (power delivery, structural) is a list of two citations on the **pin-routed** stream, the one item 4 compares: `layout/reports/erc-macro-signals.json` (`klt erc`, pinned to the GDS hash) and `layout/reports/lvs-macro.json` (the item 4 report, pinned to the extracted netlist hash). `layout/reports/lvs-macro-record.json` binds that netlist to that GDS. Do not substitute `erc-macro.json` (partly routed stream) or `erc-macro-signals-native.json` (a different GDS), whatever their verdicts. Coverage and reproduction commands: `layout/README.md` "Power delivery (T1 item 11)".
- `sg13g2-sram.signoff.json` - generated grader output; do not hand-edit. Regenerate from the repo root with:

      uvx --from "klayout-tools==0.9.2" klt signoff --manifest manifests/sg13g2-sram.json \
        --format json > manifests/sg13g2-sram.signoff.json

The T1-T4 checklist is the one bundled with the pinned klayout-tools wheel (not vendored here).

Graded with klayout-tools release `0.9.2`, pinned in `.github/workflows/signoff.yml`. Bump both together.
