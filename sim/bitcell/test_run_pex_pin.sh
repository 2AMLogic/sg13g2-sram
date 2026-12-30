#!/usr/bin/env bash
# The bitcell PEX mint keeps one pin and needs no host klt (issue #412). Replay a
# checked-in extraction so the real run script writes its record without a PDK or
# a fleet submission, in a sandbox with no `klt` on PATH, against a stub `uvx`
# that changes the workflow pin mid-run:
#   1. both PEX stages, the measurement command and the record hold the pin
#      resolved once, up front; the PDK-free extraction is the shared helper's
#      command and the netlist it wrote is the digest the record pins
#   2. an unexpected tool exit from that extraction is exit 6, before the
#      fleet stage
#   3. an envelope that is not not_checked / extract-only is exit 6 likewise
# Run by npm test.
set -uo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
export FIXTURE="$SRC/sim/bitcell/records/20261120T230551Z"
FAILS=0

ok()   { printf 'ok   %s\n' "$1"; }
fail() { printf 'FAIL %s\n' "$1" >&2; FAILS=$((FAILS + 1)); }
check() { # check <description> <expected> <actual>
  if [ "$2" = "$3" ]; then ok "$1"; else fail "$1 (expected '$2', got '$3')"; fi
}
contains() { # contains <description> <file> <fixed string>
  if grep -qF -- "$3" "$2" 2>/dev/null; then ok "$1"; else fail "$1 ('$3' not in $2)"; fi
}
absent() { # absent <description> <path>
  if [ -e "$2" ]; then fail "$1 ($2 exists)"; else ok "$1"; fi
}
jq_is() { # jq_is <description> <jq arguments and filter, ending in the file>
  local d="$1"; shift
  if jq -e "$@" >/dev/null 2>&1; then ok "$d"; else fail "$d (jq $*)"; fi
}

cat > "$TMP/uvx" <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
mkdir -p "$CALLS"
printf '%s\n' "$PEX_KLT" >> "$CALLS/measure-klt"
n="$(find "$CALLS" -name 'call.*' | wc -l)"; n=$((n + 1))
printf '%s\n' "$@" > "$CALLS/call.$n"
extract_only=false
while (( $# )); do
  case "$1" in
    --extract-only) extract_only=true ;;
    -o) netlist=$2; shift ;;
    --envelope-out) envelope=$2; shift ;;
    --outdir) outdir=$2; shift ;;
  esac
  shift
done
if "$extract_only"; then
  cp "$FIXTURE/extract-pdk-free.spice" "$netlist"
  if [[ -n "${STUB_FREE_ENVELOPE:-}" ]]; then
    printf '%s\n' "$STUB_FREE_ENVELOPE" > "$envelope"
  else
    echo '{"status":"not_checked","measurement":{"mode":"extract-only"}}' > "$envelope"
  fi
  printf '  KLT_VERSION: "1.2.4"\n' > "$WORKFLOWS/signoff.yml"
  exit "${STUB_FREE_RC:-4}"
fi

cp "$FIXTURE/extract-parasitic-pdk.spice" "$netlist"
cp "$FIXTURE/pex-envelope.json" "$envelope"
for side in schematic extracted; do
  stage="$outdir/measure/$side/stage-$side"
  mkdir -p "$stage/curves"
  cp "$FIXTURE/measure/measurements-$side.json" "$stage/"
  # run_pex.sh archives these stage outputs without reading their contents.
  touch "$stage/curves/sample.csv" "$stage/"{report-snm.json.gz,report-write.json.gz} \
    "$stage/"{dut.spice,bench_snm.cir,bench_write.cir}
done
STUB
chmod +x "$TMP/uvx"

sandbox() { # sandbox DIR -> a throwaway repo carrying the mint, its sourced helpers, the stub and pin 1.2.3
  local r="$1"
  mkdir -p "$r/bin" "$r/scripts" "$r/.github/workflows" "$r/sim/bitcell" "$r/sim/harness/common" "$r/tmp"
  cp "$SRC/scripts/klt_pin.sh" "$r/scripts/"
  cp "$SRC/sim/bitcell/run_pex.sh" "$SRC/sim/bitcell/pex_free.sh" "$r/sim/bitcell/"
  cp "$SRC/sim/harness/common/"{setup,env,run_klt}.sh "$r/sim/harness/common/"
  cp "$SRC/sim/pdk.json" "$r/sim/"
  cp "$TMP/uvx" "$r/bin/uvx"
  ln -s "$(command -v python3)" "$r/bin/python3"
  printf '  KLT_VERSION: "1.2.3"\n' > "$r/.github/workflows/signoff.yml"
}

# mint NAME [STUB_VAR=VALUE...] -> the mint's exit code in a fresh sandbox $TMP/NAME
# (its output in output/). PATH holds the stub, python3 and the system
# directories only, so no host klt is reachable and only sim_setup --no-klt
# lets the mint run at all.
mint() {
  local r="$TMP/$1" rc=0; shift
  sandbox "$r"
  env PDK_ROOT="$r/pdk" PATH="$r/bin:/usr/bin:/bin" TMPDIR="$r/tmp" \
      WORKFLOWS="$r/.github/workflows" CALLS="$r/calls" "$@" \
      "$r/sim/bitcell/run_pex.sh" > "$r/output" 2>&1 || rc=$?
  printf '%s' "$rc"
}

