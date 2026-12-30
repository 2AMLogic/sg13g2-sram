#!/usr/bin/env bash
# test_setup.sh -- regression test for the scaffolding shared by every
# sim/*/run_*.sh: sim/harness/common/setup.sh and sim/harness/common/run_klt.sh.
#
# Needs no PDK, no klt, no ngspice and no network, simulates nothing, and
# writes nothing inside the real checkout: every run happens in a throwaway
# copy of the tracked sim/ and design/ trees (records/ and sizing/ excluded, so
# the append-only evidence directories are never read or written) against a
# stub `klt`, a stub `ngspice` and a stub PDK tree.
#
# What it pins:
#   1. The `klt sim` exit-code policy, stated once in run_klt.sh and shared by
#      the single-request and --batch-set submits: 0 and 3 are results, 4 is a
#      result only when the caller tolerates it AND a report exists, anything
#      else is a fleet error and exits 6.
#   2. The same policy as each of the four batch run scripts actually reaches
#      it, end to end, for a stubbed `klt sim` exit of 0, 3, 4 and 5 -- plus
#      run_sizing.sh now REFUSING an exit 4 that produced no envelope, which
#      is the one intentional behaviour change of issue #157.
#   3. new_record's trap ordering: a failure part-way through a series of
#      scratch-request writes leaves no .*.json behind in the checkout. And
#      its scope (issue #171): the trap removes only the scratch requests the
#      caller declared to new_record -- never a sibling run script's files
#      sharing the same HERE directory, and nothing at all when the caller
#      declares none.
#   4. The append-only record guard (exit 4) and the fleet-bucket redaction.
#
# Usage: sim/harness/common/test_setup.sh      (quiet unless something fails)
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../../.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "${TMP}"' EXIT

failures=()
pass() { printf '  ok   %s\n' "$1"; }
fail() { failures+=("$1"); }
check() { # check <description> <expected> <actual>
  if [[ "$2" == "$3" ]]; then pass "$1"; else fail "$1 (expected '$2', got '$3')"; fi
}

# --- stubs --------------------------------------------------------------------
BIN="${TMP}/bin"
mkdir -p "${BIN}"

cat > "${BIN}/klt" <<'STUB'
#!/usr/bin/env bash
# Stub klt. `netlist` always succeeds (netlist freshness is not under test).
# `sim` reports a fleet bucket on stderr (so redaction is exercised), honours
# STUB_KLT_REPORT (write a non-empty --report-out) and STUB_KLT_SIM_STDOUT
# (an envelope on stdout, which is how --batch-set reports), then exits
# STUB_KLT_SIM_RC.
set -uo pipefail
sub="${1:-}"; shift || true
case "${sub}" in
  netlist) exit 0 ;;
  sim)
    echo "stub klt sim: submitted to s3://real-account-id-1234/jobs/stub" >&2
    [[ -n "${STUB_KLT_LOG:-}" ]] && printf '%s\n' "$*" >> "${STUB_KLT_LOG}"
    out=""; prev=""
    for a in "$@"; do
      [[ "${prev}" == "--report-out" ]] && out="${a}"
      prev="${a}"
    done
    if [[ "${STUB_KLT_REPORT:-0}" == 1 && -n "${out}" ]]; then
      mkdir -p "$(dirname "${out}")"
      printf 'stub-report\n' > "${out}"
    fi
    if [[ -n "${STUB_KLT_SIM_STDOUT:-}" ]]; then
      if [[ "${1:-}" == */request_pilot_*.json ]]; then
        python3 -I - "${1}" "${STUB_KLT_SIM_STDOUT}" <<'PY'
import hashlib, json, sys
with open(sys.argv[1]) as stream:
    request = json.load(stream)
for field in ("capacity_wait_s", "max_concurrent_jobs"):
    del request["batch"][field]
payload = json.dumps(request, sort_keys=True, separators=(",", ":")).encode()
receipt = json.loads(sys.argv[2])
receipt["request_sha256"] = hashlib.sha256(payload).hexdigest()
print(json.dumps(receipt))
PY
      else
        printf '%s\n' "${STUB_KLT_SIM_STDOUT}"
      fi
    fi
    exit "${STUB_KLT_SIM_RC:-0}"
    ;;
  *) echo "stub klt: unexpected subcommand '${sub}'" >&2; exit 127 ;;
esac
STUB

