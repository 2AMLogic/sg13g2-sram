#!/usr/bin/env bash
# run_write_mc.sh -- driven-column write-margin Monte Carlo pilot (#349) at mos_tt_mismatch / 1.20 V / 27 C.
# Each sample measures both trips on Xw and the driven lows on independently mismatched columns Xc and Xd.
#
# Usage:  sim/array/run_write_mc.sh [--n N] [--negctl-n M] [--skip-netlist-check]      (defaults: 10 and 4: a pilot)
#
# Steps:
#   1. bench_write_mc.cir matches what write_mc.py generates from bench_write.cir; the column netlist matches its schematic.
#   2. One `klt sim --batch-set` of three requests, all with the same seed (batch.capacity_wait_s 600 in each request):
#        main     N samples
#        negctl   M samples, write-driver stacks at 0.15 um (the weakened driver of run_array.sh), same bench and code path
#        repeat   2 samples: must reproduce samples 0 and 1 of main bit for bit (same seed, same samples)
#   3. write_mc.py reduce on each; `klt yield` on the main sample set (combined, write-0, write-1).
#   4. records/<UTC>/ (append-only): reports, reductions, yield reports, record.json.
#
# Backend: batch only; a failed submit exits 6 and never falls back to a local run. `klt yield` needs the native
# extension: run through a throwaway environment (`uvx --from "klayout-tools[yield]"`), never a host tool install.
# Exit 0 iff the run completed, the negative control failed as expected and the repeat reproduced the samples; failing
# samples are RECORDED, not hidden and not a script error.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "${HERE}/../harness/common/setup.sh"
sim_setup --post write_mc.py
N=10; NC=4; CHECK=1
while [[ $# -gt 0 ]]; do
  case "$1" in
    --n) N="$2"; shift 2 ;;
    --negctl-n) NC="$2"; shift 2 ;;
    --skip-netlist-check) CHECK=0; shift ;;   # host without the xschem symbol library; recorded in record.json
    *) echo "run_write_mc.sh: unknown argument '$1'" >&2; exit 2 ;;
  esac
done
APOST=(python3 -I "${HERE}/array_post.py")

"${POST[@]}" gen-bench "${HERE}/bench_write.cir" "${HERE}/bench_write_mc.cir" --check \
  || { echo "run_write_mc.sh: bench_write_mc.cir is stale (regenerate: write_mc.py gen-bench)" >&2; exit 5; }
[[ "${CHECK}" == 0 ]] || "${REPO}/design/netlist.sh" --check column/column >/dev/null \
  || { echo "run_write_mc.sh: design/column netlist drifted from its schematic (regenerate: design/README.md)" >&2; exit 5; }

new_record --scratch .req_wmc_main.json --scratch .req_wmc_repeat.json "${HERE}/records" reports negctl yield

"${APOST[@]}" weaken "${REPO}/design/column/column.spice" "${REC}/negctl/column_weakdrv.spice" write \
  || { echo "run_write_mc.sh: write-driver weakening matched nothing" >&2; exit 7; }
"${APOST[@]}" negctl-bench "${HERE}/bench_write_mc.cir" "${REC}/negctl/bench_write_mc.cir" --replace column.spice=./column_weakdrv.spice
"${POST[@]}" request "${HERE}/.req_wmc_main.json" --n "${N}"
"${POST[@]}" request "${HERE}/.req_wmc_repeat.json" --n 2
"${POST[@]}" request "${REC}/negctl/request.json" --n "${NC}"

run_klt_set write_mc 1 "${HERE}/.req_wmc_main.json" "${REC}/negctl/request.json" "${HERE}/.req_wmc_repeat.json"
python3 -I - "${REC}" "${HERE}" <<'PY'
import json, sys
rec, here = sys.argv[1:3]
agg = json.load(open(f"{rec}/reports/write_mc.json"))
names = {"main": ".req_wmc_main.json", "negctl": "request.json", "repeat": ".req_wmc_repeat.json"}
for m in agg["requests"]:
    if m.get("error") or not m.get("report"):
        sys.exit(f"run_write_mc.sh: {m.get('request')}: {m.get('error')}")
    for k, suffix in names.items():
        if m["request"].endswith(suffix):
            # copy the member report into the record (the batch-set report path lives in the scratch dir)
            import gzip, shutil
            with open(m["report"], "rb") as s, gzip.open(f"{rec}/reports/{k}.json.gz", "wb") as d:
                shutil.copyfileobj(s, d)
