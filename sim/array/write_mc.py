#!/usr/bin/env python3
"""Paired single-column write-margin Monte Carlo (#359): bench generation, request, reduction.

Subcommands:

  gen-bench <bench_write.cir> <out.cir> [--check]
      Write bench_write_mc.cir. Keeps one loaded column instance Xc from bench_write.cir (no Xd, no Xw):
        period 0   (0..4 ns)    driven write-0 on Xc (same initial state and timing as bench_write.cir Xc)
        3.50..3.95 ns           inter-phase reset of Xc to the write-1 initial state (bench_write.cir Xd)
        period 1   (4..8 ns)    driven write-1 on Xc (same column, write driver and selected cell Xc.XC0)
        periods 2..34  (8..140) write-0 33-level trip sweep directly on Xc.XC0 (mux/precharge off)
        periods 35..67 (140..272) write-1 33-level trip sweep directly on Xc.XC0 (same mismatch draw)
      With --check, exit 1 if the committed file differs from what would be generated.
  request <out.json> [--n N] [--seed S] [--netlist PATH] [--typical]
      The `klt sim` request: all 45 PVT mismatch corners of spec/sram.md (5 process x 3 supply x 3 temp),
      or mos_tt_mismatch / 1.20 V / 25 C with --typical, Monte Carlo n samples, batch backend,
      `batch.capacity_wait_s` 600.
  reduce <report> <label> [--samples-out PATH]
      Per PVT corner and per sample: paired L_trip bracket and L_drv for write-0 and write-1 on Xc,
      per-sample worst-polarity margin bracket [margin_lo_v, margin_hi_v), exact Clopper-Pearson yield
      bounds for certain-pass and possible-pass counts (counting functional failures in both), and
      bracket-propagated Cpk and sigma-to-spec confidence intervals against the adopted 25 mV inclusive LSL.
      With --samples-out, writes the `klt yield` sample-set JSON.

Everything printed is labelled `simulated`.
"""
from __future__ import annotations

import json
import math
import re
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import array_post as ap  # noqa: E402
from post_common import base_request, flip_within, load_report  # noqa: E402

N_LEVELS = ap.N_LEVELS
BL_STEP_V = ap.BL_STEP_V
BL_STEP_UV = round(BL_STEP_V * 1e6)
PERIOD_NS = 4.0
T_W0_NS = 0.0
T_W1_NS = PERIOD_NS
T0_NS = 2.0 * PERIOD_NS        # trip-sweep period 0 starts at 8 ns after driven write-0 (0..4) and write-1 (4..8)
N_PERIODS = 2 * N_LEVELS       # 0..32 write-0 trip, 33..65 write-1 trip
T_STOP_NS = T0_NS + PERIOD_NS * N_PERIODS
T_STEP_PS = 50
T_MAX_PS = 100
SEED = 20261029
DEFAULT_N = 40
DEFAULT_NEGCTL_N = 16
CONFIDENCE = 0.95
Z_95 = 1.959963984540054
PROCESS_MC = [f"{p}_mismatch" for p in ap.PROCESS]
# Order typical (1.2 V, 25 C) first alongside mos_tt_mismatch so corner index 0 matches --typical,
# letting the 2-sample repeat and typical weak-driver control share exact klt sim per-unit RNG seeds.
SUPPLY_V = [1.2, 1.08, 1.32]
TEMP_C = [25, -40, 125]
TYPICAL_PROCESS = "mos_tt_mismatch"
TYPICAL_VDD = 1.2
TYPICAL_TEMP_C = 25
LSL_V = ap.WRITE_GUARD_V
LSL_UV = round(LSL_V * 1e6)
LSL_INCLUSIVE = True
LSL_SOURCE = (
    "spec/sram.md (Margins table and Corner pass criteria) and "
    "spec/write-margin-definition-decision.md (Column write checks): "
    "write margin >= 25 mV (one 25 mV trip-grid step, provisional guard band) "
    "after rounding half-up to integer microvolts"
)
GRID_MARKER = "* trip-level cells:"
_MC_SUFFIX = re.compile(r"/mc\d+$")


def _kk() -> str:
    return "floor((time-8e-9)/4e-9)"


def trip_block() -> list[str]:
    kk = _kk()
    w1 = f"u({kk}-32.5)"
    lev = f"({kk}-33*{w1})"
    act = "u(time-8e-9)"
    return [
        "* Inter-phase reset (3.50..3.95 ns): sets Xc to the write-1 initial state (matching bench_write.cir Xd)",
        "* before period 1 (4..8 ns), so a failed write-0 never corrupts the write-1 starting state.",
        "V03  v03   0 DC 0.3",
        "Vr1p rpre1 0 PULSE(0 1 3.50n 20p 20p 0.45n 500n)",
        ".model sw_cell SW(vt=0.5 vh=0.05 ron=100 roff=1e12)",
        ".model sw_arr  SW(vt=0.5 vh=0.05 ron=0.5 roff=1e12)",
        ".model sw_bl   SW(vt=0.5 vh=0.05 ron=0.5 roff=1e12)",
        "Sq1r   vdd    xc.q1   rpre1 0 sw_cell",
        "Sqb1r  xc.qb1 0       rpre1 0 sw_cell",
        "Suq0r  xc.uq0 0       rpre1 0 sw_arr",
        "Suqb0r vdd    xc.uqb0 rpre1 0 sw_arr",
        "Suq1r  xc.uq1 0       rpre1 0 sw_arr",
        "Suqb1r vdd    xc.uqb1 rpre1 0 sw_arr",
        "Sbl0r  v03    xc.bl0  rpre1 0 sw_bl",
        "Sblb0r v03    xc.blb0 rpre1 0 sw_bl",
        "* Trip sweeps directly on Xc.XC0 (preserving its exact mismatch realization; mux and precharge off for t >= 7.6 ns):",
        "*   periods 2..34  (8..140 ns,  k=0..32) write-0: reset forces Xc.Q0=VDD, Xc.QB0=0; Xc.BL0=L_k, Xc.BLB0=VDD",
        "*   periods 35..67 (140..272 ns, k=0..32) write-1: reset forces Xc.Q0=0, Xc.QB0=VDD; Xc.BLB0=L_k, Xc.BL0=VDD",
        "* Per period (same 1 ns wordline pulse as periods 0 and 1, 50 % at +1.01 and +2.03 ns):",
        "*   +0.10..+0.72 reset, +0.78..+2.38 bit line at L_k, sampled at +1.95 and +3.40 ns.",
        "Vtrp trp 0 PWL(0 0 7.75n 0 7.80n 1)",
        "Vqt  qph 0 PULSE(0 1 8.78n 20p 20p 1.6n 4n)",
        "Vrt  rst 0 PULSE(0 1 8.10n 20p 20p 0.62n 4n)",
        f"Brs0 rs0 0 V = v(rst)*{act}*(1-{w1})",
        f"Brs1 rs1 0 V = v(rpre1) + v(rst)*{act}*{w1}",
        "Sq0  vdd    xc.q0  rs0 0 sw_cell",
        "Sqb0 xc.qb0 0      rs0 0 sw_cell",
        "Sq1  xc.q0  0      rs1 0 sw_cell",
        "Sqb1 vdd    xc.qb0 rs1 0 sw_cell",
        f"Bbl  bl_src  0 V = v(vdd) + ({BL_STEP_V}*{lev} - v(vdd))*v(qph)*{act}*(1-{w1})",
        f"Bblb blb_src 0 V = v(vdd) + ({BL_STEP_V}*{lev} - v(vdd))*v(qph)*{act}*{w1}",
        "Sbl  bl_src  xc.bl0  trp 0 sw_bl",
        "Sblb blb_src xc.blb0 trp 0 sw_bl",
        "* Breakpoints at the driven-phase sample times so transient interpolation is exact at 1.95/3.4/5.95/7.4 ns",
        "Vbp  bp  0 PWL(0 0 1.95n 0 3.4n 0 5.95n 0 7.4n 0)",
        "* Difference nodes for measurements (ngspice allows 99 par() calls per input file)",
        "Bdsel dsel 0 V = v(xc.q0)-v(xc.qb0)",
        "Bdhs  dhs  0 V = v(xc.q1)-v(xc.qb1)",
    ]