cat > "${BIN}/ngspice" <<'STUB'
#!/usr/bin/env bash
# Stub ngspice: converges. Reads the deck's `wrdata <path> i(Vd)` line and
# writes a monotonic Id-Vgs sweep there, then prints an operating point.
set -uo pipefail
if [[ "${1:-}" == "--version" ]]; then echo "ngspice-46 stub"; exit 0; fi
deck="${2:-}"
sweep="$(sed -n 's/^wrdata \([^ ]*\) .*/\1/p' "${deck}" | head -1)"
if [[ -n "${sweep}" ]]; then
  : > "${sweep}"
  for i in $(seq 0 33); do
    python3 -I -c "print(${i}/33.0, 1e-12 + ${i}*3e-5)" >> "${sweep}"
  done
fi
echo "i(Vd) = -1.234560e-04"
exit 0
STUB

# Fault-injecting python3: fails the FAULT_AT'th invocation whose argv contains
# FAULT_MATCH and passes everything else through. Used to kill a run script
# between two scratch-request writes, which is the failure new_record's trap
# ordering has to survive.
REAL_PYTHON3="$(command -v python3)"
cat > "${BIN}/python3" <<STUB
#!/usr/bin/env bash
set -uo pipefail
if [[ -n "\${FAULT_MATCH:-}" && "\$*" == *"\${FAULT_MATCH}"* ]]; then
  n=\$(( \$(cat "\${FAULT_COUNT_FILE}" 2>/dev/null || echo 0) + 1 ))
  echo "\${n}" > "\${FAULT_COUNT_FILE}"
  if [[ "\${n}" == "\${FAULT_AT:-0}" ]]; then
    echo "stub python3: injected failure on match \${n} (\${FAULT_MATCH})" >&2
    exit 9
  fi
fi
exec "${REAL_PYTHON3}" "\$@"
STUB
chmod +x "${BIN}/klt" "${BIN}/ngspice" "${BIN}/python3"

# --- stub PDK tree ------------------------------------------------------------
STUB_PDK="${TMP}/pdk"
NGDIR="${STUB_PDK}/ihp-sg13g2/libs.tech/ngspice"
mkdir -p "${NGDIR}/models" "${NGDIR}/osdi"
for m in psp103 psp103_nqs r3_cmc mosvar; do printf 'stub\n' > "${NGDIR}/osdi/${m}.osdi"; done
for l in cornerMOSlv.lib cornerMOShv.lib; do printf '* stub\n' > "${NGDIR}/models/${l}"; done

# --- sandbox: the tracked sim/ and design/ trees, without the evidence dirs ---
# A fresh copy per run, so no run script can see another's record directory and
# no append-only directory in the real checkout is touched.
new_sandbox() {
  local sb="${TMP}/sb.$1"
  rm -rf "${sb}"; mkdir -p "${sb}"
  # --cached --others: an uncommitted new helper under sim/harness/common/ must
  # be part of the sandbox too, or this test silently exercises nothing.
  # An active sibling campaign owns its hidden request files. Copying them
  # would make leak_check attribute those requests to the script under test.
  git -C "${REPO}" ls-files --cached --others --exclude-standard sim design ':(exclude,glob)sim/*/.*.json' \
    | grep -vE '^sim/[^/]+/(records|sizing)/' \
    | tar -C "${REPO}" -cf - -T - \
    | tar -C "${sb}" -xf -
  printf '%s' "${sb}"
}

# Model a checkout during run_write_mc.sh without touching the real checkout.
live="${TMP}/live"
git init -q "${live}"
mkdir -p "${live}/sim/array" "${live}/design"
: > "${live}/sim/array/.req_wmc_main.json"
: > "${live}/sim/array/helper.py"
copy="$(REPO="${live}" new_sandbox live)"
if [[ -f "${copy}/sim/array/helper.py" && ! -e "${copy}/sim/array/.req_wmc_main.json" ]]; then
  pass "sandbox copies new helpers and excludes in-flight campaign requests"
else
  fail "sandbox must copy new helpers and exclude in-flight campaign requests"
fi

# run_script <sandbox> <script-path-relative-to-sandbox> [args...]
# Runs it with the stubs on PATH and the stub PDK; echoes its exit code.
run_script() {
  local sb="$1" script="$2"; shift 2
  local rc=0
  # shellcheck disable=SC2031
  (
    cd "${sb}"
    PATH="${BIN}:${PATH}" PDK_ROOT="${STUB_PDK}" PDK=ihp-sg13g2 \
      "${sb}/${script}" "$@" >"${TMP}/run.out" 2>"${TMP}/run.err"
  ) || rc=$?
  printf '%s' "${rc}"
}

