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
#                      variants without a launch receipt after checking saved inputs.
#                      Exit 7 unless every job was submitted.
#   collect <record>  --job-status every pilot job (saved under receipts/). Exit 7 while one is
#                      still pending or running. Once all jobs are terminal or confirmed reclaimed,
#                      attach to the available jobs and write pilot.json with a validated configuration or
#                      `decision: needed`.
#   grid <record>     request_word_grid.json (45 corners) and request_word_negctl.json (the 0.15 um
#                      weak-driver control) at the validated configuration, one `klt sim
#                      --batch-set`, resumed from the record's work/ when a session was cut off.
#                      Refuses without a validated pilot.json. Set KLT_WALL_S to bound this session's
#                      wait; the shard jobs keep running and the next `grid` resumes.
#                      A finalized record needs no further submission. Holds the record lock (exit 7
#                      if another session has it).
#   assemble <record> Write word_readback.json, negctl_word.json, record.json and SUMMARY.md
#                      under the same record lock as grid (exit 7 if busy).
#
# Usage:  sim/array/run_word_readback.sh pilot [<record>] [--wait]
#         sim/array/run_word_readback.sh <collect|grid|assemble> <record-dir>
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "${HERE}/../harness/common/setup.sh"
phase="${1:-}"
shift || true
lock_record() {
  # Lock the directory itself so the lock follows the record without an archive file.
  exec {record_lock}<"${REC}"
  flock -n "${record_lock}" || {
    echo "${0##*/}: could not lock record ${REC}" >&2
    exit 7
  }
}

