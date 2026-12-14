#!/usr/bin/env bash
# run_write_mc.sh -- paired single-column write-margin Monte Carlo across PVT (#359).
# Each sample exercises both write polarities (driven writes and 33-level trip sweeps) on ONE
# loaded column Xc and its selected cell Xc.XC0, preserving the exact local mismatch realization.
#
# Usage:  sim/array/run_write_mc.sh [--n N] [--negctl-n M] [--typical] [--skip-netlist-check]
#         Defaults: N=40 per corner across all 45 PVT corners of spec/sram.md (1,800 samples),
#                   M=16 weak-driver negative-control samples at the typical point.
#
# Steps:
#   1. The paired bench and its independent-node column match their generated forms.
#      The source column.spice matches its schematic.
#   2. One `klt sim --batch-set` of three requests, all with the same seed (batch.capacity_wait_s 600 in each request):
#        main     N samples per PVT corner (45 corners by default; 1 typical corner with --typical)
#        negctl   M samples at mos_tt_mismatch / 1.20 V / 25 C, write-driver stacks at 0.15 um, same bench and code path
#        repeat   2 samples at mos_tt_mismatch / 1.20 V / 25 C: must reproduce main's typical mc0..1 bit for bit
#   3. Validate coverage against each submitted request, then run `klt yield` on main and negctl.
#   4. records/<UTC>/ (append-only): reports, reductions, yield reports, record.json, SUMMARY.md.
#
# Backend: batch only; a failed submit exits 6 and never falls back to a local run. `klt yield` needs the native
# extension: run through a throwaway environment (`uvx --from "klayout-tools[yield]"`), never a host tool install.
# Exit 0 iff coverage is complete, the negative control failed as expected, the repeat reproduced the samples, and
# `klt yield` Clopper-Pearson bounds matched the reducer; failing samples are RECORDED, not hidden.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "${HERE}/../harness/common/setup.sh"
sim_setup --post write_mc.py
N=40; NC=16; TYPICAL=0; CHECK=1
while [[ $# -gt 0 ]]; do
  case "$1" in
    --n) N="$2"; shift 2 ;;
    --negctl-n) NC="$2"; shift 2 ;;
    --typical) TYPICAL=1; shift ;;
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

"${APOST[@]}" weaken "${HERE}/column_write_mc.spice" "${REC}/negctl/column_weakdrv.spice" write \
  || { echo "run_write_mc.sh: write-driver weakening matched nothing" >&2; exit 7; }
"${APOST[@]}" negctl-bench "${HERE}/bench_write_mc.cir" "${REC}/negctl/bench_write_mc.cir" --replace column_write_mc.spice=./column_weakdrv.spice
MAIN_FLAGS=(--n "${N}")
[[ "${TYPICAL}" == 1 ]] && MAIN_FLAGS+=(--typical)
"${POST[@]}" request "${HERE}/.req_wmc_main.json" "${MAIN_FLAGS[@]}"
"${POST[@]}" request "${HERE}/.req_wmc_repeat.json" --n 2 --typical
"${POST[@]}" request "${REC}/negctl/request.json" --n "${NC}" --typical

run_klt_set write_mc 1 "${HERE}/.req_wmc_main.json" "${REC}/negctl/request.json" "${HERE}/.req_wmc_repeat.json"
python3 -I - "${REC}" <<'PY'
import gzip, json, shutil, sys
rec = sys.argv[1]
agg = json.load(open(f"{rec}/reports/write_mc.json"))
names = {"main": ".req_wmc_main.json", "negctl": "request.json", "repeat": ".req_wmc_repeat.json"}
for m in agg["requests"]:
    if m.get("error") or not m.get("report"):
        sys.exit(f"run_write_mc.sh: {m.get('request')}: {m.get('error')}")
    for k, suffix in names.items():
        if m["request"].endswith(suffix):
            with open(m["report"], "rb") as s, gzip.open(f"{rec}/reports/{k}.json.gz", "wb") as d:
                shutil.copyfileobj(s, d)
PY

for k in main negctl repeat; do
  [[ -s "${REC}/reports/${k}.json.gz" ]] || { echo "run_write_mc.sh: no ${k} report in the batch set" >&2; exit 6; }
  request="${HERE}/.req_wmc_${k}.json"
  [[ "${k}" != "negctl" ]] || request="${REC}/negctl/request.json"
  REDUCE_ARGS=("${REC}/reports/${k}.json.gz" "${k}" --request "${request}" --samples-out "${REC}/yield/${k}_samples.json")
  if [[ "${k}" == "main" ]]; then
    "${POST[@]}" reduce "${REDUCE_ARGS[@]}" | gzip -c > "${REC}/${k}.json.gz"
  else
    "${POST[@]}" reduce "${REDUCE_ARGS[@]}" > "${REC}/${k}.json"
  fi