echo "1. run_klt / run_klt_set exit-code policy (run_klt.sh)"

# Exercise the wrappers directly with a fabricated WORK/REC, which is all they
# need, so the policy is pinned independently of any run script's plumbing.
# policy <rc> <tolerate4> <report:0|1> <stdout-envelope:0|1> <fn:single|set>
policy() {
  local rc="$1" tol="$2" rep="$3" env="$4" fn="$5" out=0
  # PATH/WORK/REC are scoped to this subshell deliberately -- run_klt reads
  # WORK and REC from its caller's environment and must not see the real ones.
  # shellcheck disable=SC2030
  (
    set -euo pipefail
    export PATH="${BIN}:${PATH}"
    export STUB_KLT_SIM_RC="${rc}" STUB_KLT_REPORT="${rep}"
    [[ "${env}" == 1 ]] && export STUB_KLT_SIM_STDOUT='{"requests": []}'
    WORK="$(mktemp -d)"; REC="$(mktemp -d)"; mkdir -p "${REC}/reports"
    # shellcheck source=/dev/null
    source "${REPO}/sim/harness/common/run_klt.sh"
    if [[ "${fn}" == single ]]; then
      run_klt "${WORK}/req.json" probe "${tol}"
    else
      run_klt_set probe "${tol}" "${WORK}/req.json"
    fi
    grep -q 's3://<bucket>' "${REC}/reports/probe.stderr" || exit 90
    rm -rf "${WORK}" "${REC}"
  ) >/dev/null 2>&1 || out=$?
  printf '%s' "${out}"
}

check "single: exit 0 is a result"                        0 "$(policy 0 0 1 0 single)"
check "single: exit 3 is a result"                        0 "$(policy 3 0 1 0 single)"
check "single: exit 4 untolerated is a fleet error"       6 "$(policy 4 0 1 0 single)"
check "single: exit 4 tolerated with a report"            0 "$(policy 4 1 1 0 single)"
check "single: exit 4 tolerated WITHOUT a report"         6 "$(policy 4 1 0 0 single)"
check "single: exit 5 is a fleet error"                   6 "$(policy 5 0 1 0 single)"
check "batch-set: exit 0 is a result"                     0 "$(policy 0 1 0 1 set)"
check "batch-set: exit 3 is a result"                     0 "$(policy 3 1 0 1 set)"
check "batch-set: exit 4 tolerated with an envelope"      0 "$(policy 4 1 0 1 set)"
check "batch-set: exit 4 tolerated WITHOUT an envelope"   6 "$(policy 4 1 0 0 set)"
check "batch-set: exit 4 untolerated"                     6 "$(policy 4 0 0 1 set)"
check "batch-set: exit 5 is a fleet error"                6 "$(policy 5 1 0 1 set)"

echo "2. new_record: append-only guard and directory layout"

# REC/WORK/STAMP are set by new_record inside this subshell on purpose: the
# assertions below are the subshell, so the values never need to escape it.
# shellcheck disable=SC2030,SC2031
if (
  set -euo pipefail
  HERE="${TMP}"   # the trap's scratch pattern is scoped to the caller's HERE
  # shellcheck source=/dev/null
  source "${REPO}/sim/harness/common/setup.sh"
  parent="${TMP}/rec-parent"; mkdir -p "${parent}"
  new_record "${parent}" reports curves
  [[ -d "${REC}/reports" && -d "${REC}/curves" && -d "${WORK}" ]] || exit 91
  [[ "${REC}" == "${parent}/${STAMP}" ]] || exit 92
); then
  pass "new_record creates <parent>/<STAMP> with its subdirectories"
else
  fail "new_record creates <parent>/<STAMP> with its subdirectories"
fi

# Pin the clock so the pre-existing record and new_record use the same stamp.
date() { echo 20000101T000000Z; }
guard_rc=0
(
  set -euo pipefail
  HERE="${TMP}"
  # shellcheck source=/dev/null
  source "${REPO}/sim/harness/common/setup.sh"
  parent="${TMP}/rec-dup"
  mkdir -p "${parent}/$(date -u +%Y%m%dT%H%M%SZ)"
  new_record "${parent}" reports
) >/dev/null 2>&1 || guard_rc=$?
check "new_record refuses an existing record (append-only)" 4 "${guard_rc}"

