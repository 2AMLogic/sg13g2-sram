#!/usr/bin/env bash
# Change both workflows between PEX stages. Replay a checked-in extraction so
# the real run script writes its record without a PDK or a fleet submission.
set -euo pipefail
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ROOT="$(mktemp -d)"
trap 'rm -rf "$ROOT"' EXIT
cd "$ROOT"
mkdir -p bin scripts .github/workflows sim/{bitcell,harness/common}
cp "$SRC/scripts/klt_pin.sh" scripts/
cp "$SRC/sim/bitcell/run_pex.sh" sim/bitcell/
cp "$SRC/sim/harness/common/"{setup,env,run_klt}.sh sim/harness/common/
cp "$SRC/sim/pdk.json" sim/
printf '  KLT_VERSION: "1.2.3"\n' > .github/workflows/signoff.yml
cp .github/workflows/{signoff,ci}.yml

export WORKFLOWS="$ROOT/.github/workflows" CALLS="$ROOT/calls"
export FIXTURE="$SRC/sim/bitcell/records/20261120T230551Z"
cat > bin/uvx <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$1 $2 $3 $4" "$PEX_KLT" >> "$CALLS"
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
  echo '{"status":"not_checked","measurement":{"mode":"extract-only"}}' > "$envelope"
  printf '  KLT_VERSION: "1.2.4"\n' > "$WORKFLOWS/signoff.yml"
  cp "$WORKFLOWS/"{signoff,ci}.yml
  exit 4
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
# sim_setup checks for a host klt on PATH. A run using it must fail.
printf '#!/bin/sh\nexit 1\n' > bin/klt
chmod +x bin/{uvx,klt}
PDK_ROOT="$ROOT/pdk" PATH="$ROOT/bin:$PATH" sim/bitcell/run_pex.sh > "$ROOT/output" 2>&1 || {
  cat "$ROOT/output" >&2
  exit 1
}

diff -u - "$CALLS" <<'EXPECTED'
--from klayout-tools==1.2.3 klt pex
uvx --from klayout-tools==1.2.3 klt
--from klayout-tools==1.2.3 klt pex
uvx --from klayout-tools==1.2.3 klt
EXPECTED
jq -e '.tool.klt_pin == "1.2.3"' sim/bitcell/records/*/record.json >/dev/null
echo "ok   both PEX stages, the measurement command and record use the initial pin"