def gen_bench(bench_write: str) -> str:
    src = Path(bench_write).read_text().splitlines()
    if not any(l.startswith(GRID_MARKER) for l in src):
        raise ValueError(f"{bench_write}: missing marker {GRID_MARKER!r}")
    inc = next(l for l in src if l.startswith(".include"))
    vdd = next(l for l in src if l.startswith("Vdd "))
    ic_xc = [l for l in src if l.startswith(".ic ") and "xc." in l]
    if not ic_xc:
        raise ValueError(f"{bench_write}: missing .ic lines for Xc")
    intro = [
        "* Paired single-column write-margin bench for Monte Carlo (circuit body for `klt sim`; no .control/.end).",
        "* Generated by write_mc.py gen-bench from bench_write.cir: do not edit (test_write_mc.py checks it).",
        "*",
        "* One loaded column instance Xc carries both driven writes (period 0 write-0, period 1 write-1) and",
        "* both 33-level trip sweeps directly on its selected cell Xc.XC0 (periods 2..34 write-0, 35..67 write-1).",
        "* No independent Xd column and no standalone Xw trip cell: driver, mux, precharge, sense amp and",
        "* selected-cell mismatch parameters are identical across both polarities in every sample.",
        inc,
        "",
        vdd,
        "* Wordline: identical 1 ns plateau in every 4 ns period (50 % at +1.01 and +2.03 ns)",
        "Vpwl pwl 0 PULSE(0 1 1.0n 20p 20p 1n 4n)",
        "Bwl  wl  0 V = v(pwl)*v(vdd)",
        "* Driven-phase gate: 1 during periods 0..1 (t < 7.6 ns), 0 during trip sweeps (t >= 7.62 ns)",
        "Vdrv drv 0 PWL(0 1 7.6n 1 7.62n 0)",
        "* Precharge PRE0_B active low 0.1..0.72 ns and 4.1..4.72 ns; off during trip sweeps",
        "Vppre ppre 0 PULSE(0 1 0.1n 20p 20p 0.6n 4n)",
        "Bpre0 pre0b 0 V = (1 - v(ppre)*v(drv))*v(vdd)",
        "Vpre1 pre1b 0 DC 0",
        "* Write enable WE active high 0.9..2.14 ns and 4.9..6.14 ns; off during trip sweeps",
        "Vpwe pwe 0 PULSE(0 1 0.9n 20p 20p 1.2n 4n)",
        "Bwe  we  0 V = v(pwe)*v(drv)*v(vdd)",
        "* Column mux selects column 0 during driven phases and disconnects both pairs during trip sweeps",
        "Bs0   sel0  0 V = v(drv)*v(vdd)",
        "Bs0b  sel0b 0 V = (1 - v(drv))*v(vdd)",
        "Vs1   sel1  0 DC 0",
        "Bs1b  sel1b 0 V = v(vdd)",
        "Vsae  sae   0 DC 0",
        "Vwlu  wlu   0 DC 0",
        "* Data input: 0 for write-0 (period 0), VDD for write-1 (period 1; transitions at 3.8 ns while WE=0)",
        "Vpdin pdin 0 PWL(0 0 3.8n 0 3.82n 1 7.6n 1 7.62n 0)",
        "Bdin  din  0 V = v(pdin)*v(vdd)",
        "*       PRE0_B PRE1_B SEL0 SEL0B SEL1 SEL1B SAE WE DIN WL WLU DOUT DOUTB VDD VSS",
        "Xc pre0b pre1b sel0 sel0b sel1 sel1b sae we din wl wlu oc obc vdd 0 column",
        "* Period-0 initial state (identical to bench_write.cir Xc)",
    ]
    return "\n".join(intro + ic_xc + trip_block()) + "\n"


def _at(name: str, node: str, at: str) -> dict:
    """FIND v(node) AT=: no par() (ngspice aborts beyond 99 par() calls per input file)."""
    return {"name": name, "unit": "V", "spice": f".meas tran {name} FIND v({node}) AT={at}"}