# Runs racing for one stamp (date is pinned): exactly one may get the record.
race="${TMP}/rec-race"
for i in 1 2 3 4 5 6 7 8; do
  (
    set -euo pipefail
    HERE="${TMP}"
    # shellcheck source=/dev/null
    source "${REPO}/sim/harness/common/setup.sh"
    new_record "${race}" reports && : > "${TMP}/race-won.${i}"
  ) >/dev/null 2>&1 &
done
wait
unset -f date
won=("${TMP}"/race-won.*)
check "new_record gives a raced stamp to exactly one run" 1 "${#won[@]}"

# Sibling isolation (issue #171): the EXIT trap must remove only the scratch
# requests the caller declared, not every .*.json in the shared HERE directory.
# .req_read.json and .typ_snm.json stand in for sibling scripts' in-flight
# scratch (run_column.sh / run_bitcell.sh share sim/column/ exactly this way
# one directionally); this test fails against the directory-wide ".*.json"
# trap setup.sh had before the issue.
sib="${TMP}/sib-here"; mkdir -p "${sib}"
: > "${sib}/.req_read.json"   # a sibling script's scratch request, in flight
: > "${sib}/.typ_snm.json"    # another sibling's
: > "${sib}/.own.json"        # this caller's own, declared below
sib_ok=0
# WORK/REC are set by new_record inside this subshell on purpose, as above.
# shellcheck disable=SC2030,SC2031
(
  set -euo pipefail
  cd "${TMP}"     # a pre-fix new_record would create its record relative to cwd
  HERE="${sib}"   # scoped to this subshell; the trap reads it when it fires
  # shellcheck source=/dev/null
  source "${REPO}/sim/harness/common/setup.sh"
  parent="${TMP}/rec-sib"; mkdir -p "${parent}"
  new_record --scratch .own.json "${parent}" reports
  [[ -d "${WORK}" && -d "${REC}/reports" ]] || exit 93
) || sib_ok=$?
check "new_record --scratch sets up the record normally" 0 "${sib_ok}"
left="$(find "${sib}" -maxdepth 1 -name '.*.json' -printf '%f\n' 2>/dev/null | sort | tr '\n' ' ')"
check "a new_record caller's exit leaves sibling scratch files alone" ".req_read.json .typ_snm.json " "${left}"
if [[ ! -f "${sib}/.own.json" ]]; then
  pass "the caller's own declared scratch request is removed on exit"
else
  fail "the caller's own declared scratch request is removed on exit"
fi

# Degenerate case: a caller that declares no scratch traps WORK only and
# removes nothing from HERE.
deg="${TMP}/deg-here"; mkdir -p "${deg}"
: > "${deg}/.req_read.json"; : > "${deg}/.other.json"
deg_ok=0
# WORK/REC are set by new_record inside this subshell on purpose, as above.
# shellcheck disable=SC2030,SC2031
(
  set -euo pipefail
  HERE="${deg}"
  # shellcheck source=/dev/null
  source "${REPO}/sim/harness/common/setup.sh"
  parent="${TMP}/rec-deg"; mkdir -p "${parent}"
  new_record "${parent}" reports
  [[ -d "${WORK}" ]] || exit 93
) || deg_ok=$?
check "new_record with no --scratch sets up the record normally" 0 "${deg_ok}"
left="$(find "${deg}" -maxdepth 1 -name '.*.json' -printf '%f\n' 2>/dev/null | sort | tr '\n' ' ')"
check "new_record with no --scratch leaves every dot-json in HERE alone" ".other.json .req_read.json " "${left}"

# Usage errors: --scratch with no value must be a loud exit 2, and must not
# silently swallow the record parent as its value.
rc=0
(
  set -euo pipefail
  cd "${TMP}"     # a pre-fix new_record would create its record relative to cwd
  HERE="${TMP}"
  # shellcheck source=/dev/null
  source "${REPO}/sim/harness/common/setup.sh"
  new_record --scratch
) >/dev/null 2>&1 || rc=$?
check "new_record --scratch with no value is a usage error" 2 "${rc}"

