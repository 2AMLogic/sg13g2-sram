#!/usr/bin/env bash
# Run both native PDK decks on the bitcell, 2x2 tile and pin-routed macro
# (#388, #395). Both decks must pass all three layouts. A displaced bitcell
# contact must trigger Cnt.f in the maximal deck.
#
# Needs a standalone KLayout >= 0.29.11 and PDK_ROOT holding ihp-sg13g2.
# Use the native-report klt revision from #388 and PR #400 unless KLT names an
# executable. The expected categories come from the checked-in PR #400 lists.
# MACRO_GDS selects an archived GDS for a raw replay including any findings.
#
#     OUT_PREFIX="$(mktemp -d)/drc-native" ./layout/reports/generate-drc-native.sh
#     ./layout/reports/generate-drc-native.sh --check
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
if [[ -n "${KLT:-}" ]]; then
  K=("$KLT")
else
  K=(uv run --with 'klayout-tools @ git+https://github.com/2AMLogic/klayout-tools@9ff9a5764e1a851bc813c0cbf17bd64e9a45ee85' --with klayout==0.30.14 klt)
fi
PDK_ROOT="${PDK_ROOT:-$HOME/share/pdk}"
DECKS="$PDK_ROOT/ihp-sg13g2/libs.tech/klayout/tech/drc"
OUT="${OUT_PREFIX:-layout/reports/drc-native-pin-routed}"
MACRO="${MACRO_GDS:-layout/sram_256x32/pin-routed-native/macro.gds}"
CATEGORIES=layout/reports/drc-native-395

# Validate committed evidence without needing a PDK installation or KLayout.
if [[ ${1:-} == --check ]]; then
  python3 -I - "$OUT" "$CATEGORIES" "$MACRO" <<'PYEOF'
import hashlib
import json
from pathlib import Path
import sys

out, historical, macro = sys.argv[1:]
designs = {"macro": macro, "bitcell": "layout/bitcell/sg13g2_sram_bitcell_6t.gds",
           "tile2x2": "layout/bitcell/sg13g2_sram_bitcell_tile2x2.gds"}
for deck in ("main", "maximal"):
    reference = json.loads(Path(f"{historical}-{deck}-macro.json").read_text())["provenance"]["deck"]
    categories = Path(f"{historical}-{deck}.categories.txt").read_text().splitlines()
    layouts = list(designs)
    if deck == "maximal":
        layouts.append("negctl")
    for name in layouts:
        path = Path(f"{out}-{deck}-{name}.json")
        report = json.loads(path.read_text())
        coverage = report["coverage_assertion"]
        prov = report["provenance"]
        if (report["engine"] != "klayout" or prov["deck"]["content_hash"] != reference["content_hash"]
                or prov["deck"].get("tree", {}).get("content_hash") != reference.get("tree", {}).get("content_hash")
                or prov["deck"]["options"] != reference["options"] or not coverage["satisfied"]
                or sorted(coverage["expected_names"]) != sorted(categories)
                or sorted(coverage["observed_names"]) != sorted(categories)
                or report["coverage"]["nothing_checked"] or report["coverage"]["rules_skipped"]):
            sys.exit(f"FAIL: incomplete coverage or unexpected deck in {path}")
        if name == "negctl":
            if report["status"] != "violations" or not report["rule_counts"].get("Cnt.f"):
                sys.exit(f"FAIL: {path} did not detect the displaced contact")
            continue
        digest = hashlib.sha256(Path(designs[name]).read_bytes()).hexdigest()
        if (prov["input"]["content_hash"] != "sha256:" + digest or report["status"] != "clean"
                or report["violation_count"] or report["rule_counts"]):
            sys.exit(f"FAIL: {path} does not record a clean run on {designs[name]}")
print("PASS: native reports match all three layouts, both category sets and the Cnt.f control")
PYEOF
  exit
fi

for f in "$OUT"-*; do
  [ -e "$f" ] && { echo "FAIL: $f exists; records are append-only (set OUT_PREFIX)"; exit 1; }
done

# Keep the defective GDS in scratch, so portable paths identify it as an
# external input. Stage the reports on the output filesystem for atomic links.
TMP="$(mktemp -d)"
STAGE=""
trap 'rm -rf -- "$TMP" "$STAGE"' EXIT
STAGE="$(mktemp -d "$(dirname "$OUT")/.drc-native.XXXXXXXX")"

run_drc() { # deck-name deck-file layout report
  local rc=0
  # --max-violations caps the listed markers only; violation_count and
  # rule_counts stay the true totals.
  "${K[@]}" drc "$3" --engine klayout --deck-file "$2" --deck-var threads=2 \
    --pdk ihp-sg13g2 --pdk-root "$PDK_ROOT" \
    --expect-rule-categories-file "$CATEGORIES-$1.categories.txt" \
    --max-violations 200 --timeout-s 3000 --portable-paths --format json -o "$4" >/dev/null || rc=$?
  case "$rc" in
    0 | 3) echo "$4: exit $rc" ;;
    *) echo "FAIL: klt drc exited $rc for $4"; cat "$4" 2>/dev/null || true; exit 1 ;;
  esac
}

for deck in main:ihp-sg13g2.drc maximal:rule_decks/sg13g2_maximal.drc; do
  name="${deck%%:*}" file="$DECKS/${deck#*:}"
  run_drc "$name" "$file" layout/bitcell/sg13g2_sram_bitcell_6t.gds "$STAGE/run-$name-bitcell.json"
  run_drc "$name" "$file" layout/bitcell/sg13g2_sram_bitcell_tile2x2.gds "$STAGE/run-$name-tile2x2.json"
  run_drc "$name" "$file" "$MACRO" "$STAGE/run-$name-macro.json"
done

uv run --with klayout==0.30.12 python3 layout/reports/drc_native_negative_control.py \
  layout/bitcell/sg13g2_sram_bitcell_6t.gds "$TMP/bitcell_cnt_f.gds"
run_drc maximal "$DECKS/rule_decks/sg13g2_maximal.drc" "$TMP/bitcell_cnt_f.gds" \
  "$STAGE/run-maximal-negctl.json"
python3 -I - "$STAGE/run-maximal-negctl.json" "$STAGE/run-maximal-bitcell.json" <<'PYEOF'
import json, sys

bad, good = (json.load(open(p))["rule_counts"] for p in sys.argv[1:3])
if not bad.get("Cnt.f") or good.get("Cnt.f"):
    sys.exit(f"FAIL: negative control: Cnt.f scratch={bad.get('Cnt.f')} committed={good.get('Cnt.f')}")
print(f"PASS: Cnt.f flags the scratch copy ({bad['Cnt.f']}), not the committed bitcell")
PYEOF

# Publish after both decks and the control finish, so a failed engine run can
# be retried with the same prefix. Keep raw findings when replaying an archive.
if [[ -z ${MACRO_GDS:-} ]]; then
  OUT_PREFIX="$STAGE/run" "$ROOT/layout/reports/generate-drc-native.sh" --check
fi
for staged in "$STAGE"/run-*.json; do
  destination="$OUT-${staged##*/run-}"
  ln "$staged" "$destination"
done
