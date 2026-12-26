#!/usr/bin/env bash
# Tests for attest/mint.sh's local_only detection (issue #211) and its item 2
# --input mint (issue #375).
# Runs mint.sh from a temporary copy of the repo with `uvx` stubbed to record
# its argument vector, so nothing is minted and no fleet job is submitted.
#   ./attest/test_mint.sh
set -uo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
FAILS=0

ok()   { printf 'ok   %s\n' "$1"; }
fail() { printf 'FAIL %s\n' "$1"; FAILS=$((FAILS + 1)); }

mkdir -p "$TMP/bin"
cat >"$TMP/bin/uvx" <<'EOS'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"$STUB_LOG"
# Behave like a successful mint: write the -o target.
while [ "$#" -gt 0 ]; do
  if [ "$1" = "-o" ]; then echo '{"minted":true}' >"$2"; fi
  shift
done
EOS
chmod +x "$TMP/bin/uvx"

# fresh_root NAME -> sets R to a fresh copy with attest/, scripts/klt_pin.sh and signoff.yml.
fresh_root() {
  R="$TMP/$1"
  mkdir -p "$R/attest" "$R/scripts" "$R/.github/workflows"
  cp "$SRC/attest/mint.sh" "$R/attest/"
  cp "$SRC/scripts/klt_pin.sh" "$R/scripts/"
  cp "$SRC/.github/workflows/signoff.yml" "$R/.github/workflows/"
  : >"$TMP/stub.log"
  export STUB_LOG="$TMP/stub.log"
}

run_mint() { # item [PATH override]
  PATH="${2:-$TMP/bin:$PATH}" "$R/attest/mint.sh" "$1" >"$TMP/out" 2>&1
}

run_mint_item2() { # HASH (run_mint's second slot is a PATH override)
  PATH="$TMP/bin:$PATH" "$R/attest/mint.sh" 2 "$1" >"$TMP/out" 2>&1
}

calls() { wc -l <"$STUB_LOG" | tr -d ' '; }

# 1. pretty and compact inventories both pass --skip-local-only (item 9 layout)
for form in pretty compact; do
  fresh_root "i9-$form"
  cp "$SRC/attest/item9.json" "$R/attest/"
  echo '{"old":true}' >"$R/attest/item9.envelope.json"
  [ "$form" = compact ] && jq -c . "$SRC/attest/item9.json" >"$R/attest/item9.json"
  if run_mint 9 && grep -q -- '--skip-local-only' "$STUB_LOG"; then
    ok "item 9 $form: --skip-local-only passed"
  else fail "item 9 $form: flag missing"; fi
done

# 2. compact inventory with no envelope refuses before the stub runs
fresh_root i9-noenv
jq -c . "$SRC/attest/item9.json" >"$R/attest/item9.json"
if ! run_mint 9 && [ "$(calls)" = 0 ] && [ ! -e "$R/attest/item9.envelope.json" ]; then
  ok "item 9 compact, no envelope: refused, no stub call"
else fail "item 9 compact, no envelope: did not refuse"; fi

# 3. item 1 (nested markers, compact) and item 10 (no-marker control)
fresh_root i1
jq -c . "$SRC/attest/item1.json" >"$R/attest/item1.json"
echo '{"old":true}' >"$R/attest/item1.envelope.json"
if run_mint 1 && grep -q -- '--skip-local-only' "$STUB_LOG"; then
  ok "item 1 compact: flag passed"
else fail "item 1 compact: flag missing"; fi

fresh_root i10
cp "$SRC/attest/item10.json" "$R/attest/"
if run_mint 10 && [ "$(calls)" = 1 ] && ! grep -q -- '--skip-local-only' "$STUB_LOG"; then
  ok "item 10: ordinary mint path, no flag"
else fail "item 10: unexpected arguments"; fi

# 4. false / string "true" are not markers
for v in 'false' '"true"'; do
  fresh_root "i10-$v"
  printf '{"cmds":[{"local_only": %s}]}\n' "$v" >"$R/attest/item10.json"
  if run_mint 10 && ! grep -q -- '--skip-local-only' "$STUB_LOG"; then
    ok "local_only=$v is not a marker"
  else fail "local_only=$v treated as a marker"; fi
done

# 5. malformed / empty inventory, missing parser: nonzero, no stub call,
#    pre-existing envelope untouched
check_refusal() { # label
  if [ "$RC" -ne 0 ] && [ "$(calls)" = 0 ] \
     && [ "$(cat "$R/attest/item9.envelope.json")" = '{"old":true}' ]; then
    ok "$1: refused, no stub call, envelope intact"
  else fail "$1: rc=$RC calls=$(calls)"; fi
}
for bad in 'not json' '' '{"a":'; do
  fresh_root "bad"
  printf '%s' "$bad" >"$R/attest/item9.json"
  echo '{"old":true}' >"$R/attest/item9.envelope.json"
  run_mint 9; RC=$?
  check_refusal "malformed inventory '$bad'"
done

fresh_root nojq
cp "$SRC/attest/item9.json" "$R/attest/"
echo '{"old":true}' >"$R/attest/item9.envelope.json"
# PATH with the stub and only the basic tools, but no jq.
mkdir -p "$TMP/nojq-bin"
for t in bash env cat sed head mktemp rm cp mv dirname wc tr grep; do
  ln -sf "$(command -v "$t")" "$TMP/nojq-bin/$t"
done
cp -p "$TMP/bin/uvx" "$TMP/nojq-bin/uvx"
run_mint 9 "$TMP/nojq-bin"; RC=$?
check_refusal "jq unavailable"
grep -q 'jq is required' "$TMP/out" || fail "jq unavailable: no diagnostic"