def write_mc_measurements() -> list[dict]:
    m = []
    for c, bl, t_off in (("c", "bl0", T_W0_NS), ("d", "blb0", T_W1_NS)):
        t_end = f"{t_off + ap.T_END_NS:g}n"
        t_fin = f"{t_off + ap.T_FINAL_NS:g}n"
        td = f"{t_off + 0.9:g}n"
        m += [_at(f"fl_{c}", "dsel", t_end),
              _at(f"ff_{c}", "dsel", t_fin),
              _at(f"hs_{c}", "dhs", t_fin),
              _at(f"ldrv_{c}", f"xc.{bl}", t_end),
              {"name": f"tf_{c}", "unit": "s", "on_unreached": "null",
               "spice": f".meas tran tf_{c} WHEN v(xc.q0)=v(xc.qb0) CROSS=1 TD={td}"}]
    for pol, off in (("a", 0), ("b", N_LEVELS)):
        for k in range(N_LEVELS):
            t = T0_NS + PERIOD_NS * (off + k)
            m += [_at(f"{pol}_end_{k}", "dsel", f"{t + ap.T_END_NS:g}n"),
                  _at(f"{pol}_fin_{k}", "dsel", f"{t + ap.T_FINAL_NS:g}n")]
    return m


def make_request(n: int = DEFAULT_N, seed: int = SEED, netlist: str = "bench_write_mc.cir",
                 typical: bool = False, max_units_per_job: int | None = None,
                 max_concurrent_jobs: int | None = None) -> dict:
    corners = (
        {"process": [TYPICAL_PROCESS], "supply_v": {"vdd": [TYPICAL_VDD]}, "temperature_c": [TYPICAL_TEMP_C]}
        if typical else
        {"process": list(PROCESS_MC), "supply_v": {"vdd": list(SUPPLY_V)}, "temperature_c": list(TEMP_C)}
    )
    req = base_request(
        corners, netlist,
        {"kind": "tran", "args": f"{T_STEP_PS}p {T_STOP_NS:g}n 0 {T_MAX_PS}p"},
        write_mc_measurements(), timeout_s=600)
    req["monte_carlo"] = {"n": n, "seed": seed, "vary": "mismatch"}
    total_units = n * (1 if typical else len(PROCESS_MC) * len(SUPPLY_V) * len(TEMP_C))
    batch: dict = {"capacity_wait_s": 600, "job_timeout_s": 2400}
    if total_units > 40 or max_units_per_job is not None:
        batch["max_units_per_job"] = max_units_per_job if max_units_per_job is not None else min(40, max(1, n))
        batch["max_concurrent_jobs"] = max_concurrent_jobs if max_concurrent_jobs is not None else (1 if typical else 12)
        batch["job_ceiling_check"] = "warn"
    else:
        batch["job_ceiling_check"] = "split"
        batch["max_concurrent_jobs"] = max_concurrent_jobs if max_concurrent_jobs is not None else 1
    req["batch"] = batch
    return req


# --- statistics (pure Python, exact Clopper-Pearson & bracket-propagated Bissell CIs) -------

def _num(v) -> bool:
    return ap._num(v)


def _norm_ppf(p: float) -> float:
    """Inverse standard normal CDF (Acklam's rational approximation, < 1.2e-9 error)."""
    if not (0.0 < p < 1.0):
        raise ValueError(f"probability must be in (0, 1), got {p}")
    a = (-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00)
    b = (-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01)
    c = (-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
         -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00)
    d = (7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00,
         3.754408661907416e+00)
    plow = 0.02425
    phigh = 1.0 - plow
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        return (((((c[0]*q + c[1])*q + c[2])*q + c[3])*q + c[4])*q + c[5]) / (
            (((d[0]*q + d[1])*q + d[2])*q + d[3])*q + 1.0)
    if p <= phigh:
        q = p - 0.5
        r = q * q
        return (((((a[0]*r + a[1])*r + a[2])*r + a[3])*r + a[4])*r + a[5]) * q / (
            ((((b[0]*r + b[1])*r + b[2])*r + b[3])*r + b[4])*r + 1.0)
    q = math.sqrt(-2.0 * math.log(1.0 - p))
    return -(((((c[0]*q + c[1])*q + c[2])*q + c[3])*q + c[4])*q + c[5]) / (
        (((d[0]*q + d[1])*q + d[2])*q + d[3])*q + 1.0)


def _binom_cdf_le(k: int, n: int, p: float) -> float:
    """P(Binomial(n, p) <= k), computed in log-space for overflow-free exactness."""
    if p <= 0.0:
        return 1.0
    if p >= 1.0:
        return 1.0 if k >= n else 0.0
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    lp, lq = math.log(p), math.log1p(-p)
    ln_fact = math.lgamma(n + 1)
    terms = [ln_fact - math.lgamma(j + 1) - math.lgamma(n - j + 1) + j * lp + (n - j) * lq
             for j in range(k + 1)]
    m = max(terms)
    return min(1.0, math.exp(m) * sum(math.exp(t - m) for t in terms))


def clopper_pearson(passes: int, n: int, confidence: float = CONFIDENCE) -> dict:
    """Exact two-sided Clopper-Pearson binomial confidence interval for passes / n."""
    if n <= 0:
        return {"method": "clopper-pearson", "passes": 0, "n": 0, "estimate": None,
                "confidence": confidence, "confidence_interval": {"low": None, "high": None},
                "ci_halfwidth": None}
    if not (0 <= passes <= n):
        raise ValueError(f"clopper_pearson: passes={passes} out of [0, {n}]")
    alpha = 1.0 - confidence
    if passes == 0:
        low = 0.0
    elif passes == n:
        low = (alpha / 2.0) ** (1.0 / n)
    else:
        # Solve P(Binom(n, p) >= passes) = alpha/2  <=>  P(Binom(n, p) <= passes - 1) = 1 - alpha/2
        target = 1.0 - alpha / 2.0
        lo, hi = 0.0, 1.0
        for _ in range(80):
            mid = 0.5 * (lo + hi)
            if _binom_cdf_le(passes - 1, n, mid) > target:
                lo = mid
            else:
                hi = mid
        low = 0.5 * (lo + hi)
    if passes == n:
        high = 1.0
    elif passes == 0:
        high = 1.0 - (alpha / 2.0) ** (1.0 / n)
    else:
        # Solve P(Binom(n, p) <= passes) = alpha/2
        target = alpha / 2.0
        lo, hi = 0.0, 1.0
        for _ in range(80):
            mid = 0.5 * (lo + hi)
            if _binom_cdf_le(passes, n, mid) > target:
                lo = mid
            else:
                hi = mid
        high = 0.5 * (lo + hi)
    return {
        "method": "clopper-pearson",
        "passes": passes,
        "n": n,
        "estimate": passes / n,
        "confidence": confidence,
        "confidence_interval": {"low": low, "high": high},
        "ci_halfwidth": 0.5 * (high - low),
    }


