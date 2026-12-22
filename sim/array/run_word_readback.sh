#!/usr/bin/env bash
# run_word_readback.sh -- full-word write and neighbor readback through the macro port (#373).
#
# Batch fleet only (`klt sim --backend batch`, `--wait-for-capacity 600`; no local grid fallback).
# The bench is the whole macro (8192 cells): one corner is hours of engine time, so the campaign
# is phased and each phase names its record directory (`records/<UTC>/`, append-only):
#
#   pilot [--wait]     Create the record. Submit the integration pilot at mos_tt/1.20V/25C on the
#                      fleet's simlong profile (7200 s ceiling): the 500 ps cap against a 50 ps cap
#                      at the default tolerances (d500, d50) and at RELAXED_OPTIONS (r500, r50).
#                      Submitted with --submit-only, so the jobs outlive this client; a later
#                      `collect` reads them by job id. `pilot <record> [--wait]` submits only the
#                      variants a capacity refusal left unsubmitted in that record. Exit 7 unless
#                      every job was submitted.
#   collect <record>  --job-status every pilot job (saved under receipts/). Exit 7 while one is
#                      still pending or running. When all are terminal, --attach to each, reduce,
#                      and write pilot.json: the campaign configuration the pilot validated, or
#                      `decision: needed`.
#   grid <record>     request_word_grid.json (45 corners) and request_word_negctl.json (the 0.15 um
#                      weak-driver control) at the validated configuration, one `klt sim
#                      --batch-set`, resumed from the record's work/ when a session was cut off.
#                      Refuses without a validated pilot.json. Set KLT_WALL_S to bound this session's
#                      wait; the shard jobs keep running and the next `grid` resumes.
#   assemble <record> word_readback.json, negctl_word.json, record.json, SUMMARY.md.
#
# Usage:  sim/array/run_word_readback.sh pilot [<record>] [--wait]
#         sim/array/run_word_readback.sh <collect|grid|assemble> <record-dir>
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "${HERE}/../harness/common/setup.sh"
sim_setup --post word_readback.py

# klt_redact_json: a klt receipt or status document on stdin -> stdout with the fleet bucket
# (an account id) replaced, as klt_redact_bucket does for stderr. The job id, which the record
# needs to re-attach, is untouched.
klt_redact_json() { sed -E 's#s3://[^ /]+#s3://<bucket>#g; s#("bucket": )"[^"]*"#\1"<bucket>"#'; }

PILOT_LABELS=(d500 d50 r500 r50)
MEMBERS=(word_grid negctl_word)
GRID_IN_FLIGHT="${KLT_GRID_IN_FLIGHT:-2}"

usage() {
  echo "usage: ${0##*/} pilot | <collect|grid|assemble> <record-dir>" >&2
  exit 2
}

