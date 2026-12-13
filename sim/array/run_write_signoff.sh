#!/usr/bin/env bash
# run_write_signoff.sh -- deterministic SRAM write signoff evidence campaign (#358).
#
# Runs on the batch fleet (`klt sim --backend batch`, `--wait-for-capacity 600`; no local grid fallback):
#   1. Extracted-XC0 write-waveform capture at mos_tt/1.20V/27C and mos_fs/1.08V/-40C (both polarities).
#   2. Paired stiff- vs loaded-complement trip sweeps (25 mV grid + 2 mV diagnostic) at TT and FS,
#      45-corner deterministic write grid + 0.15 um weak-driver control, and 45-corner shared-PRE_B access bench
#      with half-select retention & unselected BL min measurements -- all with staged model inputs verified on workers.
#   3. Writes an append-only record under sim/array/records/<UTC>/.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "${HERE}/../harness/common/setup.sh"
sim_setup --post write_signoff.py

"${REPO}/design/netlist.sh" --check bitcell/bitcell column/column >/dev/null \
  || { echo "run_write_signoff.sh: a design/ netlist drifted from its schematic" >&2; exit 5; }
python3 -I "${HERE}/array_post.py" gen-access "${REPO}/design/macro/macro.spice" "${HERE}/bench_access.cir" --check \
  || { echo "run_write_signoff.sh: bench_access.cir is stale (regenerate: array_post.py gen-access)" >&2; exit 5; }

new_record "${HERE}/records" benches requests reports waveforms

"${POST[@]}" gen-pex-bench "${REC}"
"${POST[@]}" make-grid-requests "${REC}"

# Phase 1: extracted-XC0 write waveforms (TT 1.20V 27C and FS 1.08V -40C)
rc=0
klt sim "${REC}/requests/request_pex_waveforms.json" --backend batch --wait-for-capacity 600 \
  -o "${WORK}/pex_waveforms" --report-out "${REC}/reports/pex_waveforms.json.gz" --format json \
  > "${WORK}/pex_waveforms.out" 2> "${WORK}/pex_waveforms.stderr" || rc=$?
_klt_finish pex_waveforms "${REC}/reports/pex_waveforms.json.gz" "${rc}" 1 "klt sim pex_waveforms"

"${POST[@]}" process-pex-waveforms "${REC}/reports/pex_waveforms.json.gz" "${REC}"

# Phase 2: paired trip sweeps (TT/FS, 25 mV + 2 mV), 45-corner write grid, weak-driver control, 45-corner access grid
rc=0
klt sim --batch-set \
  "${REC}/requests/request_paired_trip_tt.json" \
  "${REC}/requests/request_paired_trip_fs.json" \
  "${REC}/requests/request_paired_fine_tt.json" \
  "${REC}/requests/request_paired_fine_fs.json" \
  "${REC}/requests/request_negctl_write.json" \
  "${REC}/requests/request_write_grid.json" \
  "${REC}/requests/request_access_grid.json" \
  --max-in-flight 3 --capacity-retries 4 --retry-interrupted 2 --wait-for-capacity 600 \
  -o "${WORK}/campaign" --format json \
  > "${REC}/reports/campaign.json" 2> "${WORK}/campaign.stderr" || rc=$?
_klt_finish campaign "${REC}/reports/campaign.json" "${rc}" 1 "klt sim --batch-set campaign"

python3 -I - "${REC}" <<'PY'
import gzip, json, shutil, sys
rec = sys.argv[1]
agg = json.load(open(f"{rec}/reports/campaign.json"))
mapping = {
    "request_paired_trip_tt.json": "paired_trip_tt",
    "request_paired_trip_fs.json": "paired_trip_fs",
    "request_paired_fine_tt.json": "paired_fine_tt",
    "request_paired_fine_fs.json": "paired_fine_fs",
    "request_negctl_write.json": "negctl_write",
    "request_write_grid.json": "write_grid",
    "request_access_grid.json": "access_grid",
}
seen = set()
for m in agg.get("requests", []):
    req = m.get("request", "")
    if m.get("error") or not m.get("report"):
        sys.exit(f"run_write_signoff.sh: {req}: {m.get('error')}")
    for suffix, name in mapping.items():
        if req.endswith(suffix):
            with open(m["report"], "rb") as src, gzip.open(f"{rec}/reports/{name}.json.gz", "wb") as dst:
                shutil.copyfileobj(src, dst)
            seen.add(name)
missing = sorted(set(mapping.values()) - seen)
if missing:
    sys.exit(f"run_write_signoff.sh: missing reports from batch set: {missing}")
PY

"${POST[@]}" assemble-record "${REC}" "${STAMP}"
echo "run_write_signoff.sh: wrote ${REC}/record.json and ${REC}/SUMMARY.md"