done

YIELD=(uvx --from "klayout-tools[yield]" klt)
for k in main negctl; do
  "${YIELD[@]}" yield "${REC}/yield/${k}_samples.json" --format json > "${REC}/yield/${k}_yield.json"
done
KLTV="$("${YIELD[@]}" --version)"

PDKTAG="$(pdk_release_tag)"
python3 -I - "${REC}" "${STAMP}" "${PDKTAG}" "${KLTV}" "${HERE}" "${CHECK}" "${TYPICAL}" <<'PY'
import gzip, json, math, sys
from pathlib import Path

rec, stamp, pdktag, kltv, here, check, typical = sys.argv[1:8]
sys.path.insert(0, here)
import write_mc as wm

main = json.load(gzip.open(f"{rec}/main.json.gz", "rt"))
neg = json.load(open(f"{rec}/negctl.json"))
rep = json.load(open(f"{rec}/repeat.json"))
raw = lambda n: json.load(gzip.open(f"{rec}/reports/{n}.json.gz", "rt"))
raw_main, raw_rep = raw("main"), raw("repeat")
env = raw_main["environment"]

def values_by_id(report):
    return {c["corner_id"]: {x["name"]: x["value"] for x in c.get("measurements", [])} for c in report["corners"]}

vm, vr = values_by_id(raw_main), values_by_id(raw_rep)
reproduced = bool(vr) and all(vr[cid] == vm.get(cid) for cid in vr)

# Cross-verify our exact Clopper-Pearson bounds against klt yield's native Rust output.
cp_checks = []
for reduction in (main, neg):
    yl = json.load(open(f"{rec}/yield/{reduction['label']}_yield.json"))
    yl_by_name = {m["name"]: m for m in yl["measurements"]}
    for c in reduction["corners"]:
        tag = c["corner_id"].replace("/", "_").replace("-", "m")
        for kind, key in (("certain", "yield_certain"), ("possible", "yield_possible")):
            mname = f"write_margin_{kind}__{tag}" if reduction["corner_count"] > 1 else f"write_margin_{kind}_v"
            ym = yl_by_name.get(mname)
            if ym is None:
                cp_checks.append(False)
                continue
            emp = ym["yield"]["empirical"]["confidence_interval"]
            ours = c[key]["confidence_interval"]
            cp_checks.append(abs(emp["low"] - ours["low"]) < 1e-9 and abs(emp["high"] - ours["high"]) < 1e-9)
cp_verified = bool(cp_checks) and all(cp_checks)

neg_c0 = neg["corners"][0]
typ_c = next((c for c in main["corners"] if c["corner_id"] == neg_c0["corner_id"]), main["corners"][0])
mm = typ_c["margin_lo_v"].get("mean")
nm = neg_c0["margin_lo_v"].get("mean")
neg_errors = neg_c0["errored_count"]
detected = (
    neg_c0["certain_pass_count"] == 0
    and neg_c0["possible_pass_count"] == 0
    and neg_errors == 0
    and nm is not None and mm is not None and nm < mm
)

n_per_corner = main["monte_carlo"]["n"]
cp_zero = wm.clopper_pearson(n_per_corner, n_per_corner, wm.CONFIDENCE)
bissell_rel_hw = wm.Z_95 / math.sqrt(2.0 * max(1, n_per_corner - 1))
n_justification = (
    f"n={n_per_corner} per PVT corner ({main['sample_count']} paired realizations across "
    f"{main['corner_count']} corners): at 0 failures, exact 95% Clopper-Pearson lower bound is "
    f"{cp_zero['confidence_interval']['low']:.4f} (CI half-width +/-{cp_zero['ci_halfwidth']*100:.2f}%), "
    f"and Bissell 95% CI relative half-width on Cpk / sigma-to-spec is +/-{bissell_rel_hw*100:.1f}%."
)

corner_summaries = []
for c in main["corners"]:
    corner_summaries.append({k: c[k] for k in (
        "corner_id", "process", "supply_v", "temperature_c", "sample_count", "indices_complete",
        "errored_count", "functional_fail_count", "unresolved_trip_count",
        "certain_pass_count", "possible_pass_count", "fail_count", "ambiguous_count",
        "yield_certain", "yield_possible", "capability",
        "margin_lo_v", "margin_hi_v", "margin_write0_lo_v", "margin_write1_lo_v",
        "l_drv_write0_v", "l_drv_write1_v", "l_trip_write0_lo_v", "l_trip_write1_lo_v",
        "correlation", "non_monotonic_trip_samples", "saturated_trip_samples",
    )})

