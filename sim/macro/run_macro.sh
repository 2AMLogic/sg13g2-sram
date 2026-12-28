#!/usr/bin/env bash
# run_macro.sh -- the three macro figures spec/area-pulse-power-decision.md records with no pass
# threshold, over the spec's 45 corners (spec/sram.md): minimum clock pulse (a CLK-high and a
# CLK-low width sweep), read and write energy per access, and standby leakage per stored pattern.
#
# Usage:  sim/macro/run_macro.sh [--typical] [--probe]
#         sim/macro/run_macro.sh --only KIND [KIND ...] --carry <record-dir>
#   --typical   one corner (mos_tt, 1.20 V, 25 C) instead of the 45-corner grid (debug probe).
#   --probe     deck validation only: every bench at that one corner for 3 ns, one request per
#               bench, exercising each measurement form the real requests use; writes no record.
#   --reprocess   with --carry <record-dir>: simulate nothing; post-process that record's six reports
#               into a new record (for a post-processor fix).
#   --only K ...  run only these kinds (pulse_high pulse_low energy leak_zeros leak_one1 leak_ones)
#               and take every other kind's report unchanged from --carry <record-dir>, a record
#               of this script: for re-running the grids a bench fix invalidated without
#               repeating the valid ones. record.json lists the carried reports.
#
# Steps:
#   1. design/netlist.sh --check for bitcell and column; bench_access.cir and the six generated
#      benches match design/macro/macro.spice (the energy bench is bench_access.cir itself).
#   2. The batch fleet, one group at a time so the groups fit the fleet's vCPU budget: the CLK-high
#      sweep, the CLK-low sweep, then energy with the three leakage patterns. Six `klt sim`
#      requests, each with --wait-for-capacity 600 and batch.capacity_wait_s 600, split into jobs
#      of 15 corners (three per request) so a job's corners all run at once.
#   3. records/<UTC>/ (append-only): reports, artifacts (shard maps, for --resume), per-figure
#      verdicts, record.json.
#
# Controls recorded in record.json (no pass threshold is applied to any figure): the sweeps'
# smallest grid width must fail at every corner (the pass criteria can fail); every energy access
# must have completed (the access bench's own checks); every leakage corner must be in the standby
# state (CLK high, CENL high, ACT low) when measured.
#
# Backend: batch only (`--backend batch`); a failed submit exits 6 and never falls back to a local
# run. Exit 0 iff every request produced a report, no corner is errored and the controls hold.
# Failing widths and unmeasured corners are RECORDED, not hidden.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "${HERE}/../harness/common/setup.sh"
sim_setup --post macro_post.py
TYPICAL=()
PROBE=0
REPROCESS=0
ONLY=()
CARRY=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --typical) TYPICAL=(--typical); shift ;;
    --probe) PROBE=1; shift ;;
    --reprocess) REPROCESS=1; shift ;;
    --only)
      shift
      while [[ $# -gt 0 && "$1" != --* ]]; do ONLY+=("$1"); shift; done
      [[ ${#ONLY[@]} -gt 0 ]] || { echo "run_macro.sh: --only needs at least one kind" >&2; exit 2; }
      ;;
    --carry) CARRY="${2:-}"; shift 2 ;;
    *) echo "run_macro.sh: unknown argument '$1'" >&2; exit 2 ;;
  esac
done
KINDS=(pulse_high pulse_low energy leak_zeros leak_one1 leak_ones)
for k in ${ONLY[@]+"${ONLY[@]}"}; do
  [[ " ${KINDS[*]} " == *" ${k} "* ]] || { echo "run_macro.sh: --only: unknown kind '${k}'" >&2; exit 2; }
done
if [[ ${#ONLY[@]} -gt 0 ]]; then
  [[ -n "${CARRY}" ]] || { echo "run_macro.sh: --only needs --carry <record-dir> for the other kinds' reports" >&2; exit 2; }
elif [[ -n "${CARRY}" && "${REPROCESS}" != 1 ]]; then
  echo "run_macro.sh: --carry is only used with --only" >&2; exit 2
fi
RUN=(${ONLY[@]+"${ONLY[@]}"})
[[ ${#ONLY[@]} -eq 0 && "${REPROCESS}" != 1 ]] && RUN=("${KINDS[@]}")
if [[ "${REPROCESS}" == 1 && ( -z "${CARRY}" || ${#ONLY[@]} -gt 0 ) ]]; then
  echo "run_macro.sh: --reprocess needs --carry <record-dir> and no --only" >&2; exit 2
fi
# fleet capacity policy: every submit waits out a capacity refusal (2am#6872) instead of failing
KLT_CAPACITY_WAIT_S=600

"${REPO}/design/netlist.sh" --check bitcell/bitcell column/column >/dev/null \
  || { echo "run_macro.sh: a design/ netlist drifted from its schematic (regenerate: design/README.md)" >&2; exit 5; }
python3 -I "${HERE}/../array/array_post.py" gen-access "${REPO}/design/macro/macro.spice" "${HERE}/../array/bench_access.cir" --check \
  || { echo "run_macro.sh: bench_access.cir is stale (regenerate: array_post.py gen-access)" >&2; exit 5; }
for k in "${KINDS[@]}"; do
  "${POST[@]}" gen "${k}" "${REPO}/design/macro/macro.spice" "${HERE}/bench_${k}.cir" --check \
    || { echo "run_macro.sh: bench_${k}.cir is stale (regenerate: macro_post.py gen ${k})" >&2; exit 5; }
done

# run_klt_wait <request> <name> [tolerate_exit4]: run_klt's policy (run_klt.sh, _klt_finish) with
# the capacity wait and the artifacts kept under the record, so a sharded run that lost shards to a
# capacity refusal can be finished with
#   klt sim <request> --backend batch --resume -o <same artifacts dir> --report-out <same report>
run_klt_wait() {
  local req="$1" name="$2" tolerate4="${3:-0}" rc=0
  klt sim "${req}" --backend batch --wait-for-capacity "${KLT_CAPACITY_WAIT_S}" -o "${REC}/artifacts/${name}" \
    --report-out "${REC}/reports/${name}.json.gz" --format json \
    > "${WORK}/${name}.out" 2> "${WORK}/${name}.stderr" || rc=$?
  _klt_finish "${name}" "${REC}/reports/${name}.json.gz" "${rc}" "${tolerate4}" "klt sim ${name}"
  # klt's completion record is a second copy of the report (about 650 kB per request); the report is the evidence
  rm -f "${REC}/artifacts/${name}/batch-complete.json"
}

# run_group <kind> ...: the kinds' requests on the fleet at the same time, one process each.
run_group() {
  local k p rc=0
  local pids=()
  for k in "$@"; do
    ( run_klt_wait "${REQ[$k]}" "${k}" 1 ) & pids+=("$!")
  done
  for p in "${pids[@]}"; do wait "${p}" || rc=$?; done
  [[ "${rc}" -eq 0 ]] || { echo "run_macro.sh: a request of the group ($*) failed (exit ${rc})" >&2; exit 6; }
}

declare -A REQ

if [[ "${PROBE}" == 1 ]]; then
  WORK="$(mktemp -d)"
  # shellcheck disable=SC2064
  trap 'rm -rf "${WORK}"; rm -f "${HERE}"/.req_probe_*.$$.json' EXIT
  for k in "${KINDS[@]}"; do
    "${POST[@]}" request "${k}" "${HERE}/.req_probe_${k}.$$.json" --probe
    REQ[$k]="${HERE}/.req_probe_${k}.$$.json"
  done
  REC="${WORK}/rec"; mkdir -p "${REC}/reports"
  run_group "${KINDS[@]}"
  rc=0
  for k in "${KINDS[@]}"; do
    echo "== probe ${k}"
    python3 -I - "${REC}/reports/${k}.json.gz" <<'PY' || rc=$?
import gzip, json, sys
rep = json.load(gzip.open(sys.argv[1], "rt"))
c = rep["corners"][0]
r = rep["environment"].get("remote", {})
print(f"   report {rep['status']}, corner {c['status']}, {c.get('runtime_s')} s, {r.get('instance_type')} x{r.get('concurrency')}")
for m in c["measurements"]:
    print(f"   {m['name']:10s} {m['status']:12s} {m['value']}")
bad = rep["status"] != "pass" or any(m["status"] not in ("pass", "not_reached") for m in c["measurements"])
sys.exit(1 if bad else 0)
PY
  done
  exit "${rc}"
fi

# request names carry the PID: a concurrent run in this checkout neither overwrites nor removes them
# (they stay beside the benches because netlist includes resolve from the request's directory)
SCRATCH=()
for k in "${KINDS[@]}"; do SCRATCH+=(--scratch ".req_${k}.$$.json"); done
new_record "${SCRATCH[@]}" "${HERE}/records" reports artifacts
for k in "${RUN[@]}"; do
  "${POST[@]}" request "${k}" "${HERE}/.req_${k}.$$.json" "${TYPICAL[@]}"
  REQ[$k]="${HERE}/.req_${k}.$$.json"
done
CARRIED=()
if [[ ${#ONLY[@]} -gt 0 || "${REPROCESS}" == 1 ]]; then
  for k in "${KINDS[@]}"; do
    [[ " ${ONLY[*]} " == *" ${k} "* ]] && continue
    [[ -s "${CARRY}/reports/${k}.json.gz" ]] || { echo "run_macro.sh: --carry ${CARRY} has no report for ${k}" >&2; exit 2; }
    "${POST[@]}" check "${k}" "${CARRY}/reports/${k}.json.gz" "${TYPICAL[@]}" \
      || { echo "run_macro.sh: --carry ${CARRY}: the ${k} report cannot be used" >&2; exit 2; }
    cp "${CARRY}/reports/${k}.json.gz" "${REC}/reports/"
    [[ -f "${CARRY}/reports/${k}.stderr" ]] && cp "${CARRY}/reports/${k}.stderr" "${REC}/reports/"
    CARRIED+=("${k}")
  done
fi

# --- the grids: one group at a time (see the header) ----------------------------------------------
group() { local k; for k in "$@"; do [[ " ${RUN[*]} " == *" ${k} "* ]] && printf '%s\n' "${k}"; done; }
G=(); for k in $(group pulse_high); do G+=("$k"); done; [[ ${#G[@]} -gt 0 ]] && run_group "${G[@]}"
G=(); for k in $(group pulse_low); do G+=("$k"); done; [[ ${#G[@]} -gt 0 ]] && run_group "${G[@]}"
G=(); for k in $(group energy leak_zeros leak_one1 leak_ones); do G+=("$k"); done; [[ ${#G[@]} -gt 0 ]] && run_group "${G[@]}"

# --- post-process and record --------------------------------------------------------------------
for k in "${KINDS[@]}"; do
  "${POST[@]}" check "${k}" "${REC}/reports/${k}.json.gz" "${TYPICAL[@]}" \
    || { echo "run_macro.sh: the ${k} report is incomplete or of the wrong kind; nothing is aggregated" >&2; exit 1; }
done
"${POST[@]}" pulse "${REC}/reports/pulse_high.json.gz" high grid > "${REC}/pulse_high.json"
"${POST[@]}" pulse "${REC}/reports/pulse_low.json.gz" low grid > "${REC}/pulse_low.json"
for p in zeros one1 ones; do
  "${POST[@]}" leak "${REC}/reports/leak_${p}.json.gz" grid > "${REC}/leak_${p}.json"
done
"${POST[@]}" energy "${REC}/reports/energy.json.gz" "${REC}/reports/leak_zeros.json.gz" "${REC}/reports/leak_one1.json.gz" grid \
  > "${REC}/energy.json"

PDKTAG="$(pdk_release_tag)"
# carried exceptions that still hold are kept; an unexplained report/tree mismatch publishes nothing
"${POST[@]}" exceptions "${REC}" "${CARRY}" ${CARRIED[@]+"${CARRIED[@]}"} > "${WORK}/exceptions.json" \
  || { echo "run_macro.sh: no record.json written" >&2; exit 1; }
python3 -I - "${REC}" "${STAMP}" "${PDKTAG}" "${TYPICAL[*]:-}" "${CARRY}" "${CARRIED[*]:-}" "${WORK}/exceptions.json" "${KINDS[@]}" <<'PY'
import gzip, json, sys
rec, stamp, pdktag, typical = sys.argv[1:5]
carry, carried = sys.argv[5], sys.argv[6].split()
exceptions = json.load(open(sys.argv[7]))
kinds = sys.argv[8:]
L = lambda n: json.load(open(f"{rec}/{n}.json"))
R = lambda k: json.load(gzip.open(f"{rec}/reports/{k}.json.gz", "rt"))
hi, lo, en = L("pulse_high"), L("pulse_low"), L("energy")
lk = {p: L(f"leak_{p}") for p in ("zeros", "one1", "ones")}
def rows(d, key):
    return [(c[key], c["corner_id"]) for c in d["corners"] if isinstance(c.get(key), (int, float))]
def rng(d, key):
    v = rows(d, key)
    if not v:
        return {"min": None, "max": None, "measured_corners": 0, "unmeasured_corners": d["unmeasured_corners"]}
    return {"min": min(v), "max": max(v), "measured_corners": len(v), "unmeasured_corners": d["unmeasured_corners"]}
def at(d, key, corner):
    return next((c.get(key) for c in d["corners"] if c["corner_id"] == corner), None)
def no_width(d):
    return [c["corner_id"] for c in d["corners"] if c.get("min_pulse_ns") is None and not c.get("error")]
def ref_wl(d):
    return {"min": min(v), "max": max(v)} if (v := [c["reference"]["wl_width_ns"] for c in d["corners"]
                                                 if c.get("reference") and isinstance(c["reference"].get("wl_width_ns"), (int, float))]) else {"min": None, "max": None}
CAND = "mos_ff/1.320V/125C"                 # the record's candidate worst leakage corner
engine, jobs, runtimes, instances = {}, {}, {}, set()
for k in kinds:
    rep = R(k)
    r = rep["environment"].get("remote", {})
    fleet = r.get("fleet") or [r]           # a split run reports one block per job under fleet[]
    jobs[k] = [f.get("job_id") for f in fleet if f.get("job_id")]
    instances |= {f.get("instance_type") for f in fleet if f.get("instance_type")}
    rt = [c["runtime_s"] for c in rep["corners"] if c.get("runtime_s") is not None]
    runtimes[k] = {"min_s": min(rt), "max_s": max(rt)} if rt else {"min_s": None, "max_s": None}
    engine = {"version_banner": rep["environment"].get("engine_build", {}).get("version_banner"),
              "runner_klt_version": fleet[0].get("runner_klt_version"), "client_klt_version": fleet[0].get("client_klt_version")}
leak = {}
for p, d in lk.items():
    v = rows(d, "standby_power_nw")
    leak[p] = {"max_nw": max(v) if v else None, "min_nw": min(v) if v else None, "corners_measured": len(v),
               "candidate_worst_corner_nw": at(d, "standby_power_nw", CAND), "unmeasured_corners": d["unmeasured_corners"],
               "standby_current_a": rng(d, "standby_current_a")}
all_max = [(m["max_nw"][0], m["max_nw"][1], p) for p, m in leak.items() if m["max_nw"]]
small_fail = all(not w["pass"] for c in hi["corners"] for w in c.get("per_width", [])[:1])
# the low sweep's narrowest points have invalid stimulus (macro_post.stimulus_valid): where the minimum is the first
# valid width nothing shows a failure below it, and that is listed rather than counted as a control
lo_no_fail = [c["corner_id"] for c in lo["corners"] if c.get("min_pulse_ns") is not None and c.get("at_grid_lower_end")]
acc_ok = all(c.get("access_pass") for c in en["corners"])
sb_ok = all(c.get("in_standby_state") for d in lk.values() for c in d["corners"])
out = {
  "stamp": stamp, "kind": "simulated", "pdk_release_tag": pdktag,
  "scope": "typical point only (--typical)" if typical else "45 corners: 5 process x 3 supply x 3 temperature (spec/sram.md)",
  "dut_scope": "the representative macro of sim/array/bench_access.cir: real address latch, control, row decoder, data latch and out "
               "latch (32-bit banks), bit slice 0 (2 bit-line pairs x 128 cells, precharge, mux, sense amp, write driver), the other "
               "31 I/O as load only (31 dummy slices on private bit lines, 62 bitcells on the selected wordline); one rail; schematic "
               "level, no wire parasitics. Not the whole 256 x 32 array: the cells of the other 31 bit slices are not in it.",
  "commands": {k: f"sim/macro/run_macro.sh: klt sim sim/macro/.req_{k}.json --backend batch --wait-for-capacity 600 "
                  f"(request: python3 -I sim/macro/macro_post.py request {k} <out.json>; bench sim/macro/bench_{k}.cir; "
                  f"report reports/{k}.json.gz)" for k in kinds},
  "engine": dict(engine, instance_types=sorted(x for x in instances if x), batch_job_ids=jobs, corner_runtime=runtimes),
  "minimum_clock_pulse": {
    "definition": hi["definition"], "grid_ns": hi["grid_ns"], "margin_bench_write_pulse_ns": 1.0,
    "clk_high": dict(rng(hi, "min_pulse_ns"), other_phase_ns=hi["other_phase_ns"],
                     per_polarity={"write1_read1": rng(hi, "min_pulse_write1_read1_ns"), "write0_read0": rng(hi, "min_pulse_write0_read0_ns")},
                     non_monotonic_corners=[c["corner_id"] for c in hi["corners"] if c.get("non_monotonic_polarities")],
                     corners_without_a_passing_width=no_width(hi),
                     reference_read_failed_corners=[c["corner_id"] for c in hi["corners"] if c.get("pass_at_reference") is False],
                     wordline_width_at_min_ns=rng(hi, "wl_width_at_min_ns"), wordline_width_at_reference_ns=ref_wl(hi)),
    "clk_low": dict(rng(lo, "min_pulse_ns"), other_phase_ns=lo["other_phase_ns"],
                    per_polarity={"write1_read1": rng(lo, "min_pulse_write1_read1_ns"), "write0_read0": rng(lo, "min_pulse_write0_read0_ns")},
                    non_monotonic_corners=[c["corner_id"] for c in lo["corners"] if c.get("non_monotonic_polarities")],
                    corners_without_a_passing_width=no_width(lo),
                    reference_read_failed_corners=[c["corner_id"] for c in lo["corners"] if c.get("pass_at_reference") is False],
                    wordline_width_at_min_ns=rng(lo, "wl_width_at_min_ns"), wordline_width_at_reference_ns=ref_wl(lo)),
  },
  "energy_per_access": {
    "definition": en["definition"], "window_ns": en["window_ns"], "lead_ns": en["lead_ns"],
    "read_energy_j": rng(en, "read_energy_j"), "write_energy_j": rng(en, "write_energy_j"),
    "output_load": "none: Q[0..31] carry no load beyond the out latch (the monitors are voltage sources)",
    "access_checks_failed_corners": [c["corner_id"] for c in en["corners"] if c.get("access_pass") is False],
  },
  "standby_leakage": {
    "definition": lk["zeros"]["definition"], "window_ns": lk["zeros"]["window_ns"], "per_pattern": leak,
    "measured_maximum": {"power_nw": max(all_max)[0], "corner": max(all_max)[1], "pattern": max(all_max)[2]} if all_max else None,
    "candidate_worst_corner": CAND,
  },
  "carried_reports": {k: f"{carry}/reports/{k}.json.gz, copied unchanged by run_macro.sh --carry" for k in carried},
  "clk_low_corners_with_no_failure_at_a_valid_narrower_width": lo_no_fail,
  "controls": {"smallest_high_sweep_width_fails_at_every_corner": small_fail,
               "energy_accesses_completed": acc_ok, "leakage_corners_in_standby_state": sb_ok},
  "not_established": ["whole-macro (32 bit slice) energy and leakage", "Monte Carlo", "parasitic-extracted timing and power",
                      "wire RC on wordline and bit lines", "a pulse grid finer than ratio 1.2 (each polarity every second point)",
                      "output-load dependence"],
}
if exceptions:
    out["closure_exceptions"] = exceptions
json.dump(out, open(f"{rec}/record.json", "w"), indent=2); open(f"{rec}/record.json", "a").write("\n")
print(json.dumps(out, indent=2))
ok = all(out["controls"].values()) and not any(d["unmeasured_corners"] for d in (hi, lo, en, *lk.values()))
sys.exit(0 if ok else 1)
PY