rc=0
(
  set -euo pipefail
  HERE="${TMP}"
  # shellcheck source=/dev/null
  source "${REPO}/sim/harness/common/setup.sh"
  new_record --scratch "${TMP}/would-be-parent"
) >/dev/null 2>&1 || rc=$?
check "new_record --scratch does not swallow the parent argument" 2 "${rc}"

echo "3. run script exit codes for each stubbed klt sim outcome"

# A result (0 or 3) must never be reported as the fleet error 6; the scripts go
# on to post-process, which a stub report cannot satisfy, so only "not 6" is
# meaningful there. A fleet error (5) must be 6 from every script.
# submit_ran <sandbox> <sim-subdir>: a redacted stderr inside a fresh record
# directory, which only _klt_finish writes -- so "not 6" cannot pass by the
# script having died before it ever submitted.
submit_ran() {
  local sb="$1" dir="$2"
  grep -rlq 's3://<bucket>' "${sb}/sim/${dir}"/*/*/reports 2>/dev/null
}

for rc in 0 3; do
  for s in bitcell/run_bitcell.sh column/run_column.sh array/run_array.sh column/run_sizing.sh; do
    sb="$(new_sandbox "res")"
    got="$(STUB_KLT_SIM_RC="${rc}" STUB_KLT_REPORT=1 STUB_KLT_SIM_STDOUT='{"requests": []}' \
            run_script "${sb}" "sim/${s}")"
    if [[ "${got}" == 6 ]]; then
      fail "sim/${s}: klt sim exit ${rc} is a result (got fleet error 6)"
    elif ! submit_ran "${sb}" "$(dirname "${s}")"; then
      fail "sim/${s}: klt sim exit ${rc} -- no submit reached run_klt at all"
    else
      pass "sim/${s}: klt sim exit ${rc} is a result (submitted, exit ${got}, not 6)"
    fi
  done
done

for s in bitcell/run_bitcell.sh column/run_column.sh array/run_array.sh column/run_sizing.sh; do
  sb="$(new_sandbox "err")"
  got="$(STUB_KLT_SIM_RC=5 STUB_KLT_REPORT=1 STUB_KLT_SIM_STDOUT='{"requests": []}' \
          run_script "${sb}" "sim/${s}")"
  check "sim/${s}: klt sim exit 5 is a fleet error" 6 "${got}"
done

# Exit 4 with no report/envelope: a fleet error everywhere. run_sizing.sh is
# the behaviour change of issue #157 -- it used to tolerate this unconditionally
# and record a batch error as a sizing result.
for s in bitcell/run_bitcell.sh column/run_column.sh array/run_array.sh column/run_sizing.sh; do
  sb="$(new_sandbox "e4")"
  got="$(STUB_KLT_SIM_RC=4 STUB_KLT_REPORT=0 run_script "${sb}" "sim/${s}")"
  check "sim/${s}: klt sim exit 4 with no report is a fleet error" 6 "${got}"
done

# Exit 4 WITH a report/envelope is a result for the callers that tolerate it.
sb="$(new_sandbox "e4ok")"
got="$(STUB_KLT_SIM_RC=4 STUB_KLT_REPORT=1 STUB_KLT_SIM_STDOUT='{"requests": []}' \
        run_script "${sb}" "sim/column/run_sizing.sh")"
if [[ "${got}" == 6 ]]; then
  fail "sim/column/run_sizing.sh: klt sim exit 4 with an envelope is a result"
elif ! submit_ran "${sb}" column; then
  fail "sim/column/run_sizing.sh: exit 4 with an envelope -- no submit reached run_klt_set"
else
  pass "sim/column/run_sizing.sh: klt sim exit 4 with an envelope is a result (submitted, exit ${got}, not 6)"
fi