def _mean_sd(vals: list[float]) -> tuple[float, float]:
    n = len(vals)
    mu = sum(vals) / n
    var = sum((x - mu) ** 2 for x in vals) / (n - 1)
    return mu, math.sqrt(max(0.0, var))


def _is_degenerate_sd(mu: float, sd: float) -> bool:
    return sd <= 1e-12 * max(abs(mu), 1e-30)


def _bissell_sigma_ci(z_stat: float, n: int, z_crit: float) -> tuple[float, float]:
    """Two-sided Bissell confidence interval for sigma_to_spec = 3 * Cpk (matching klt yield)."""
    se = math.sqrt(1.0 / n + (z_stat * z_stat) / (2.0 * (n - 1)))
    return z_stat - z_crit * se, z_stat + z_crit * se


def _z_of_vec(xs: list[float], lsl: float) -> float | None:
    mu, sd = _mean_sd(xs)
    if _is_degenerate_sd(mu, sd):
        return None
    return (mu - lsl) / sd


def _vertex_extremum_z(brackets: list[tuple[float, float]], lsl: float, want_min: bool) -> float | None:
    """Extremize Z(x) = (mu(x) - lsl) / s(x) over spreading vertices {lo_i, hi_i} (sorted splits + flip polish)."""
    n = len(brackets)
    order = sorted(range(n), key=lambda i: 0.5 * (brackets[i][0] + brackets[i][1]))
    los = [brackets[i][0] for i in order]
    his = [brackets[i][1] for i in order]

    def better(a: float, b: float) -> bool:
        return a < b if want_min else a > b

    best_z: float | None = None
    best_x: list[float] | None = None
    for k in range(n + 1):
        for cand in (los[:k] + his[k:], his[:k] + los[k:]):
            z = _z_of_vec(cand, lsl)
            if z is not None and (best_z is None or better(z, best_z)):
                best_z = z
                best_x = cand
    if best_x is None:
        return None
    # Single-coordinate vertex polish handles any slight non-uniformity in bracket widths.
    x = list(best_x)
    for _ in range(4 * n):
        improved = False
        for i in range(n):
            alt = his[i] if x[i] == los[i] else los[i]
            old = x[i]
            x[i] = alt
            z = _z_of_vec(x, lsl)
            if z is not None and better(z, best_z):
                best_z = z
                improved = True
            else:
                x[i] = old
        if not improved:
            break
    return best_z


def _waterfill_extremum_z(brackets: list[tuple[float, float]], lsl: float, want_max: bool) -> tuple[float | None, bool]:
    """Extremize Z(x) = (mu(x) - lsl) / s(x) via KKT water-filling x_i(c) = clamp(c, lo_i, hi_i).

    Returns (extremum, unbounded). `unbounded` is True when all brackets overlap on the side of lsl
    that sends s(x) -> 0 with (mu - lsl) of the matching sign.
    """
    max_lo = max(lo for lo, _ in brackets)
    min_hi = min(hi for _, hi in brackets)
    if max_lo <= min_hi:
        if want_max and min_hi > lsl:
            return None, True
        if not want_max and max_lo < lsl:
            return None, True

    knots = sorted({v for b in brackets for v in b})

    def eval_c(c: float) -> float | None:
        xs = [lo if c < lo else (hi if c > hi else c) for lo, hi in brackets]
        return _z_of_vec(xs, lsl)

    def better(a: float, b: float) -> bool:
        return a > b if want_max else a < b

    best: float | None = None
    for c in knots:
        z = eval_c(c)
        if z is not None and (best is None or better(z, best)):
            best = z

    phi = 0.5 * (math.sqrt(5.0) - 1.0)
    for a, b in zip(knots, knots[1:]):
        if b - a <= 1e-15:
            continue
        left, right = a, b
        c1 = right - phi * (right - left)
        c2 = left + phi * (right - left)
        f1, f2 = eval_c(c1), eval_c(c2)
        for _ in range(55):
            if f1 is None or f2 is None:
                break
            if better(f1, f2):
                right, c2, f2 = c2, c1, f1
                c1 = right - phi * (right - left)
                f1 = eval_c(c1)
            else:
                left, c1, f1 = c1, c2, f2
                c2 = left + phi * (right - left)
                f2 = eval_c(c2)
        for cand in (0.5 * (left + right), c1, c2):
            z = eval_c(cand)
            if z is not None and (best is None or better(z, best)):
                best = z
    return best, False


def _point_capability(vals: list[float], lsl: float, z_crit: float) -> dict:
    n = len(vals)
    if n < 2:
        return {"n": n, "cpk": None, "cpk_confidence_interval": {"low": None, "high": None},
                "sigma_to_spec": None, "sigma_to_spec_confidence_interval": {"low": None, "high": None}}
    mu, sd = _mean_sd(vals)
    if _is_degenerate_sd(mu, sd):
        return {"n": n, "degenerate": True, "cpk": None, "cpk_confidence_interval": {"low": None, "high": None},
                "sigma_to_spec": None, "sigma_to_spec_confidence_interval": {"low": None, "high": None}}
    z_stat = (mu - lsl) / sd
    z_lo, z_hi = _bissell_sigma_ci(z_stat, n, z_crit)
    return {
        "n": n,
        "cpk": z_stat / 3.0,
        "cpk_confidence_interval": {"low": z_lo / 3.0, "high": z_hi / 3.0},
        "sigma_to_spec": z_stat,
        "sigma_to_spec_confidence_interval": {"low": z_lo, "high": z_hi},
    }