PY
for k in main negctl repeat; do
  [[ -s "${REC}/reports/${k}.json.gz" ]] || { echo "run_write_mc.sh: no ${k} report in the batch set" >&2; exit 6; }
  "${POST[@]}" reduce "${REC}/reports/${k}.json.gz" "${k}" --samples-out "${REC}/yield/${k}_samples.json" > "${REC}/${k}.json"
done
YIELD=(uvx --from "klayout-tools[yield]" klt)
for k in main negctl; do
  "${YIELD[@]}" yield "${REC}/yield/${k}_samples.json" --format json > "${REC}/yield/${k}_yield.json"
done
KLTV="$("${YIELD[@]}" --version)"

PDKTAG="$(pdk_release_tag)"
python3 -I - "${REC}" "${STAMP}" "${PDKTAG}" "${KLTV}" "${HERE}" "${CHECK}" <<'PY'
import gzip, json, sys
rec, stamp, pdktag, kltv, here, check = sys.argv[1:7]
sys.path.insert(0, here)
import write_mc
L = lambda n: json.load(open(f"{rec}/{n}.json"))
main, neg, rep = L("main"), L("negctl"), L("repeat")
env = json.load(gzip.open(f"{rec}/reports/main.json.gz", "rt"))["environment"]
raw = lambda n: json.load(gzip.open(f"{rec}/reports/{n}.json.gz", "rt"))
def values(report):
    return {c["monte_carlo"]["sample_index"]: {x["name"]: x["value"] for x in c.get("measurements", [])} for c in report["corners"]}
vm, vr = values(raw("main")), values(raw("repeat"))
reproduced = bool(vr) and all(vr[i] == vm.get(i) for i in vr)
mm, nm = main["margin_lo_v"].get("mean"), neg["margin_lo_v"].get("mean")
neg_errors = sum(1 for s in neg["samples"] if s.get("error"))
detected = neg["pass_count"] == 0 and neg_errors == 0 and nm is not None and mm is not None and nm < mm
yl = json.load(open(f"{rec}/yield/main_yield.json"))
out = {
  "stamp": stamp, "kind": "simulated", "pdk_release_tag": pdktag, "klt_yield_client": kltv,
  "scope": "write-margin Monte Carlo pilot, mos_tt_mismatch / 1.20 V / 27 C only",
  "bench": "sim/array/bench_write_mc.cir (one trip cell Xw for both polarities; independent driven columns Xc for write-0 and Xd for write-1)",
  "definition_graded_against": "Pilot rule: both writes must pass the functional checks and the smaller "
                               "of their lower-bracket L_trip - L_drv margins must exceed 0 V.",
  "column_netlist_freshness_checked": check == "1",
  "monte_carlo": main["monte_carlo"],
  "engine": {"version_banner": env.get("engine_build", {}).get("version_banner"),
             "runner_klt_version": env.get("remote", {}).get("runner_klt_version")},
  "trip_resolution_v": main["trip_resolution_v"], "resolution_treatment": main["resolution_treatment"],
  "main": {k: main[k] for k in ("sample_count", "indices_complete", "pass_count", "fail_count", "ambiguous_count",
                                "pass_if_upper_end", "margin_lo_v", "margin_write0_lo_v", "margin_write1_lo_v",
                                "l_drv_write0_v", "l_drv_write1_v", "l_trip_write0_lo_v", "l_trip_write1_lo_v",
                                "correlation", "non_monotonic_trip_samples", "saturated_trip_samples")},
  "yield_report": "yield/main_yield.json",
  "negative_control": {"what": "write-driver stacks at 0.15 um, same bench, same request, same seed, same reducer",
                       "sample_count": neg["sample_count"], "pass_count": neg["pass_count"],
                       "errored_samples": neg_errors, "mean_margin_lo_v": nm, "detected": detected},
  "same_seed_reproduces_samples": reproduced,
  "not_established": ["PVT corners under mismatch (typical point only)", "sample count for a yield claim (this is a pilot unless n says otherwise)",
                      "worst-polarity margin on one column and driver realization with its selected-cell mismatch preserved in the trip sweeps",
                      "cell/driver mismatch correlation beyond what the independent instances give",
                      "numeric target_yield (none in the spec)", "parasitic wire RC"],
}
json.dump(out, open(f"{rec}/record.json", "w"), indent=2); open(f"{rec}/record.json", "a").write("\n")
print(json.dumps({k: out[k] for k in ("main", "negative_control", "same_seed_reproduces_samples")}, indent=2))
sys.exit(0 if detected and reproduced else 1)
PY