# A negative control whose device widths moved must stop the script at the rewrite: exit 7,
# "matched nothing" and no control submit -- not an un-weakened netlist sent to the fleet and
# reported as an undetected control afterwards (issue #334). The sandbox copies design/, so
# the as-drawn width is edited there. The guards this replaced looked for the rewritten
# width, which the bitcell pull-ups already carry, so they could not fire; run_bitcell.sh
# had none. run_array.sh is checked on both of its inputs: the driver is the only guard on
# the access control if macro.spice and column.spice ever disagree.
# stale_control <script> <sim-subdir> <design-file> <sed -E expr> [args...]
stale_control() {
  local script="$1" dir="$2" victim="$3" expr="$4"; shift 4
  local sb got submits
  sb="$(new_sandbox "stale")"
  sed -i -E "${expr}" "${sb}/${victim}"
  got="$(run_script "${sb}" "sim/${script}" "$@")"
  submits="$(find "${sb}/sim/${dir}" -path '*/reports/*' -name '*.stderr' 2>/dev/null | grep -cE '/(negctl_[a-z]+|set)\.stderr$' || true)"
  if [[ "${got}" != 7 ]]; then
    fail "sim/${script}: a stale negative-control width is exit 7 (got ${got})"
  elif ! grep -q 'matched nothing' "${TMP}/run.err"; then
    fail "sim/${script}: a stale negative-control width says 'matched nothing'"
  elif [[ "${submits}" != 0 ]]; then
    fail "sim/${script}: a stale negative-control width submitted ${submits} control(s) to the fleet"
  else
    pass "sim/${script}: a stale negative-control width is exit 7, 'matched nothing', no control submit"
  fi
}
stale_control bitcell/run_bitcell.sh bitcell design/bitcell/bitcell.spice '/^XMN[01] /s/w=0\.30u/w=0.35u/'
stale_control column/run_column.sh  column design/column/column.spice  '/^XMN[AB][01] /s/w=3\.0u/w=2.0u/'
stale_control array/run_array.sh    array   design/column/column.spice  '/^XMN[AB][01] /s/w=3\.0u/w=2.0u/'
stale_control array/run_array.sh    array   design/macro/macro.spice    '/^XMN[AB][01] /s/w=3\.0u/w=2.0u/'
stale_control column/run_sizing.sh  column design/column/column.spice  '/^XMN[AB][01] /s/w=3\.0u/w=2.0u/' 0.15

# The sizing sweep at the as-drawn width rewrites the driver to itself: that is a result to
# submit, not a stale pattern, so the guard counts rewritten devices, never changed text.
sb="$(new_sandbox "as-drawn")"
got="$(STUB_KLT_SIM_RC=0 STUB_KLT_REPORT=1 STUB_KLT_SIM_STDOUT='{"requests": []}' \
        run_script "${sb}" "sim/column/run_sizing.sh" 3.0)"
if [[ "${got}" == 6 ]]; then
  fail "sim/column/run_sizing.sh 3.0: the as-drawn width is a result (got fleet error 6)"
elif grep -q 'matched nothing' "${TMP}/run.err"; then
  fail "sim/column/run_sizing.sh 3.0: the as-drawn width tripped the matched-nothing guard"
elif ! submit_ran "${sb}" column; then
  fail "sim/column/run_sizing.sh 3.0: no --batch-set submit reached run_klt_set"
else
  pass "sim/column/run_sizing.sh 3.0: the as-drawn width still submits (exit ${got}, not 6)"
fi

# run_word_readback.sh (#373) is phased: `pilot` submits each variant with --submit-only and
# archives the receipt; `pilot <record>` submits only what a refusal left behind; `grid` refuses
# until pilot.json names a validated configuration. The stub answers --submit-only with the
# STUB_KLT_SIM_STDOUT receipt.
echo "3b. run_word_readback.sh: submit-only pilot and the grid's pilot gate"
# word_readback.py write_request binds every submission to a committed revision, so this
# sandbox is a git repository of its two trees.
sb="$(new_sandbox "word")"
git -C "${sb}" init -q && git -C "${sb}" add -A \
  && git -C "${sb}" -c core.hooksPath=/dev/null -c commit.gpgsign=false -c user.name=stub \
       -c user.email=stub@example.invalid commit -qm "stub sandbox" >/dev/null
: > "${TMP}/stub.log"
got="$(STUB_KLT_SIM_RC=0 STUB_KLT_SIM_STDOUT='{"job_id": "klt-sim-stub00001", "status": "submitted"}' STUB_KLT_LOG="${TMP}/stub.log" \
        run_script "${sb}" "sim/array/run_word_readback.sh" pilot)"
word_rec="$(find "${sb}/sim/array/records" -mindepth 1 -maxdepth 1 -type d 2>/dev/null | head -1)"
if [[ "${got}" != 0 ]]; then
  fail "sim/array/run_word_readback.sh pilot: every variant submitted is exit 0 (got ${got})"
elif [[ -z "${word_rec}" ]]; then
  fail "sim/array/run_word_readback.sh pilot: no record directory under records/"