# normalize DIR < argv-log: the sandbox and its scratch dir are unpredictable;
# everything else in the argv must be exactly the shared helper's command.
normalize() { sed -E "s#$1/sim/build/run\.[A-Za-z0-9]{8}/#<WORK>/#g; s#$1#<ROOT>#g"; }

argv_matches() { # argv_matches <sandbox> <call-file> <expected-file>
  [[ -f "$1/calls/$2" ]] && normalize "$1" < "$1/calls/$2" | diff -u "$3" - >/dev/null
}

cat > "$TMP/expected-free-argv" <<'EXPECTED'
--from
klayout-tools==1.2.3
klt
pex
<ROOT>/layout/bitcell/sg13g2_sram_bitcell_6t.gds
--deck
sg13g2
--extract-only
--reference-netlist
<ROOT>/design/bitcell/bitcell.spice
-o
<WORK>/free.spice
--envelope-out
<WORK>/free-envelope.json
--outdir
<WORK>/free-out
--format
json
EXPECTED

echo "1. one pin for both stages, the measurement command and the record, with no klt on PATH"
R="$TMP/replay"
rc="$(mint replay)"
if PATH="$R/bin:/usr/bin:/bin" command -v klt >/dev/null 2>&1; then
  fail "cannot prove the mint needs no klt: $(PATH="$R/bin:/usr/bin:/bin" command -v klt) is on the test PATH"
else
  ok "no klt on the test PATH"
fi
check "the mint exits 0 with no klt on PATH (sim_setup --no-klt)" 0 "$rc"
[ "$rc" = 0 ] || cat "$R/output" >&2
if argv_matches "$R" call.1 "$TMP/expected-free-argv"; then
  ok "the PDK-free extraction is the shared helper's command, at the pin"
else
  fail "the PDK-free extraction argv differs:"
  [ -f "$R/calls/call.1" ] && normalize "$R" < "$R/calls/call.1" | diff -u "$TMP/expected-free-argv" - >&2
fi
check "the fleet stage runs at the same pin" "$(printf -- '--from\nklayout-tools==1.2.3')" "$(head -2 "$R/calls/call.2" 2>/dev/null)"
check "the measurement command inherits the pin, for both legs" \
  "$(printf 'uvx --from klayout-tools==1.2.3 klt\nuvx --from klayout-tools==1.2.3 klt')" "$(cat "$R/calls/measure-klt" 2>/dev/null)"
check "the workflow pin moved mid-run, after the mint had resolved its own" '  KLT_VERSION: "1.2.4"' "$(cat "$R/.github/workflows/signoff.yml" 2>/dev/null)"
REC="$(find "$R/sim/bitcell/records" -mindepth 1 -maxdepth 1 -type d 2>/dev/null | head -1)"
jq_is "the record holds the pin resolved up front" '.tool.klt_pin == "1.2.3"' "$REC/record.json"
# $sha is jq's variable (set by --arg), so the filter stays single-quoted.
# shellcheck disable=SC2016
jq_is "the record pins the digest of the netlist the helper wrote" \
  --arg sha "$(sha256sum "$FIXTURE/extract-pdk-free.spice" | cut -d' ' -f1)" \
  '.extraction_digests.pdk_free_spice_sha256 == $sha' "$REC/record.json"
if cmp -s "$REC/extract-pdk-free.spice" "$FIXTURE/extract-pdk-free.spice"; then
  ok "the record archives the helper's netlist"
else
  fail "the record does not archive the helper's netlist"
fi

echo "2. an unexpected tool exit from the PDK-free extraction is exit 6, before the fleet stage"
for code in 0 1; do
  R="$TMP/tool-exit-$code"
  rc="$(mint "tool-exit-$code" "STUB_FREE_RC=$code")"
  check "exit $code from klt pex --extract-only stops the mint with 6" 6 "$rc"
  contains "the diagnostic names the tool exit" "$R/output" "exited $code (want 4)"
  absent "the fleet stage never ran" "$R/calls/call.2"
  absent "no record was written" "$(find "$R/sim/bitcell/records" -name record.json 2>/dev/null | head -1)"
done

echo "3. an envelope that is not not_checked / extract-only is exit 6 likewise"
R="$TMP/bad-status"
rc="$(mint bad-status 'STUB_FREE_ENVELOPE={"status":"pass","measurement":{"mode":"extract-only"}}')"
check "a pass envelope from the extract-only run stops the mint with 6" 6 "$rc"
contains "the diagnostic names the status" "$R/output" "AssertionError: pass"
absent "the fleet stage never ran" "$R/calls/call.2"
R="$TMP/bad-mode"
rc="$(mint bad-mode 'STUB_FREE_ENVELOPE={"status":"not_checked","measurement":{"mode":"compare"}}')"
check "a non-extract-only measurement mode stops the mint with 6" 6 "$rc"
contains "the diagnostic names the mode" "$R/output" "AssertionError: compare"
absent "the fleet stage never ran" "$R/calls/call.2"

if [ "$FAILS" -eq 0 ]; then
  echo "all passed"
else
  echo "$FAILS failed" >&2
  exit 1
fi