# Lock before reading campaign evidence or checking finalization.
# A finalized record is a no-op even on a host without the simulator or PDK.
if [[ ( "${phase}" == grid || "${phase}" == assemble ) && $# -eq 1 ]]; then
  REC="$1"
  [[ -d "${REC}" ]] || { echo "${0##*/}: no record directory at ${REC}" >&2; exit 2; }
  lock_record
  if [[ "${phase}" == grid && -s "${REC}/record.json" ]]; then
    echo "${0##*/}: ${REC} already has a finalized record"
    exit 0
  fi
fi
sim_setup --post word_readback.py

# klt_redact_json: a klt receipt or status document on stdin -> stdout with the fleet bucket
# (an account id) replaced, as klt_redact_bucket does for stderr. The job id, which the record
# needs to re-attach, is untouched.
klt_redact_json() { sed -E 's#s3://[^ /]+#s3://<bucket>#g; s#("bucket": )"[^"]*"#\1"<bucket>"#'; }

PILOT_LABELS=(d500 d50 r500 r50)
GRID_IN_FLIGHT="${KLT_GRID_IN_FLIGHT:-2}"

new_scratch() {
  WORK="$(mktemp -d "$@")"
  trap 'rm -rf "${WORK}"' EXIT
}

usage() {
  echo "usage: ${0##*/} pilot | <collect|grid|assemble> <record-dir>" >&2
  exit 2
}

case "${phase}" in
  pilot)
    if [[ -n "${1:-}" && "${1}" != "--wait" ]]; then
      [[ -f "${1}/requests/request_pilot_d500.json" ]] || { echo "${0##*/}: ${1} is not a readback record" >&2; exit 2; }
      REC="$1"
      shift
      lock_record
      new_scratch
    else
      "${REPO}/design/netlist.sh" --check bitcell/bitcell column/column >/dev/null \
        || { echo "${0##*/}: a design/ netlist drifted from its schematic" >&2; exit 5; }
      "${POST[@]}" gen-bench "${REPO}/design/macro/macro.spice" "${HERE}/bench_word.cir" --check \
        || { echo "${0##*/}: bench_word.cir is stale (regenerate: word_readback.py gen-bench)" >&2; exit 5; }
      new_record "${HERE}/records" requests reports receipts
      lock_record
      "${POST[@]}" pilot-requests "${REC}"
      echo "${0##*/}: record ${REC}"
    fi
    pending=()
    for label in "${PILOT_LABELS[@]}"; do
      job="$("${POST[@]}" pilot-job "${REC}" "${label}")"
      [[ -n "${job}" ]] || pending+=("${label}")
    done
    if [[ "${#pending[@]}" -gt 0 ]]; then
      "${POST[@]}" check-pilot-requests "${REC}"
    fi
    incomplete=0
    for label in "${pending[@]}"; do
      req="${REC}/requests/request_pilot_${label}.json"
      rdir="${REC}/receipts/pilot_${label}"
      mkdir -p "${rdir}"
      rc=0
      # KLT writes its launch receipt here before returning stdout. Preserve it
      # even when this process exits before it can archive the submit response.
      klt sim "${req}" --backend batch --submit-only --wait-for-capacity 600 \
        -o "${rdir}" --format json \
        > "${WORK}/${label}.submit.json" 2> "${WORK}/${label}.stderr" || rc=$?
      klt_redact_bucket < "${WORK}/${label}.stderr" > "${rdir}/submit.stderr"
      if [[ "${rc}" -ne 0 ]]; then
        echo "${0##*/}: pilot ${label} submit response interrupted or failed (klt sim exit ${rc}):" >&2
        tail -5 "${rdir}/submit.stderr" >&2
        incomplete=1
        continue
      fi
      if python3 -I -c 'import json,sys; assert json.load(open(sys.argv[1]))["job_id"]' \
          "${WORK}/${label}.submit.json" 2>/dev/null; then
        klt_redact_json < "${WORK}/${label}.submit.json" > "${rdir}/.submit.json.tmp"
        mv "${rdir}/.submit.json.tmp" "${rdir}/submit.json"
      fi
      job="$("${POST[@]}" pilot-job "${REC}" "${label}")"
      if [[ -z "${job}" ]]; then
        echo "${0##*/}: pilot ${label} returned no job receipt" >&2
        incomplete=1
        continue
      fi
      echo "${0##*/}: pilot ${label}: job ${job}"
    done
    [[ "${incomplete}" -eq 0 ]] || exit 7
    exec {record_lock}<&-
    if [[ "${1:-}" == "--wait" ]]; then "$0" collect "${REC}"; fi
    ;;
  collect)
    [[ $# -eq 1 ]] || usage
    REC="$1"
    [[ -f "${REC}/requests/request_pilot_d500.json" ]] || { echo "${0##*/}: ${REC} is not a readback record" >&2; exit 2; }
    lock_record
    declare -A jobs
    for label in "${PILOT_LABELS[@]}"; do
      job="$("${POST[@]}" pilot-job "${REC}" "${label}")"
      [[ -n "${job}" ]] || { echo "${0##*/}: pilot ${label} has no submitted job; rerun pilot ${REC}" >&2; exit 7; }
      jobs["${label}"]="${job}"
    done
    # Stage on the record filesystem so publishing a checked status is an atomic rename.
    new_scratch "${REC}/.collect.XXXXXXXX"
    running=0
    attach=()
    for label in "${PILOT_LABELS[@]}"; do
      rdir="${REC}/receipts/pilot_${label}"
      job="${jobs[${label}]}"
      klt sim --job-status "${job}" --format json | klt_redact_json > "${WORK}/status.json"
      observation="$(python3 -I - "${WORK}/status.json" "${job}" "${label}" <<'PY_STATUS'
import json, sys

path, job, label = sys.argv[1:]
with open(path) as saved:
    status = json.load(saved)
if status.get("job_id") != job:
    sys.exit(f"pilot {label}: status response does not identify job {job}")
state, terminal = status["state"], status["terminal"]
if not isinstance(state, str) or not state or not isinstance(terminal, bool):
    sys.exit(f"pilot {label}: invalid state or terminal flag for job {job}")
# KLT leaves terminal=false on a Spot reclamation even after the worker is gone.
if state == "interrupted" and (status.get("detail") or "").startswith("spot reclamation notice received"):
    action = "reclaimed"
else:
    action = "attach" if terminal else "pending"
print(action, f"{state}, {status['elapsed_seconds']} s")
PY_STATUS
)"
      mv "${WORK}/status.json" "${rdir}/status.json"
      read -r action summary <<< "${observation}"
      echo "${0##*/}: pilot ${label}: job ${job} ${summary} (${action})"
      case "${action}" in
        attach) attach+=("${label}") ;;
        pending) running=1 ;;
      esac
    done
    [[ "${running}" -eq 0 ]] || { echo "${0##*/}: a pilot job is still running; collect again later" >&2; exit 7; }
    # Stage the reports: pilot-verdict publishes them only once all of them verify.
    stage="${WORK}/stage"
    mkdir -p "${stage}/reports"
    for label in "${PILOT_LABELS[@]}"; do
      report="${REC}/reports/pilot_${label}.json.gz"
      if [[ -f "${report}" ]]; then cp "${report}" "${stage}/reports/"; fi
    done
    for label in "${attach[@]}"; do
      rdir="${REC}/receipts/pilot_${label}"
      job="${jobs[${label}]}"
      mkdir -p "${WORK}/pilot_${label}"
      cp "${rdir}"/batch-receipt*.json "${WORK}/pilot_${label}/" 2>/dev/null || true
      rc=0
      klt sim "${REC}/requests/request_pilot_${label}.json" --backend batch --attach "${job}" \
        -o "${WORK}/pilot_${label}" --report-out "${WORK}/pilot_${label}.json.gz" --format json \
        > "${WORK}/${label}.out" 2> "${WORK}/${label}.stderr" || rc=$?
      klt_redact_bucket < "${WORK}/${label}.stderr" > "${rdir}/attach.stderr"
      # Exit 3 (a failed check) and 4 (an errored corner: a timeout is a result) both leave a report.
      if [[ "${rc}" -ne 0 && "${rc}" -ne 3 && "${rc}" -ne 4 ]] || [[ ! -s "${WORK}/pilot_${label}.json.gz" ]]; then
        echo "${0##*/}: pilot ${label} (job ${job}) could not be collected (klt sim exit ${rc}); no local fallback:" >&2
        tail -5 "${rdir}/attach.stderr" >&2
        exit 6
      fi
      mv "${WORK}/pilot_${label}.json.gz" "${stage}/reports/"
    done
    "${POST[@]}" pilot-verdict "${REC}" "${stage}"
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
    # The single-corner control can submit before the nominal grid has a shard map.
    if compgen -G "${REC}/work/campaign/*/*/batch-shards.json" >/dev/null ||
       compgen -G "${REC}/work/campaign/*/batch-shards.json" >/dev/null ||
       compgen -G "${REC}/work/campaign/*/batch-receipt*.json" >/dev/null; then
      RESUME=(--resume)
    fi
    "${POST[@]}" grid-requests "${REC}" "${RESUME[@]}"
    capacity_retries="$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["batch"]["capacity_retries"])' \
      "${REC}/requests/request_word_grid.json")"
    # Staged on the record filesystem so publishing is a rename.
    new_scratch "${REC}/.grid.XXXXXXXX"
    stage="${WORK}/stage"
    WAIT=()
    [[ -n "${KLT_WALL_S:-}" ]] && WAIT=(timeout --signal=INT "--kill-after=60" "${KLT_WALL_S}")
    mkdir -p "${REC}/work" "${REC}/reports" "${stage}/reports" "${stage}/receipts"
    for member in word_grid negctl_word; do
      if [[ -d "${REC}/receipts/${member}" ]]; then cp -R "${REC}/receipts/${member}" "${stage}/receipts/"; fi
    done
    rc=0
    "${WAIT[@]}" klt sim --batch-set \
      "${REC}/requests/request_word_grid.json" \
      "${REC}/requests/request_word_negctl.json" \
      "${RESUME[@]}" --max-in-flight "${GRID_IN_FLIGHT}" --capacity-retries "${capacity_retries}" --retry-interrupted 2 --wait-for-capacity 600 \
      -o "${REC}/work/campaign" --format json \
      > "${WORK}/campaign.json" 2> "${WORK}/campaign.stderr" || rc=$?
    klt_redact_bucket < "${WORK}/campaign.stderr" > "${REC}/reports/campaign.stderr"
    # Exit 0 = all pass, 3 = a measurement limit failed, 4 = an errored corner: results.
    if [[ "${rc}" -ne 0 && "${rc}" -ne 3 && "${rc}" -ne 4 ]]; then
      echo "${0##*/}: klt sim --batch-set failed (exit ${rc}); batch error, no local fallback:" >&2
      tail -5 "${REC}/reports/campaign.stderr" >&2
      [[ "${rc}" -eq 124 || "${rc}" -eq 130 ]] && echo "${0##*/}: rerun \`$0 grid ${REC}\` to resume" >&2
      exit 6
    fi
    python3 -I - "${REC}" "${WORK}/campaign.json" "${stage}" <<'PY'