phase="${1:-}"
shift || true
case "${phase}" in
  pilot)
    if [[ -n "${1:-}" && "${1}" != "--wait" ]]; then
      [[ -f "${1}/requests/request_pilot_d500.json" ]] || { echo "${0##*/}: ${1} is not a readback record" >&2; exit 2; }
      REC="$1"
      shift
      WORK="$(mktemp -d)"
      # shellcheck disable=SC2064
      trap 'rm -rf "${WORK}"' EXIT
    else
      "${REPO}/design/netlist.sh" --check bitcell/bitcell column/column >/dev/null \
        || { echo "${0##*/}: a design/ netlist drifted from its schematic" >&2; exit 5; }
      "${POST[@]}" gen-bench "${REPO}/design/macro/macro.spice" "${HERE}/bench_word.cir" --check \
        || { echo "${0##*/}: bench_word.cir is stale (regenerate: word_readback.py gen-bench)" >&2; exit 5; }
      new_record "${HERE}/records" requests reports receipts
      "${POST[@]}" pilot-requests "${REC}"
      echo "${0##*/}: record ${REC}"
    fi
    pending=()
    for label in "${PILOT_LABELS[@]}"; do
      [[ -s "${REC}/receipts/pilot_${label}/submit.json" ]] || pending+=("${label}")
    done
    for label in "${pending[@]}"; do
      req="${REC}/requests/request_pilot_${label}.json"
      mkdir -p "${REC}/receipts/pilot_${label}"
      rc=0
      klt sim "${req}" --backend batch --submit-only --wait-for-capacity 600 \
        -o "${WORK}/pilot_${label}" --format json \
        > "${WORK}/${label}.submit.json" 2> "${WORK}/${label}.stderr" || rc=$?
      klt_redact_bucket < "${WORK}/${label}.stderr" > "${REC}/receipts/pilot_${label}/submit.stderr"
      if [[ "${rc}" -eq 0 ]] && job="$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["job_id"])' \
          "${WORK}/${label}.submit.json" 2>/dev/null)"; then
        klt_redact_json < "${WORK}/${label}.submit.json" > "${REC}/receipts/pilot_${label}/submit.json"
        cp "${WORK}/pilot_${label}"/batch-receipt*.json "${REC}/receipts/pilot_${label}/" 2>/dev/null || true
        echo "${0##*/}: pilot ${label}: job ${job}"
      else
        echo "${0##*/}: pilot ${label} was not submitted (klt sim exit ${rc}); no local fallback:" >&2
        tail -5 "${REC}/receipts/pilot_${label}/submit.stderr" >&2
      fi
    done
    for label in "${PILOT_LABELS[@]}"; do
      [[ -s "${REC}/receipts/pilot_${label}/submit.json" ]] || exit 7
    done
    if [[ "${1:-}" == "--wait" ]]; then "$0" collect "${REC}"; fi
    ;;
  collect)
    [[ $# -eq 1 ]] || usage
    REC="$1"
    [[ -f "${REC}/requests/request_pilot_d500.json" ]] || { echo "${0##*/}: ${REC} is not a readback record" >&2; exit 2; }
    running=0
    for label in "${PILOT_LABELS[@]}"; do
      rdir="${REC}/receipts/pilot_${label}"
      job="$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["job_id"])' "${rdir}/submit.json")"
      klt sim --job-status "${job}" --format json | klt_redact_json > "${rdir}/status.json"
      state="$(python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d["state"] if d["terminal"] else "running:" + d["state"])' "${rdir}/status.json")"
      echo "${0##*/}: pilot ${label}: job ${job} ${state}, $(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["elapsed_seconds"])' "${rdir}/status.json") s"
      [[ "${state}" == running:* ]] && running=1
    done
    [[ "${running}" -eq 0 ]] || { echo "${0##*/}: a pilot job is still running; collect again later" >&2; exit 7; }
    for label in "${PILOT_LABELS[@]}"; do
      rdir="${REC}/receipts/pilot_${label}"
      job="$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["job_id"])' "${rdir}/submit.json")"
      mkdir -p "${WORK}/pilot_${label}"
      cp "${rdir}"/batch-receipt*.json "${WORK}/pilot_${label}/" 2>/dev/null || true
      rc=0
      klt sim "${REC}/requests/request_pilot_${label}.json" --backend batch --attach "${job}" \
        -o "${WORK}/pilot_${label}" --report-out "${REC}/reports/pilot_${label}.json.gz" --format json \
        > "${WORK}/${label}.out" 2> "${WORK}/${label}.stderr" || rc=$?
      klt_redact_bucket < "${WORK}/${label}.stderr" > "${rdir}/attach.stderr"
      # Exit 3 (a failed check) and 4 (an errored corner: a timeout is a result) both leave a report.
      if [[ "${rc}" -ne 0 && "${rc}" -ne 3 && "${rc}" -ne 4 ]] || [[ ! -s "${REC}/reports/pilot_${label}.json.gz" ]]; then
        echo "${0##*/}: pilot ${label} (job ${job}) could not be collected (klt sim exit ${rc}); no local fallback:" >&2
        tail -5 "${rdir}/attach.stderr" >&2
        exit 6
      fi
    done
    "${POST[@]}" pilot-verdict "${REC}"
    python3 -I - "${REC}/pilot.json" <<'PY'
import json, sys
p = json.load(open(sys.argv[1]))
for c in p["comparisons"]:
    print(f"{c['candidate']} against {c['reference']}: {c['status']} "
          f"(max |dQ| {c['max_abs_delta_v']} V over {c['pins_compared']} pins) {'; '.join(c['reasons'])}")
sel = p["campaign"]["selected"]
print("campaign configuration:", f"{sel['label']} ({sel['image_profile']}, {sel['timeout_s']} s)" if sel else p["campaign"]["decision"])
PY
    ;;
  grid)
    [[ $# -eq 1 ]] || usage
    REC="$1"
    RESUME=()
    if compgen -G "${REC}/work/campaign/*/*/batch-shards.json" >/dev/null || compgen -G "${REC}/work/campaign/*/batch-shards.json" >/dev/null; then
      RESUME=(--resume)
    fi
    "${POST[@]}" grid-requests "${REC}"
    WAIT=()
    [[ -n "${KLT_WALL_S:-}" ]] && WAIT=(timeout --signal=INT "--kill-after=60" "${KLT_WALL_S}")
    mkdir -p "${REC}/work" "${REC}/receipts"
    rc=0
    "${WAIT[@]}" klt sim --batch-set "${RESUME[@]}" \
      "${REC}/requests/request_word_grid.json" \
      "${REC}/requests/request_word_negctl.json" \
      --max-in-flight "${GRID_IN_FLIGHT}" --capacity-retries 4 --retry-interrupted 2 --wait-for-capacity 600 \
      -o "${REC}/work/campaign" --format json \
      > "${WORK}/campaign.json" 2> "${WORK}/campaign.stderr" || rc=$?
    klt_redact_bucket < "${WORK}/campaign.stderr" > "${REC}/reports/campaign.stderr"
    cp "${WORK}/campaign.json" "${REC}/reports/campaign.json"
    python3 -I - "${REC}" "${WORK}/campaign.json" "${MEMBERS[@]}" <<'PY'
import gzip, json, shutil, sys
from pathlib import Path
rec, agg = sys.argv[1], sys.argv[2]
Path(rec, "receipts").mkdir(exist_ok=True)
for member in sys.argv[3:]:
    receipts = sorted(Path(rec, "work/campaign", member).glob("batch-receipt*.json"))
    if receipts:
        dest = Path(rec, "receipts", member)
        dest.mkdir(exist_ok=True)
        for path in receipts:
            shutil.copyfile(path, dest / path.name)
try:
    reports = {m["request"]: m for m in json.load(open(agg)).get("requests", [])}
except (OSError, ValueError):
    reports = {}
for member in sys.argv[3:]:
    entry = next((m for r, m in reports.items() if r.endswith(f"request_{member}.json")), None)
    if entry and entry.get("report"):
        with open(entry["report"], "rb") as src, gzip.open(Path(rec, "reports", f"{member}.json.gz"), "wb") as dst:
            shutil.copyfileobj(src, dst)
PY
    # Exit 0 = all pass, 3 = a measurement limit failed, 4 = an errored corner: results.
    if [[ "${rc}" -ne 0 && "${rc}" -ne 3 && "${rc}" -ne 4 ]]; then
      echo "${0##*/}: klt sim --batch-set failed (exit ${rc}); batch error, no local fallback:" >&2
      tail -5 "${REC}/reports/campaign.stderr" >&2
      [[ "${rc}" -eq 124 || "${rc}" -eq 130 ]] && echo "${0##*/}: rerun \`$0 grid ${REC}\` to resume" >&2
      exit 6
    fi
    "$0" assemble "${REC}"
    ;;
  assemble)
    [[ $# -eq 1 ]] || usage
    REC="$1"
    WORK="$(mktemp -d)"
    # shellcheck disable=SC2064
    trap 'rm -rf "${WORK}"' EXIT
    "${POST[@]}" assemble-record "${REC}" "$(basename "${REC}")"
    echo "${0##*/}: wrote ${REC}/record.json and ${REC}/SUMMARY.md"
    ;;
  *)
    usage
    ;;
esac
