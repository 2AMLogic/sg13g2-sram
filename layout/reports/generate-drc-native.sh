#!/usr/bin/env bash
# Mint the PDK-native DRC evidence (issue #388): run both entry decks of the
# PDK's KLayout DRC (ihp-sg13g2.drc and rule_decks/sg13g2_maximal.drc; the rules
# are split between them) on the bitcell, the 2x2 tile and the macro, plus a
# Cnt.f negative control. Findings are recorded as they are: exit 3
# (violations) is an accepted result here, not a failure.
#
# Needs a standalone KLayout >= 0.29.11 and PDK_ROOT holding ihp-sg13g2.
# The committed records were minted with the host klt (a development build;
# each report's provenance.klt_reinstall_spec names the commit). Override with
# KLT=... . Records are append-only: this script refuses to overwrite one, so a
# re-mint after a layout, deck or tool change goes to a new OUT_PREFIX.
#
#     ./layout/reports/generate-drc-native.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
KLT="${KLT:-klt}"
PDK_ROOT="${PDK_ROOT:-$HOME/share/pdk}"
DECKS="$PDK_ROOT/ihp-sg13g2/libs.tech/klayout/tech/drc"
OUT="${OUT_PREFIX:-layout/reports/drc-native}"

for f in "$OUT"-*; do
  [ -e "$f" ] && { echo "FAIL: $f exists; records are append-only (set OUT_PREFIX)"; exit 1; }
done

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

run_drc() { # deck-name deck-file layout report
  local rc=0
  # --max-violations caps the listed markers only; violation_count and
  # rule_counts stay the true totals.
  "$KLT" drc "$3" --engine klayout --deck-file "$2" --deck-var threads=2 \
    --pdk ihp-sg13g2 --pdk-root "$PDK_ROOT" \
    --expect-rule-categories-file "$OUT-$1.categories.txt" \
    --max-violations 200 --timeout-s 3000 --portable-paths --format json -o "$4" >/dev/null || rc=$?
  case "$rc" in
    0 | 3) echo "$4: exit $rc" ;;
    *) echo "FAIL: klt drc exited $rc for $4"; cat "$4" 2>/dev/null || true; exit 1 ;;
  esac
}

for deck in main:ihp-sg13g2.drc maximal:rule_decks/sg13g2_maximal.drc; do
  name="${deck%%:*}" file="$DECKS/${deck#*:}"
  # The rule list the deck declares on an empty layout; each report asserts it,
  # so a rule with no entry in rule_counts was declared and found nothing.
  "$KLT" drc --engine klayout --deck-file "$file" --list-rule-categories \
    --deck-var threads=2 >"$OUT-$name.categories.txt"
  run_drc "$name" "$file" layout/bitcell/sg13g2_sram_bitcell_6t.gds "$OUT-$name-bitcell.json"
  run_drc "$name" "$file" layout/bitcell/sg13g2_sram_bitcell_tile2x2.gds "$OUT-$name-tile2x2.json"
  run_drc "$name" "$file" layout/sram_256x32/macro.gds "$OUT-$name-macro.json"
done

uv run --with klayout python3 layout/reports/drc_native_negative_control.py \
  layout/bitcell/sg13g2_sram_bitcell_6t.gds "$TMP/bitcell_cnt_f.gds"
run_drc maximal "$DECKS/rule_decks/sg13g2_maximal.drc" "$TMP/bitcell_cnt_f.gds" \
  "$OUT-maximal-negctl.json"
python3 -I - "$OUT-maximal-negctl.json" "$OUT-maximal-bitcell.json" <<'PYEOF'
import json, sys

bad, good = (json.load(open(p))["rule_counts"] for p in sys.argv[1:3])
if not bad.get("Cnt.f") or good.get("Cnt.f"):
    sys.exit(f"FAIL: negative control: Cnt.f scratch={bad.get('Cnt.f')} committed={good.get('Cnt.f')}")
print(f"PASS: Cnt.f flags the scratch copy ({bad['Cnt.f']}), not the committed bitcell")
PYEOF