# 6. An unparseable signoff pin refuses on the default path and through
#    ATTEST_MINT_CI_WORKFLOW: no stub call
fresh_root pin-unparseable
cp "$SRC/attest/item10.json" "$R/attest/"
printf 'env:\n  KLT_VERSION: ""\n' >"$R/.github/workflows/signoff.yml"
run_mint 10; RC=$?
if [ "$RC" -ne 0 ] && [ "$(calls)" = 0 ] && grep -q 'refusing to mint' "$TMP/out"; then
  ok "unparseable signoff.yml pin: refused, no stub call"
else fail "unparseable signoff.yml pin: rc=$RC calls=$(calls)"; fi

fresh_root pin-bad-hook
cp "$SRC/attest/item10.json" "$R/attest/"
printf 'env:\n  KLT_VERSION: ""\n' >"$R/bad.yml"
ATTEST_MINT_CI_WORKFLOW="$R/bad.yml" run_mint 10; RC=$?
if [ "$RC" -ne 0 ] && [ "$(calls)" = 0 ] && grep -q 'refusing to mint' "$TMP/out"; then
  ok "ATTEST_MINT_CI_WORKFLOW unparseable: refused, no stub call"
else fail "ATTEST_MINT_CI_WORKFLOW unparseable: rc=$RC calls=$(calls)"; fi

# 7. item 2 attests the layout stream, not an inventory: one stub call carrying
#    the pin, --attest 2, --input and the hash given as the second argument
#    (never derived from the committed stream); no --inventory
PIN="$(cd "$SRC" && bash -c 'source scripts/klt_pin.sh && signoff_klt_pin')"
fresh_root i2
mkdir -p "$R/layout/sram_256x32"
cp "$SRC/layout/sram_256x32/macro.gds" "$R/layout/sram_256x32/"
HASH="$(sha256sum -- "$R/layout/sram_256x32/macro.gds")"
HASH="sha256:${HASH%% *}"
if run_mint_item2 "$HASH" && [ "$(calls)" = 1 ] \
   && grep -Fq -- "--from klayout-tools==$PIN klt signoff --attest 2 --input layout/sram_256x32/macro.gds --generator ./layout/reports/generate-macro-bitcell-psd.sh --gds-hash" "$STUB_LOG" \
   && grep -q -- " --regenerated-hash $HASH " "$STUB_LOG" \
   && ! grep -q -- '--inventory' "$STUB_LOG" \
   && [ "$(cat "$R/attest/item2.envelope.json")" = '{"minted":true}' ]; then
  ok "item 2: one pinned --input mint, hash carried, no --inventory"
else fail "item 2: unexpected arguments"; fi

fresh_root i2-candidate-hash
mkdir -p "$R/layout/sram_256x32"
cp "$SRC/layout/sram_256x32/macro.gds" "$R/layout/sram_256x32/"
cp "$SRC/attest/item2.envelope.json" "$R/attest/"
FANOUT_HASH="$(sha256sum -- "$SRC/layout/sram_256x32/fanout/macro.gds")"
if ! run_mint_item2 "sha256:${FANOUT_HASH%% *}" && [ "$(calls)" = 0 ] \
   && cmp -s "$SRC/attest/item2.envelope.json" "$R/attest/item2.envelope.json" \
   && grep -q 'regenerated hash .* does not match layout/sram_256x32/macro.gds' "$TMP/out"; then
  ok "item 2 candidate hash: refused, no stub call, envelope intact"
else fail "item 2 candidate hash: did not reject it without minting"; fi

fresh_root i2-nohash
run_mint 2; RC=$?
if [ "$RC" -eq 2 ] && [ "$(calls)" = 0 ]; then
  ok "item 2 without a hash: usage, no stub call"
else fail "item 2 without a hash: rc=$RC calls=$(calls)"; fi

fresh_root i2-nostream
run_mint_item2 "$HASH"; RC=$?
if [ "$RC" -ne 0 ] && [ "$(calls)" = 0 ] && grep -q 'layout stream not found' "$TMP/out"; then
  ok "item 2 without macro.gds: refused, no stub call"
else fail "item 2 without macro.gds: rc=$RC calls=$(calls)"; fi

# klt takes 'sha256:' plus 64 lowercase hex digits; so does the script
for bad in 'sha256:short' 'sha256:not-hex' 'deadbeef' "sha256:$(printf '%064d' 0 | tr '0-9' 'A-F')"; do
  fresh_root i2-bad-hash
  mkdir -p "$R/layout/sram_256x32"
  : >"$R/layout/sram_256x32/macro.gds"
  run_mint_item2 "$bad"; RC=$?
  if [ "$RC" -ne 0 ] && [ "$(calls)" = 0 ] && [ ! -e "$R/attest/item2.envelope.json" ] \
     && grep -q 'REGENERATED_HASH must be' "$TMP/out"; then
    ok "item 2 malformed hash '$bad': refused, no stub call"
  else fail "item 2 malformed hash '$bad': rc=$RC calls=$(calls)"; fi
done

# the hash argument belongs to item 2 alone
fresh_root i10-extra-arg
cp "$SRC/attest/item10.json" "$R/attest/"
PATH="$TMP/bin:$PATH" "$R/attest/mint.sh" 10 "$HASH" >"$TMP/out" 2>&1; RC=$?
if [ "$RC" -eq 2 ] && [ "$(calls)" = 0 ]; then
  ok "item 10 with a hash argument: usage, no stub call"
else fail "item 10 with a hash argument: rc=$RC calls=$(calls)"; fi

[ "$FAILS" -eq 0 ] && echo "all passed" || { echo "$FAILS failed"; exit 1; }