def bracket_capability(brackets: list[tuple[float, float]], lsl: float = LSL_V,
                       confidence: float = CONFIDENCE) -> dict:
    """Propagate per-sample trip brackets [lo_i, hi_i] into exact Cpk and sigma-to-spec CIs.

    Over all continuous margin realizations x in prod_i [lo_i, hi_i], finds the exact minimum and
    maximum of sigma_to_spec(x) = (mean(x) - lsl) / sd(x) and propagates them through Bissell's
    two-sided confidence interval. Returns both the bracket-propagated bounds and the lower/upper
    endpoint summaries for direct comparison with `klt yield`.
    """
    n = len(brackets)
    z_crit = _norm_ppf(0.5 + 0.5 * confidence)
    if n < 2:
        return {
            "n": n,
            "lsl_v": lsl,
            "confidence": confidence,
            "method": "exact-bracket-envelope-over-bissell-ci",
            "cpk_bracket_range": {"low": None, "high": None},
            "cpk_confidence_interval": {"low": None, "high": None},
            "sigma_to_spec_bracket_range": {"low": None, "high": None},
            "sigma_to_spec_confidence_interval": {"low": None, "high": None},
            "unbounded_below": False,
            "unbounded_above": False,
            "lower_endpoint": _point_capability([b[0] for b in brackets], lsl, z_crit),
            "upper_endpoint": _point_capability([b[1] for b in brackets], lsl, z_crit),
        }

    los = [b[0] for b in brackets]
    his = [b[1] for b in brackets]
    mu_lo = sum(los) / n
    mu_hi = sum(his) / n

    # Exact global minimum of Z(x) on the box prod_i [lo_i, hi_i]
    z_min_v = _vertex_extremum_z(brackets, lsl, want_min=True)
    z_min_w, unbounded_below = _waterfill_extremum_z(brackets, lsl, want_max=False)
    if unbounded_below:
        z_min = None
    else:
        cands_min = [v for v in (z_min_v, z_min_w, _z_of_vec(los, lsl), _z_of_vec(his, lsl)) if v is not None]
        z_min = min(cands_min) if cands_min else None

    # Exact global maximum of Z(x) on the box prod_i [lo_i, hi_i]
    z_max_v = _vertex_extremum_z(brackets, lsl, want_min=False)
    z_max_w, unbounded_above = _waterfill_extremum_z(brackets, lsl, want_max=True)
    if unbounded_above:
        z_max = None
    else:
        cands_max = [v for v in (z_max_v, z_max_w, _z_of_vec(los, lsl), _z_of_vec(his, lsl)) if v is not None]
        z_max = max(cands_max) if cands_max else None

    # Propagate [z_min, z_max] through Bissell's two-sided CI.
    # For n >= 3, both CI endpoints are strictly increasing in z_stat (2*(n-1) > z_crit^2 for 95%).
    # For n == 2 (or high confidence where 2*(n-1) <= z_crit^2), evaluate both extremes safely.
    monotone_ci = 2.0 * (n - 1) > z_crit * z_crit
    if monotone_ci:
        z_ci_lo = None if z_min is None else _bissell_sigma_ci(z_min, n, z_crit)[0]
        z_ci_hi = None if z_max is None else _bissell_sigma_ci(z_max, n, z_crit)[1]
    else:
        if z_min is None or z_max is None:
            z_ci_lo = None if z_min is None else _bissell_sigma_ci(z_min, n, z_crit)[0]
            z_ci_hi = None if z_max is None else _bissell_sigma_ci(z_max, n, z_crit)[1]
        else:
            lo_a, hi_a = _bissell_sigma_ci(z_min, n, z_crit)
            lo_b, hi_b = _bissell_sigma_ci(z_max, n, z_crit)
            z_ci_lo = min(lo_a, lo_b)
            z_ci_hi = max(hi_a, hi_b)

    out = {
        "n": n,
        "lsl_v": lsl,
        "confidence": confidence,
        "method": "exact-bracket-envelope-over-bissell-ci",
        "mean_bracket_v": {"low": round(mu_lo, 6), "high": round(mu_hi, 6)},
        "cpk_bracket_range": {"low": None if z_min is None else z_min / 3.0,
                              "high": None if z_max is None else z_max / 3.0},
        "cpk_confidence_interval": {"low": None if z_ci_lo is None else z_ci_lo / 3.0,
                                    "high": None if z_ci_hi is None else z_ci_hi / 3.0},
        "sigma_to_spec_bracket_range": {"low": z_min, "high": z_max},
        "sigma_to_spec_confidence_interval": {"low": z_ci_lo, "high": z_ci_hi},
        "unbounded_below": unbounded_below,
        "unbounded_above": unbounded_above,
        "lower_endpoint": _point_capability(los, lsl, z_crit),
        "upper_endpoint": _point_capability(his, lsl, z_crit),
    }
    if unbounded_above:
        out["note"] = (
            "all sample trip brackets overlap above LSL; zero spread inside one 25 mV grid bin "
            "cannot be ruled out, so the upper Cpk/sigma-to-spec bound is unbounded while the "
            "lower bound remains finite and conservative"
        )
    elif unbounded_below:
        out["note"] = (
            "all sample trip brackets overlap below LSL; zero spread inside one 25 mV grid bin "
            "cannot be ruled out, so the lower Cpk/sigma-to-spec bound is unbounded"
        )
    return out


# --- reduction ----------------------------------------------------------------------------