else
  ok=1
  for label in d500 d50 r500 r50; do
    [[ -s "${word_rec}/receipts/pilot_${label}/submit.json" && -s "${word_rec}/requests/request_pilot_${label}.submission.json" ]] || ok=0
  done
  [[ "$(grep -c 'submit-only' "${TMP}/stub.log")" == 4 ]] || ok=0
  grep -rq 's3://<bucket>' "${word_rec}/receipts" || ok=0
  grep -rq 'real-account-id' "${word_rec}" && ok=0
  if [[ "${ok}" == 1 ]]; then
    pass "sim/array/run_word_readback.sh pilot: 4 submit-only receipts archived, bucket redacted (exit 0)"
  else
    fail "sim/array/run_word_readback.sh pilot: receipts, submissions or redaction missing"
  fi
fi
if [[ -n "${word_rec}" ]]; then
  rm -f "${word_rec}/receipts/pilot_r50/submit.json"
  git -C "${sb}" -c core.hooksPath=/dev/null -c commit.gpgsign=false -c user.name=stub \
    -c user.email=stub@example.invalid commit --allow-empty -qm "unrelated commit"
  : > "${TMP}/stub.log"
  got="$(STUB_KLT_SIM_RC=0 STUB_KLT_SIM_STDOUT='{"job_id": "klt-sim-stub00002", "status": "submitted"}' STUB_KLT_LOG="${TMP}/stub.log" \
          run_script "${sb}" "sim/array/run_word_readback.sh" pilot "${word_rec}")"
  if [[ "${got}" == 0 && "$(wc -l < "${TMP}/stub.log")" == 1 && "$(grep -c 'request_pilot_r50' "${TMP}/stub.log")" == 1 ]]; then
    pass "sim/array/run_word_readback.sh pilot <record>: only the unsubmitted variant is submitted after HEAD advances"
  else
    fail "sim/array/run_word_readback.sh pilot <record>: expected one resubmission and exit 0 (got ${got})"
  fi
  got="$(run_script "${sb}" "sim/array/run_word_readback.sh" grid "${word_rec}")"
  if [[ "${got}" == 0 || "${got}" == 6 ]]; then
    fail "sim/array/run_word_readback.sh grid without a pilot: refused (got ${got})"
  elif ! grep -q 'collect the pilot before the grid' "${TMP}/run.err"; then
    fail "sim/array/run_word_readback.sh grid without a pilot: names the missing pilot"
  else
    pass "sim/array/run_word_readback.sh grid without a pilot.json: refused before any submit (exit ${got})"
  fi
  rm -f "${word_rec}/receipts/pilot_r50/submit.json"
  sed -i '0,/sg13_lv_nmos w=0\.5u/s//sg13_lv_nmos w=0.8u/' "${sb}/design/macro/macro.spice"
  git -C "${sb}" add design/macro/macro.spice
  git -C "${sb}" -c core.hooksPath=/dev/null -c commit.gpgsign=false -c user.name=stub \
    -c user.email=stub@example.invalid commit -qm "change pilot circuit"
  : > "${TMP}/stub.log"
  got="$(STUB_KLT_SIM_RC=0 STUB_KLT_SIM_STDOUT='{"job_id": "klt-sim-stub00003", "status": "submitted"}' STUB_KLT_LOG="${TMP}/stub.log" \
          run_script "${sb}" "sim/array/run_word_readback.sh" pilot "${word_rec}")"
  if [[ "${got}" != 0 && ! -s "${TMP}/stub.log" ]] && grep -q 'circuit differs from the pilot submission' "${TMP}/run.err"; then
    pass "sim/array/run_word_readback.sh pilot <record>: changed circuit refused before any submit"
  else
    fail "sim/array/run_word_readback.sh pilot <record>: expected changed circuit refusal before submission (got ${got})"
  fi
fi

echo "4. new_record's trap leaves no scratch request in the checkout"

