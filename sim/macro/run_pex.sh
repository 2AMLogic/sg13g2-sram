#!/usr/bin/env bash
# Paired full-macro margins and access timing on the item 4 GDS. See pex/README.md.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=sim/harness/common/setup.sh
source "${HERE}/../harness/common/setup.sh"
sim_setup --no-klt
# shellcheck source=scripts/klt_pin.sh
source "${REPO}/scripts/klt_pin.sh"

mode="${1:-}"
export MACRO_PEX_RESUME=0
case "$mode:$#" in
  prepare:1|pilot:1|grid:1)
    new_record "$HERE/pex/records"
    ;;
  pilot:2|grid:2)
    REC="$(realpath "$2")"
    [[ -f "$REC/campaign.json" ]] || { echo "expected a resumable campaign at $REC" >&2; exit 2; }
    MACRO_PEX_RESUME=1
    new_work
    ;;
  replay:2)
    original="$(realpath "$2")"
    [[ -s "$original/record.json" ]] || { echo "expected a macro PEX record directory" >&2; exit 2; }
    new_work
    REC="$WORK/replay"
    mkdir "$REC"
    ;;
  *) echo "usage: ${0##*/} prepare | pilot [RECORD] | grid [RECORD] | replay RECORD" >&2; exit 2 ;;
esac

if [[ "$mode" == pilot || "$mode" == grid ]]; then
  exec {record_lock}<"$REC"
  flock -n "$record_lock" || { echo "campaign already running at $REC" >&2; exit 7; }
  [[ ! -e "$REC/record.json" ]] || { echo "campaign already finalized at $REC" >&2; exit 2; }
  echo "Campaign directory: $REC" >&2
  printf 'To resume an interrupted run, use %q %q %q\n' "$HERE/run_pex.sh" "$mode" "$REC" >&2
fi

cd "$REPO"
export MACRO_PEX_RECORD="$REC" MACRO_PEX_WORK="$WORK" MACRO_PEX_MODE="$mode"
pin="$(signoff_klt_pin)"
KLT=(uvx --from "klayout-tools==$pin" --with klayout==0.30.12 klt)
PY=(uv run --no-project --with "klayout-tools==$pin" --with klayout==0.30.12 python -I)
tool="sim/macro/pex/campaign.py"
"${PY[@]}" "$tool" check "$WORK"

gds=layout/sram_256x32/pin-routed/macro.gds
socket=layout/sram_256x32/pin-routed/macro.socket.json
pins="$(jq -er '[.pins[].name] | join(",")' "$socket")"
export MACRO_PEX_GRID=grid
if [[ "$mode" == pilot ]]; then MACRO_PEX_GRID=pilot; fi
if [[ "$mode" == replay ]]; then MACRO_PEX_GRID="$(jq -er .grid "$original/record.json")"; fi
if [[ "$mode" == prepare || "$mode" == replay ]]; then
  flags=(--extract-only)
  export MACRO_PEX_MODE=prepare
else
  # Four sequential benches per leg, with up to fifteen waves of three jobs
  # each in the grid. The unit timeout is enforced by the Batch worker.
  flags=(--backend batch --measure-command "${PY[*]} $tool leg" --measure-timeout-s 604800)
fi

# Boundary text is on Metal3/Metal5. Omitting repeated cell-local M1 and poly
# names gives distinct physical nets distinct names during coupling extraction.
rc=0
"${KLT[@]}" pex "$gds" --reference-netlist design/macro/macro.spice --top macro \
  --deck sg13g2 --pdk ihp-sg13g2 --pdk-root "$PDK_ROOT" --pins "$pins" \
  --label-layer metal0=none --label-layer poly=none "${flags[@]}" \
  -o "$WORK/macro.spice" --outdir "$WORK/pex" --format json \
  --envelope-out "$WORK/envelope.json" > /dev/null || rc=$?
[[ -s "$WORK/envelope.json" ]] || { echo "macro PEX exited $rc without an envelope" >&2; exit 1; }
gzip -nc "$WORK/envelope.json" > "$REC/pex-envelope.json.gz"
case "$MACRO_PEX_MODE:$rc" in
  prepare:4|pilot:[034]|grid:[034]) ;;
  *) echo "macro PEX exited $rc; see $REC" >&2; exit 1 ;;
esac
"${PY[@]}" "$tool" record

if [[ "$mode" == replay ]]; then
  "${PY[@]}" "$tool" replay "$original"
else
  echo "Macro PEX record: $REC"
fi
if [[ "$mode" == pilot || "$mode" == grid ]]; then exit "$rc"; fi