remote = env.get("remote") or {}
job_ids = remote.get("job_ids") or ([remote["job_id"]] if remote.get("job_id") else [])
fleet = remote.get("fleet") or []
runner_klt = remote.get("runner_klt_version") or (fleet[0].get("runner_klt_version") if fleet else None)

out = {
    "stamp": stamp,
    "kind": "simulated",
    "pdk_release_tag": pdktag,
    "klt_yield_client": kltv,
    "scope": (
        "paired single-column write-margin Monte Carlo across the 45-corner PVT matrix of spec/sram.md"
        if typical == "0" else
        "paired single-column write-margin Monte Carlo (typical corner only)"
    ),
    "bench": (
        "sim/array/bench_write_mc.cir (single loaded column Xc with independent unselected storage nodes; "
        "period 0 driven write-0, period 1 driven write-1, periods 2..34 write-0 trip sweep on Xc.XC0, "
        "periods 35..67 write-1 trip sweep on Xc.XC0)"
    ),
    "spec_limit": main["spec_limit"],
    "sample_size_justification": n_justification,
    "column_netlist_freshness_checked": check == "1",
    "monte_carlo": main["monte_carlo"],
    "engine": {
        "version_banner": env.get("engine_build", {}).get("version_banner"),
        "runner_klt_version": runner_klt,
        "job_count": len(job_ids),
        "job_ids": job_ids,
    },
    "trip_resolution_v": main["trip_resolution_v"],
    "resolution_treatment": main["resolution_treatment"],
    "summary": {
        "corner_count": main["corner_count"],
        "samples_per_corner": n_per_corner,
        "total_samples": main["sample_count"],
        "indices_complete": main["indices_complete"],
        "total_certain_pass": main["certain_pass_count"],
        "total_possible_pass": main["possible_pass_count"],
        "total_ambiguous": main["ambiguous_count"],
        "total_functional_fail": main["functional_fail_count"],
        "total_errored": main["errored_count"],
        "worst_corner_by_min_margin_lo": main["worst_corner_by_min_margin_lo"],
        "worst_corner_by_mean_margin_lo": main["worst_corner_by_mean_margin_lo"],
        "worst_corner_by_sigma_to_spec_ci_low": main["worst_corner_by_sigma_to_spec_ci_low"],
        "worst_corner_by_cpk_ci_low": main["worst_corner_by_cpk_ci_low"],
        "worst_corner_by_certain_yield_ci_low": main["worst_corner_by_certain_yield_ci_low"],
        "worst_corner_by_possible_yield_ci_low": main["worst_corner_by_possible_yield_ci_low"],
    },
    "corners": corner_summaries,
    "yield_report": "yield/main_yield.json",
    "klt_yield_clopper_pearson_cross_check": cp_verified,
    "negative_control": {
        "what": "write-driver stacks at 0.15 um, same single-column bench, same seed, same reducer (mos_tt_mismatch / 1.20 V / 25 C)",
        "corner_id": neg_c0["corner_id"],
        "sample_count": neg_c0["sample_count"],
        "certain_pass_count": neg_c0["certain_pass_count"],
        "possible_pass_count": neg_c0["possible_pass_count"],
        "functional_fail_count": neg_c0["functional_fail_count"],
        "errored_samples": neg_errors,
        "mean_margin_lo_v": nm,
        "yield_certain": neg_c0["yield_certain"],
        "yield_possible": neg_c0["yield_possible"],
        "capability": neg_c0["capability"],
        "yield_report": "yield/negctl_yield.json",
        "detected": detected,
    },
    "same_seed_reproduces_samples": reproduced,
    "not_established": [
        "parasitic bit-line / wordline wire RC and resistive VSS return (schematic pre-layout column only)",
        "live high-side bit-line droop during trip sweeps (trip sweeps hold the complement bit line at stiff VDD)",
        "driven-low headroom at exact Q/QB crossing instant (L_drv is sampled at the fixed 1.95 ns mark)",
        "numeric target_yield (none in spec/sram.md)",
        "standalone bitcell mismatch campaign (tracked separately in #68)",
    ],
}

Path(f"{rec}/record.json").write_text(json.dumps(out, indent=2, allow_nan=False) + "\n")

def _fmt_value(value, digits=3, scale=1):
    return "unavailable" if value is None else f"{value*scale:.{digits}f}"

def _fmt_worst(key, digits=3, scale=1, unit=""):
    worst = out["summary"][key]
    if worst is None:
        return "unavailable"
    value = "-∞" if worst.get("unbounded_below") else _fmt_value(worst["value"], digits, scale) + unit
    return f"`{worst['corner_id']}` ({value})"