# Kill each script between two scratch-request writes. The first write has
# landed; the trap set by new_record -- before any write, unlike the inline
# copies it replaces -- must still remove it.
leak_check() { # leak_check <script> <fault-match> <fault-at> <scratch-dir>
  local script="$1" match="$2" at="$3" dir="$4"
  local sb; sb="$(new_sandbox "leak")"
  local rc=0
  # shellcheck disable=SC2031
  (
    cd "${sb}"
    PATH="${BIN}:${PATH}" PDK_ROOT="${STUB_PDK}" PDK=ihp-sg13g2 \
      FAULT_MATCH="${match}" FAULT_AT="${at}" FAULT_COUNT_FILE="${TMP}/fault.count" \
      "${sb}/${script}" >"${TMP}/run.out" 2>"${TMP}/run.err"
  ) || rc=$?
  rm -f "${TMP}/fault.count"
  local left
  left="$(find "${sb}/${dir}" -maxdepth 1 -name '.*.json' -printf '%f\n' 2>/dev/null | sort | tr '\n' ' ')"
  if [[ "${rc}" == 0 ]]; then
    fail "${script}: fault injection did not stop the run"
  elif [[ -n "${left}" ]]; then
    fail "${script}: scratch request(s) left in the checkout: ${left}"
  else
    pass "${script}: no scratch request left after a mid-series failure"
  fi
}

# run_bitcell.sh writes .typ_snm.json then .typ_write.json; fail the second.
leak_check sim/bitcell/run_bitcell.sh "typical-request" 2 sim/bitcell
# run_column.sh writes .req_read.json then .req_write.json; fail the write one
# (the only invocation matching "request write").
leak_check sim/column/run_column.sh "request write" 1 sim/column
# run_array.sh writes .req_snm/.req_write/.req_access.json in a loop.
leak_check sim/array/run_array.sh "request write" 1 sim/array

echo "5. run_smoke.sh (local ngspice, no klt) still runs end to end"

sb="$(new_sandbox "smoke")"
rc=0
# shellcheck disable=SC2031
(
  cd "${sb}"
  PATH="${BIN}:${PATH}" PDK_ROOT="${STUB_PDK}" PDK=ihp-sg13g2 \
    "${sb}/sim/pdk-smoke/run_smoke.sh" >"${TMP}/smoke.out" 2>"${TMP}/smoke.err"
) || rc=$?
check "run_smoke.sh exits 0 against a converging stub ngspice" 0 "${rc}"
rec="$(find "${sb}/sim/pdk-smoke/records" -mindepth 1 -maxdepth 1 -type d | head -1)"
if [[ -n "${rec}" && -f "${rec}/record.json" && -d "${rec}/netlists" && -d "${rec}/logs" ]]; then
  pass "run_smoke.sh writes records/<STAMP>/ with netlists/, logs/ and record.json"
else
  fail "run_smoke.sh writes records/<STAMP>/ with netlists/, logs/ and record.json"
fi
# run_smoke.sh never needs klt: prove it by running with klt off PATH entirely.
rc=0
sb="$(new_sandbox "smoke-noklt")"
NOKLT="${TMP}/bin-noklt"; mkdir -p "${NOKLT}"
cp "${BIN}/ngspice" "${BIN}/python3" "${NOKLT}/"
(
  cd "${sb}"
  PATH="${NOKLT}:/usr/bin:/bin" PDK_ROOT="${STUB_PDK}" PDK=ihp-sg13g2 \
    "${sb}/sim/pdk-smoke/run_smoke.sh" >/dev/null 2>&1
) || rc=$?
check "run_smoke.sh runs with no klt on PATH (sim_setup --no-klt)" 0 "${rc}"

echo "6. sim_setup guards"

sb="$(new_sandbox "guards")"
rc=0
# shellcheck disable=SC2031
(
  cd "${sb}"
  PATH="${BIN}:${PATH}" PDK_ROOT="" PDK=ihp-sg13g2 \
    "${sb}/sim/bitcell/run_bitcell.sh" >/dev/null 2>&1
) || rc=$?
check "unresolved PDK_ROOT stops a batch run" 1 "${rc}"

rc=0
NOTOOL="${TMP}/bin-noklt2"; mkdir -p "${NOTOOL}"; cp "${BIN}/python3" "${NOTOOL}/"
(
  cd "${sb}"
  PATH="${NOTOOL}:/usr/bin:/bin" PDK_ROOT="${STUB_PDK}" PDK=ihp-sg13g2 \
    "${sb}/sim/bitcell/run_bitcell.sh" >/dev/null 2>&1
) || rc=$?
check "klt missing from PATH stops a batch run" 3 "${rc}"

if (( ${#failures[@]} == 0 )); then
  echo "test_setup.sh: all checks passed"
else
  # The signoff audit prints only the tail of npm test on failure.
  printf '  FAIL %s\n' "${failures[@]}" >&2
  echo "test_setup.sh: ${#failures[@]} failed" >&2
  exit 1
fi