import gzip, json, shutil, sys
from pathlib import Path
rec = Path(sys.argv[1])
campaign_path = Path(sys.argv[2])
stage = Path(sys.argv[3])
campaign = json.loads(campaign_path.read_text())
reports = {Path(m["request"]).stem: m.get("report") for m in campaign["requests"]}
members = {"request_word_grid": "word_grid", "request_word_negctl": "negctl_word"}
for stem in members:
    if not reports.get(stem) or not Path(reports[stem]).is_file():
        sys.exit(f"run_word_readback.sh: missing batch report for {stem}.json")
for stem, member in members.items():
    with open(reports[stem], "rb") as src, gzip.open(stage / "reports" / f"{member}.json.gz", "wb") as dst:
        shutil.copyfileobj(src, dst)
    member_dir = rec / "work/campaign" / stem
    for path in member_dir.rglob("batch-receipt*.json"):
        dest = stage / "receipts" / member / path.relative_to(member_dir)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
shutil.copyfile(campaign_path, stage / "reports/campaign.json")
PY
    # Assembly verifies the staged evidence and publishes it only on success.
    "${POST[@]}" assemble-record "${REC}" "$(basename "${REC}")" "${stage}"
    echo "${0##*/}: wrote ${REC}/record.json and ${REC}/SUMMARY.md"
    ;;
  assemble)
    [[ $# -eq 1 ]] || usage
    REC="$1"
    "${POST[@]}" assemble-record "${REC}" "$(basename "${REC}")"
    echo "${0##*/}: wrote ${REC}/record.json and ${REC}/SUMMARY.md"
    ;;
  *)
    usage
    ;;
esac