lines = [
    f"# Paired Single-Column Write-Margin Monte Carlo ({stamp})",
    "",
    f"- **Scope**: {out['scope']}",
    f"- **Bench**: `{out['bench']}`",
    f"- **Adopted LSL**: `{wm.LSL_V*1000:.0f} mV` (`{wm.LSL_UV} uV`), inclusive (`>= 25 mV`, half-up integer microvolt rounding); source: {wm.LSL_SOURCE}.",
    f"- **Seed / Samples**: seed `{main['monte_carlo']['seed']}`, `n = {n_per_corner}` per corner across `{main['corner_count']}` PVT corners (`{main['sample_count']}` total paired column realizations).",
    f"- **Sample-size justification**: {n_justification}",
    f"- **Negative control (0.15 um write driver)**: `{neg_c0['certain_pass_count']}/{neg_c0['sample_count']}` certain pass, `{neg_c0['possible_pass_count']}/{neg_c0['sample_count']}` possible pass, `{neg_c0['functional_fail_count']}` functional fails, mean lower-bracket margin `{_fmt_value(nm, 6)} V`, `detected = {detected}`.",
    f"- **Same-seed repeat (`mos_tt_mismatch/1.200V/25C/mc0..1`)**: `reproduced = {reproduced}`.",
    f"- **`klt yield` Clopper-Pearson cross-check**: `matched = {cp_verified}`.",
    "",
    "## Worst corners across PVT",
    "",
    f"- Smallest observed lower-bracket margin: {_fmt_worst('worst_corner_by_min_margin_lo', scale=1000, unit=' mV')}",
    f"- Smallest mean lower-bracket margin: {_fmt_worst('worst_corner_by_mean_margin_lo', scale=1000, unit=' mV')}",
    f"- Smallest bracket-propagated sigma-to-spec 95% CI low: {_fmt_worst('worst_corner_by_sigma_to_spec_ci_low')}",
    f"- Smallest bracket-propagated Cpk 95% CI low: {_fmt_worst('worst_corner_by_cpk_ci_low')}",
    f"- Smallest certain-pass empirical yield 95% CI low: {_fmt_worst('worst_corner_by_certain_yield_ci_low', 4)}",
    "",
    "## Per-corner results (95% confidence)",
    "",
    "| Corner | Certain / Possible | Func fail | Errored | Min lo (mV) | Mean lo (mV) | Certain yield 95% CI | Possible yield 95% CI | Cpk 95% CI (bracket) | Sigma-to-spec 95% CI (bracket) |",
    "|---|---|---:|---:|---:|---:|---|---|---|---|",
]
def _fmt_ci(ci, digits=3, cap=None):
    cap = cap or {}
    lo = "-∞" if cap.get("confidence_unbounded_below") else _fmt_value(ci["low"], digits)
    hi = "+∞" if cap.get("confidence_unbounded_above") else _fmt_value(ci["high"], digits)
    return f"[{lo}, {hi}]"

for c in corner_summaries:
    yc = c["yield_certain"]["confidence_interval"]
    yp = c["yield_possible"]["confidence_interval"]
    cap = c["capability"]
    mlo = c["margin_lo_v"]
    lines.append(
        f"| `{c['corner_id']}` | {c['certain_pass_count']}/{c['sample_count']} / {c['possible_pass_count']}/{c['sample_count']} | "
        f"{c['functional_fail_count']} | {c['errored_count']} | {_fmt_value(mlo.get('min'), 2, 1000)} | "
        f"{_fmt_value(mlo.get('mean'), 2, 1000)} | "
        f"{_fmt_ci(yc, 4)} | {_fmt_ci(yp, 4)} | "
        f"{_fmt_ci(cap['cpk_confidence_interval'], cap=cap)} | {_fmt_ci(cap['sigma_to_spec_confidence_interval'], cap=cap)} |"
    )
Path(f"{rec}/SUMMARY.md").write_text("\n".join(lines) + "\n")

print(json.dumps({
    "summary": out["summary"],
    "negative_control": {k: out["negative_control"][k] for k in ("sample_count", "certain_pass_count", "possible_pass_count", "mean_margin_lo_v", "detected")},
    "same_seed_reproduces_samples": reproduced,
    "klt_yield_clopper_pearson_cross_check": cp_verified,
}, indent=2))
coverage_complete = all(reduction["indices_complete"] for reduction in (main, neg, rep))
sys.exit(0 if coverage_complete and detected and reproduced and cp_verified else 1)
PY