def _margin_uv(trip_uv: int, l_drv_v: float) -> int:
    diff = Decimal(trip_uv) - Decimal(repr(float(l_drv_v))) * 1000000
    return int(diff.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def trip_bracket(m: dict, pol: str) -> dict:
    """Trip level from the 33 flip measurements of polarity a (write-0) or b (write-1)."""
    sign = -1 if pol == "a" else 1
    try:
        vals = [(m[f"{pol}_end_{k}"], m[f"{pol}_fin_{k}"]) for k in range(N_LEVELS)]
    except (KeyError, TypeError):
        return {"error": "missing trip-cell measurements", "resolved": False}
    if not all(_num(a) and _num(b) for a, b in vals):
        return {"error": "non-numeric trip-cell measurement", "resolved": False}
    flips = [sign * a > 0 and sign * b > 0 for a, b in vals]
    top = max((k for k, f in enumerate(flips) if f), default=None)
    monotonic = top is None or all(flips[: top + 1])
    saturated = top == N_LEVELS - 1
    resolved = top is not None and monotonic and not saturated
    out: dict = {
        "flips": "".join("1" if f else "0" for f in flips),
        "monotonic": monotonic,
        "saturated": saturated,
        "resolved": resolved,
    }
    if top is None:
        out.update(trip_lo_v=None, trip_hi_v=0.0, trip_lo_uv=None, trip_hi_uv=0)
    elif resolved:
        out.update(trip_lo_v=round(top * BL_STEP_V, 6),
                   trip_hi_v=round((top + 1) * BL_STEP_V, 6),
                   trip_lo_uv=top * BL_STEP_UV,
                   trip_hi_uv=(top + 1) * BL_STEP_UV)
    else:
        out.update(trip_lo_v=round(top * BL_STEP_V, 6) if monotonic else None,
                   trip_hi_v=None, trip_lo_uv=None, trip_hi_uv=None)
    return out


def sample_verdict(m: dict) -> dict:
    row: dict = {"polarity": {}}
    for pol, c, written, t_off in (("a", "c", 0, T_W0_NS), ("b", "d", 1, T_W1_NS)):
        w = -1 if written == 0 else 1
        tb = trip_bracket(m, pol)
        p: dict = {"written": written, **{k: v for k, v in tb.items() if not k.endswith("_uv")}}
        try:
            raw_tf = m.get(f"tf_{c}")
            if not all(_num(m[f"{k}_{c}"]) for k in ("fl", "ff", "hs", "ldrv")):
                raise TypeError
            if raw_tf is not None and not _num(raw_tf):
                raise TypeError
            # Crossings at or after the driven period's final sample happen during the subsequent reset pulse.
            if raw_tf is not None and raw_tf * 1e9 >= t_off + ap.T_FINAL_NS:
                raw_tf = None
            within, delay_ns = flip_within(raw_tf, t_off + ap.T_WL_RISE_NS, ap.PULSE_NS)
            ld = m[f"ldrv_{c}"]
            checks = {"flipped_within_pulse": bool(w * m[f"fl_{c}"] > 0.5 and within),
                      "value_holds": bool(w * m[f"ff_{c}"] > 0.5),
                      "half_selected_retained": bool((1 if written == 1 else -1) * m[f"hs_{c}"] > 0.5)}
            if "error" in tb:
                raise TypeError
            p.update(flip_time_ns=delay_ns, l_drv_v=ld, checks=checks)
            if tb["resolved"]:
                lo_uv = _margin_uv(tb["trip_lo_uv"], ld)
                hi_uv = _margin_uv(tb["trip_hi_uv"], ld)
                p["margin_lo_uv"] = lo_uv
                p["margin_hi_uv"] = hi_uv
                p["margin_lo_v"] = lo_uv / 1e6
                p["margin_hi_v"] = hi_uv / 1e6
            else:
                p["margin_lo_uv"] = None
                p["margin_hi_uv"] = None
                p["margin_lo_v"] = None
                p["margin_hi_v"] = None
        except (KeyError, TypeError, ValueError, ArithmeticError):
            p["error"] = p.get("error") or "missing or non-numeric measurement"
        row["polarity"][pol] = p

    ps = list(row["polarity"].values())
    ok = all("error" not in p for p in ps)
    trips_resolved = ok and all(p.get("resolved") for p in ps)
    los_uv = [p.get("margin_lo_uv") for p in ps]
    his_uv = [p.get("margin_hi_uv") for p in ps]
    margin_lo_uv = min(los_uv) if trips_resolved and all(v is not None for v in los_uv) else None
    margin_hi_uv = min(his_uv) if trips_resolved and all(v is not None for v in his_uv) else None
    for p in ps:
        p.pop("margin_lo_uv", None)
        p.pop("margin_hi_uv", None)

    row["margin_lo_v"] = None if margin_lo_uv is None else margin_lo_uv / 1e6
    row["margin_hi_v"] = None if margin_hi_uv is None else margin_hi_uv / 1e6
    row["trips_resolved"] = trips_resolved
    row["completes"] = ok and all(all(p["checks"].values()) for p in ps)
    row["certain_pass"] = bool(ok and row["completes"] and trips_resolved
                               and margin_lo_uv is not None and margin_lo_uv >= LSL_UV)
    row["possible_pass"] = bool(ok and row["completes"] and trips_resolved
                                and margin_hi_uv is not None and margin_hi_uv >= LSL_UV)
    row["pass"] = row["certain_pass"]
    row["ambiguous"] = bool(row["possible_pass"] and not row["certain_pass"])
    return row


def pearson(xs: list[float], ys: list[float]) -> float | None:
    pts = [(x, y) for x, y in zip(xs, ys) if _num(x) and _num(y)]
    if len(pts) < 3:
        return None
    mx, my = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
    sxx = sum((p[0] - mx) ** 2 for p in pts)
    syy = sum((p[1] - my) ** 2 for p in pts)
    if sxx <= 0 or syy <= 0:
        return None
    return round(sum((p[0] - mx) * (p[1] - my) for p in pts) / math.sqrt(sxx * syy), 4)


def _stats(vals: list) -> dict:
    v = [x for x in vals if _num(x)]
    if not v:
        return {"n": 0}
    mean = sum(v) / len(v)
    sd = math.sqrt(sum((x - mean) ** 2 for x in v) / (len(v) - 1)) if len(v) > 1 else None
    return {"n": len(v), "mean": round(mean, 6), "sd": None if sd is None else round(sd, 6),
            "min": min(v), "max": max(v)}


def _base_corner_id(corner: dict) -> str:
    cid = corner.get("corner_id", "")
    return _MC_SUFFIX.sub("", cid)


def _reduce_group(base_cid: str, meta: dict, samples: list[dict]) -> dict:
    samples.sort(key=lambda s: (s["sample_index"] is None, s["sample_index"]))
    n = len(samples)
    idxs = [s["sample_index"] for s in samples]
    pol = lambda s, p, k: (s.get("polarity", {}).get(p) or {}).get(k)
    certain_pass = sum(1 for s in samples if s.get("certain_pass"))
    possible_pass = sum(1 for s in samples if s.get("possible_pass"))
    errored = sum(1 for s in samples if s.get("error"))
    functional_fail = sum(1 for s in samples if not s.get("error") and not s.get("completes"))
    unresolved_trip = sum(1 for s in samples if not s.get("error") and not s.get("trips_resolved"))
    brackets = [
        (s["margin_lo_v"], s["margin_hi_v"])
        for s in samples
        if _num(s.get("margin_lo_v")) and _num(s.get("margin_hi_v"))
    ]
    corr = {
        "l_drv_write0_vs_l_trip_write0": pearson([pol(s, "a", "l_drv_v") for s in samples],
                                                 [pol(s, "a", "trip_lo_v") for s in samples]),
        "l_drv_write1_vs_l_trip_write1": pearson([pol(s, "b", "l_drv_v") for s in samples],
                                                 [pol(s, "b", "trip_lo_v") for s in samples]),
        "l_trip_write0_vs_l_trip_write1": pearson([pol(s, "a", "trip_lo_v") for s in samples],
                                                  [pol(s, "b", "trip_lo_v") for s in samples]),
        "l_drv_write0_vs_l_drv_write1": pearson([pol(s, "a", "l_drv_v") for s in samples],
                                                [pol(s, "b", "l_drv_v") for s in samples]),
        "margin_write0_vs_margin_write1": pearson([pol(s, "a", "margin_lo_v") for s in samples],
                                                  [pol(s, "b", "margin_lo_v") for s in samples]),
    }
    return {
        "corner_id": base_cid,
        "process": meta.get("process"),
        "supply_v": meta.get("supply_v"),
        "temperature_c": meta.get("temperature_c"),
        "sample_count": n,
        "indices_complete": idxs == list(range(n)),
        "errored_count": errored,
        "functional_fail_count": functional_fail,
        "unresolved_trip_count": unresolved_trip,
        "certain_pass_count": certain_pass,
        "possible_pass_count": possible_pass,
        "pass_count": certain_pass,
        "fail_count": n - certain_pass,
        "ambiguous_count": sum(1 for s in samples if s.get("ambiguous")),
        "pass_if_upper_end": possible_pass,
        "yield_certain": clopper_pearson(certain_pass, n, CONFIDENCE),
        "yield_possible": clopper_pearson(possible_pass, n, CONFIDENCE),
        "capability": bracket_capability(brackets, LSL_V, CONFIDENCE),
        "margin_lo_v": _stats([s.get("margin_lo_v") for s in samples]),
        "margin_hi_v": _stats([s.get("margin_hi_v") for s in samples]),
        "margin_write0_lo_v": _stats([pol(s, "a", "margin_lo_v") for s in samples]),
        "margin_write1_lo_v": _stats([pol(s, "b", "margin_lo_v") for s in samples]),
        "l_drv_write0_v": _stats([pol(s, "a", "l_drv_v") for s in samples]),
        "l_drv_write1_v": _stats([pol(s, "b", "l_drv_v") for s in samples]),
        "l_trip_write0_lo_v": _stats([pol(s, "a", "trip_lo_v") for s in samples]),
        "l_trip_write1_lo_v": _stats([pol(s, "b", "trip_lo_v") for s in samples]),
        "correlation": corr,
        "non_monotonic_trip_samples": sum(1 for s in samples if any(
            pol(s, p, "monotonic") is False for p in ("a", "b"))),
        "saturated_trip_samples": sum(1 for s in samples if any(pol(s, p, "saturated") for p in ("a", "b"))),
        "samples": samples,
    }


def _worst_corner(corners: list[dict], key_fn) -> dict | None:
    scored = []
    for c in corners:
        val = key_fn(c)
        if _num(val):
            scored.append((val, c["corner_id"]))
    if not scored:
        return None
    val, cid = min(scored, key=lambda item: (item[0], item[1]))
    return {"corner_id": cid, "value": val}


def reduce_report(report: str, label: str) -> dict:
    rep = load_report(report)
    mc = rep.get("environment", {}).get("monte_carlo", {})
    groups: dict[str, list[dict]] = {}
    metas: dict[str, dict] = {}
    for c in rep["corners"]:
        base_cid = _base_corner_id(c)
        if base_cid not in groups:
            groups[base_cid] = []
            sv = c.get("supply_v")
            metas[base_cid] = {
                "process": c.get("process"),
                "supply_v": sv.get("vdd") if isinstance(sv, dict) else sv,
                "temperature_c": c.get("temperature_c"),
            }
        idx = (c.get("monte_carlo") or {}).get("sample_index")
        entry: dict = {"sample_index": idx, "corner_id": c["corner_id"], "base_corner_id": base_cid,
                       "klt_status": c["status"]}
        m = ap._meas_dict(c)
        if c.get("status") == "error" or not any(_num(v) for v in m.values()):
            entry.update(error=ap._err(c), certain_pass=False, possible_pass=False,
                         ambiguous=False, completes=False, trips_resolved=False, **{"pass": False})
        else:
            entry.update(sample_verdict(m))
        groups[base_cid].append(entry)

    corners_out = [_reduce_group(cid, metas[cid], groups[cid]) for cid in groups]
    all_samples = [s for c in corners_out for s in c["samples"]]
    total_n = len(all_samples)
    total_certain = sum(c["certain_pass_count"] for c in corners_out)
    total_possible = sum(c["possible_pass_count"] for c in corners_out)
    total_func_fail = sum(c["functional_fail_count"] for c in corners_out)
    total_err = sum(c["errored_count"] for c in corners_out)
    total_ambig = sum(c["ambiguous_count"] for c in corners_out)
    out: dict = {
        "label": label,
        "kind": "simulated",
        "margin_definition": (
            "paired single-column write margin on Xc: per polarity L_trip - L_drv using Xc.XC0 "
            "and Xc.XWD in the same mismatch draw; graded value = min(write-0, write-1) per sample "
            "(spec/write-margin-definition-decision.md, #359)"
        ),
        "spec_limit": {
            "lsl_v": LSL_V,
            "lsl_uv": LSL_UV,
            "inclusive": LSL_INCLUSIVE,
            "exclusive_min": not LSL_INCLUSIVE,
            "rounding": "half-up to integer microvolts from decimal inputs",
            "source": LSL_SOURCE,
        },
        "confidence": CONFIDENCE,
        "trip_resolution_v": BL_STEP_V,
        "resolution_treatment": (
            "each resolved sample carries the exact trip bracket [margin_lo_v, margin_hi_v); "
            "certain_pass requires completes and margin_lo_uv >= 25000, possible_pass requires "
            "completes and margin_hi_uv >= 25000 (functional failures fail both); Cpk and "
            "sigma-to-spec CIs propagate the full per-sample bracket box through Bissell's CI"
        ),
        "monte_carlo": {
            "n": mc.get("n"),
            "seed": mc.get("seed"),
            "vary": mc.get("vary"),
            "corner_count": len(corners_out),
            "processes": sorted({c["process"] for c in corners_out if c["process"] is not None}),
            "supply_v": sorted({c["supply_v"] for c in corners_out if c["supply_v"] is not None}),
            "temperature_c": sorted({c["temperature_c"] for c in corners_out if c["temperature_c"] is not None}),
        },
        "corner_count": len(corners_out),
        "sample_count": total_n,
        "indices_complete": all(c["indices_complete"] for c in corners_out),
        "certain_pass_count": total_certain,
        "possible_pass_count": total_possible,
        "pass_count": total_certain,
        "fail_count": total_n - total_certain,
        "ambiguous_count": total_ambig,
        "pass_if_upper_end": total_possible,
        "errored_count": total_err,
        "functional_fail_count": total_func_fail,
        "worst_corner_by_min_margin_lo": _worst_corner(corners_out, lambda c: c["margin_lo_v"].get("min")),
        "worst_corner_by_mean_margin_lo": _worst_corner(corners_out, lambda c: c["margin_lo_v"].get("mean")),
        "worst_corner_by_sigma_to_spec_ci_low": _worst_corner(
            corners_out, lambda c: c["capability"]["sigma_to_spec_confidence_interval"]["low"]),
        "worst_corner_by_cpk_ci_low": _worst_corner(
            corners_out, lambda c: c["capability"]["cpk_confidence_interval"]["low"]),
        "worst_corner_by_certain_yield_ci_low": _worst_corner(
            corners_out, lambda c: c["yield_certain"]["confidence_interval"]["low"]),
        "worst_corner_by_possible_yield_ci_low": _worst_corner(
            corners_out, lambda c: c["yield_possible"]["confidence_interval"]["low"]),
        "corners": corners_out,
    }
    if len(corners_out) == 1:
        c0 = corners_out[0]
        for k in ("yield_certain", "yield_possible", "capability", "margin_lo_v", "margin_hi_v",
                  "margin_write0_lo_v", "margin_write1_lo_v", "l_drv_write0_v", "l_drv_write1_v",
                  "l_trip_write0_lo_v", "l_trip_write1_lo_v", "correlation",
                  "non_monotonic_trip_samples", "saturated_trip_samples", "samples"):
            out[k] = c0[k]
    return out


def _klt_measurement(name: str, samples: list[dict], key: str, source_corners: list[str] | None = None) -> dict:
    """Build one `klt yield` measurement entry, counting functional failures in failed_unmeasurable."""
    vals: list[float] = []
    sample_corners: list[str] = []
    failed_unmeasurable = 0
    for s in samples:
        v = s.get(key)
        # Functional failures (or unresolved trips) must never count as passes in klt yield's empirical yield.
        # Keep numeric values < LSL in `samples` so negative controls retain their distribution/Cpk while still failing.
        if s.get("completes") and s.get("trips_resolved") and _num(v):
            vals.append(v)
            sample_corners.append(s.get("base_corner_id") or _MC_SUFFIX.sub("", s.get("corner_id", "")))
        elif not s.get("error") and _num(v) and v < LSL_V:
            vals.append(v)
            sample_corners.append(s.get("base_corner_id") or _MC_SUFFIX.sub("", s.get("corner_id", "")))
        else:
            failed_unmeasurable += 1
    entry: dict = {
        "name": name,
        "unit": "V",
        "samples": vals,
        "failed_unmeasurable": failed_unmeasurable,
        "limits": {"min": LSL_V, "exclusive_min": not LSL_INCLUSIVE},
        "spec_row": "write_margin_v",
    }
    if source_corners is not None:
        entry["source_corners"] = source_corners
        entry["sample_corners"] = sample_corners
    return entry


def sample_set(red: dict) -> dict:
    """`klt yield` input: per-corner certain/possible entries plus pooled summary at the adopted 25 mV LSL."""
    corners = red.get("corners") or [{"corner_id": "single", "samples": red.get("samples", [])}]
    all_samples = [s for c in corners for s in c["samples"]]
    cids = [c["corner_id"] for c in corners]
    meas = [
        _klt_measurement("write_margin_certain_v", all_samples, "margin_lo_v", source_corners=cids),
        _klt_measurement("write_margin_possible_v", all_samples, "margin_hi_v", source_corners=cids),
    ]
    if len(corners) > 1:
        for c in corners:
            tag = c["corner_id"].replace("/", "_").replace("-", "m")
            meas.append(_klt_measurement(f"write_margin_certain__{tag}", c["samples"], "margin_lo_v",
                                         source_corners=[c["corner_id"]]))
            meas.append(_klt_measurement(f"write_margin_possible__{tag}", c["samples"], "margin_hi_v",
                                         source_corners=[c["corner_id"]]))
    mc = red.get("monte_carlo") or {}
    prov: dict = {"corner_matrix": cids}
    if isinstance(mc.get("seed"), int):
        prov["seed"] = mc["seed"]
    if isinstance(mc.get("n"), int) and mc["n"] > 0:
        prov["draws_per_population"] = mc["n"]
    return {"provenance": prov, "measurements": meas}


def main() -> int:
    a = sys.argv[1:]
    if not a:
        print(__doc__, file=sys.stderr)
        return 2
    opt = lambda f, d=None: a[a.index(f) + 1] if f in a else d
    if a[0] == "gen-bench" and len(a) >= 3:
        text = gen_bench(a[1])
        if "--check" in a[3:]:
            if Path(a[2]).read_text() != text:
                print(f"write_mc.py: {a[2]} is stale against {a[1]} (regenerate: write_mc.py gen-bench)", file=sys.stderr)
                return 1
        else:
            Path(a[2]).write_text(text)
    elif a[0] == "request" and len(a) >= 2:
        max_u = opt("--max-units-per-job")
        max_j = opt("--max-concurrent-jobs")
        req = make_request(
            n=int(opt("--n", DEFAULT_N)),
            seed=int(opt("--seed", SEED)),
            netlist=opt("--netlist", "bench_write_mc.cir"),
            typical="--typical" in a[2:],
            max_units_per_job=None if max_u is None else int(max_u),
            max_concurrent_jobs=None if max_j is None else int(max_j),
        )
        Path(a[1]).write_text(json.dumps(req, indent=2) + "\n")
    elif a[0] == "reduce" and len(a) >= 3:
        red = reduce_report(a[1], a[2])
        if "--samples-out" in a:
            Path(opt("--samples-out")).write_text(json.dumps(sample_set(red), indent=2, allow_nan=False) + "\n")
        print(json.dumps(red, indent=2))
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
