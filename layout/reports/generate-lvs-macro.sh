#!/usr/bin/env bash
# Full-macro LVS of the pin-routed GDS against design/macro/macro.spice (issue #30).
# Run from anywhere:   ./layout/reports/generate-lvs-macro.sh
#
# 1. klt lvs extracts the unmodified GDS with the released sg13g2 deck, the bitcell black-boxed
#    (layout.abstract_cells), and keeps the netlist (options.keep_extracted).
# 2. klt lvs compares that netlist with the schematic (the report: lvs-macro.json).
# The bitcell itself is compared once (lvs-macro-bitcell.json), the flat extraction verifies the six devices of every
# in-place bitcell and their peripheral connections. Two deliberate opens on scratch copies must each give `mismatch`.
#
# These runs use klayout-tools 0.10.14, not the 0.9.2 signoff pin: 0.9.2 has neither
# layout.abstract_cell_pins nor options.derive_net_anchors (layout/README.md, "Macro LVS"). The pinned 0.9.2
# still runs `lvs --check` and `signoff` on the reports, and mints the bitcell report and the census extraction. Step 1 is separate from step 2 because the compare on the
# in-memory extraction reaches no verdict, while the same compare on the kept netlist takes seconds.
# About 15 minutes on a loaded 16-core host.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
source scripts/klt_pin.sh
VERSION=0.10.14
ENGINE=0.30.14
KLT=(uvx --from "klayout-tools==$VERSION" --with "klayout==$ENGINE" klt)
PY=(uv run --no-project --with "klayout-tools==$VERSION" --with "klayout==$ENGINE" python3 layout/reports/lvs_macro.py)
OUT=layout/reports
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

"${PY[@]}" prepare "$WORK"

extract() { # case
  local rc=0
  "${KLT[@]}" lvs "$WORK/$1/extract-request.json" --format json > "$WORK/$1/extract.json" || rc=$?
  # 4 = inconclusive (the one-second compare); 0 / 3 if it finished anyway. The netlist is what we want.
  [[ "$rc" == 0 || "$rc" == 3 || "$rc" == 4 ]] || { cat "$WORK/$1/extract.json" >&2; return 1; }
  [[ -s "$WORK/$1/.klt/lvs/macro.spice" ]]
}

compare() { # case netlist report expected-exit
  local rc=0
  "${PY[@]}" compare-request "$WORK/$1/compare-request.json" "$2"
  timeout 1800 "${KLT[@]}" lvs "$WORK/$1/compare-request.json" --format json > "$3" || rc=$?
  [[ "$rc" == "$4" ]] || { echo "FAIL: $1 compare exited $rc, want $4" >&2; return 1; }
}

extract intact
cp "$WORK/intact/.klt/lvs/macro.spice" "$OUT/macro-lvs-extracted.spice"
compare intact "$OUT/macro-lvs-extracted.spice" "$OUT/lvs-macro.json" 0

# The bitcell report and the census's flat extraction run at the signoff pin and its deck.
PIN="$(signoff_klt_pin)"
PINNED=(uvx --from "klayout-tools==$PIN" --with "klayout==0.30.12" klt)

"${PINNED[@]}" lvs "{\"layout\":{\"file\":\"$ROOT/layout/bitcell/sg13g2_sram_bitcell_6t.gds\",\"deck\":\"sg13g2\",\
\"top\":\"sg13g2_sram_bitcell_6t\"},\"reference\":{\"netlist\":\"$ROOT/design/macro/macro.spice\",\"top\":\"bitcell\",\
\"form\":\"subckt-call\"},\"options\":{\"anchor_top_level_pins\":true}}" --format json > "$OUT/lvs-macro-bitcell.json"

"${PINNED[@]}" extract --deck sg13g2 --top macro layout/sram_256x32/pin-routed/macro.gds \
  -o "$WORK/flat.spice" --format json > "$WORK/flat.json"
"${PY[@]}" census "$WORK/flat.spice" "$OUT/macro-lvs-extracted.spice" > "$WORK/census.json"

for case in clk-pin wordline; do
  extract "$case"
  compare "$case" "$WORK/$case/.klt/lvs/macro.spice" "$WORK/$case/lvs.json" 3
done

"${PY[@]}" record "$WORK"
python3 -I layout/reports/lvs_macro.py check

signoff_klt_at "$PIN" lvs --check "$OUT/lvs-macro.json"
signoff_klt_at "$PIN" lvs --check "$OUT/lvs-macro-bitcell.json"
"${KLT[@]}" lvs --check "$OUT/lvs-macro.json" --rerun
echo "reports written to $OUT"
