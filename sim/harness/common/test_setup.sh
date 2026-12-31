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
#   3. Each invocation owns its scratch requests. Overlapping runs read their
#      own requests and a mid-series failure cleans up that run's work directory.
#   4. The append-only record guard (exit 4) and the fleet-bucket redaction.
#
# Usage: sim/harness/common/test_setup.sh      (quiet unless something fails)
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../../.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "${TMP}"' EXIT

FAILED=0
pass() { printf '  ok   %s\n' "$1"; }
fail() { printf '  FAIL %s\n' "$1" >&2; FAILED=1; }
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
    [[ -n "${STUB_KLT_ARGV:-}" ]] && printf '%s\n' "$@" > "${STUB_KLT_ARGV}"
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
receipt["bucket"] = "real-account-id-1234"
receipt["job_uri"] = f"s3://{receipt['bucket']}/jobs/{receipt['job_id']}"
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
#!/usr/bin/env python3
import shlex
import sys
from pathlib import Path

if sys.argv[1:] == ["--version"]:
    print("ngspice-46 stub")
    sys.exit(0)

models = []
for line in Path(sys.argv[2]).read_text().splitlines():
    if line.startswith("pre_osdi "):
        # ngspice accepts single quotes here and retains double quotes literally.
        words = shlex.shlex(line, posix=True)
        words.whitespace_split = True
        words.quotes = "'"
        _, model = words
        assert Path(model).is_file(), model
        models.append(Path(model).name)
    elif line.startswith(".lib "):
        _, library, _ = shlex.split(line)
        assert Path(library).is_file(), library
        print(f"Loading {Path(library).resolve()}")
    elif line.startswith("wrdata "):
        _, sweep, _ = line.split()

assert sorted(models) == ["mosvar.osdi", "psp103.osdi", "psp103_nqs.osdi", "r3_cmc.osdi"]
Path(sweep).write_text("".join(f"{i / 33.0} {1e-12 + i * 3e-5}\n" for i in range(34)))
print("i(Vd) = -1.234560e-04")
STUB

# Fail the named request write only after its predecessor exists beside it.
REAL_PYTHON3="$(command -v python3)"
cat > "${BIN}/python3" <<STUB
#!/usr/bin/env bash
set -uo pipefail
if [[ -n "\${FAULT_ON:-}" ]]; then
  for arg in "\$@"; do
    if [[ "\${arg##*/}" == "\${FAULT_ON}" ]]; then
      [[ -s "\${arg%/*}/\${FAULT_AFTER}" ]] || exit 8
      exit 9
    fi
  done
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
  git -C "${REPO}" ls-files --cached --others --exclude-standard sim design \
    | grep -vE '^sim/[^/]+/(records|sizing)/' \
    | tar -C "${REPO}" -cf - -T - \
    | tar -C "${sb}" -xf -
  printf '%s' "${sb}"
}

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

# Capture one argument per line so a split path cannot look like a quoted one.
check_single_options() {
  local WORK="${TMP}/single work" REC="${TMP}/single record"
  local req="${WORK}/request.json" report="${REC}/reports/probe.json.gz"
  local report_args=(--report-out "${report}" --format json)
  local -x PATH="${BIN}:${PATH}" STUB_KLT_ARGV="${WORK}/argv"
  mkdir -p "${WORK}" "${REC}/reports"
  # shellcheck source=/dev/null
  source "${REPO}/sim/harness/common/run_klt.sh"
  run_klt "${req}" probe
  check "single: default scratch artifacts and no capacity wait" \
    "$(printf '%s\n' "${req}" --backend batch -o "${WORK}/probe" "${report_args[@]}")" "$(cat "${STUB_KLT_ARGV}")"
  run_klt "${req}" probe 1 600
  check "single: wait with scratch artifacts" \
    "$(printf '%s\n' "${req}" --backend batch --wait-for-capacity 600 -o "${WORK}/probe" "${report_args[@]}")" \
    "$(cat "${STUB_KLT_ARGV}")"
  STUB_KLT_REPORT=1 STUB_KLT_SIM_RC=4 run_klt "${req}" probe 1 37 "${REC}/resume artifacts"
  check "single: capacity wait and persistent artifact directory" \
    "$(printf '%s\n' "${req}" --backend batch --wait-for-capacity 37 -o "${REC}/resume artifacts" "${report_args[@]}")" \
    "$(cat "${STUB_KLT_ARGV}")"
  check "single: preserves the tolerated tool status" 4 "${KLT_LAST_RC}"
  check "single: archives redacted stderr alongside the report" \
    "stub klt sim: submitted to s3://<bucket>/jobs/stub" "$(cat "${REC}/reports/probe.stderr")"
}
check_single_options

echo "2. new_record: append-only guard and directory layout"

sb="$(new_sandbox "layout")"
# REC/WORK/STAMP are set by new_record inside this subshell on purpose: the
# assertions below are the subshell, so the values never need to escape it.
# shellcheck disable=SC2030,SC2031
if (
  set -euo pipefail
  # shellcheck source=/dev/null
  source "${sb}/sim/harness/common/setup.sh"
  parent="${TMP}/rec-parent"; mkdir -p "${parent}"
  new_record "${parent}" reports curves
  [[ -d "${REC}/reports" && -d "${REC}/curves" && -d "${WORK}" && "${WORK}" == "${sb}/sim/build/"* ]] || exit 91
  [[ "${REC}" == "${parent}/${STAMP}" ]] || exit 92
); then
  pass "new_record creates <parent>/<STAMP> with its subdirectories"
else
  fail "new_record creates <parent>/<STAMP> with its subdirectories"
fi

# The guard fires when the stamp already exists. STAMP is second-resolution, so
# retry if the clock ticks between pre-creating the directory and the call.
guard_rc=""
for _ in 1 2 3; do
  rc=0
  (
    set -euo pipefail
    # shellcheck source=/dev/null
    source "${sb}/sim/harness/common/setup.sh"
    parent="${TMP}/rec-dup"; mkdir -p "${parent}/$(date -u +%Y%m%dT%H%M%SZ)"
    new_record "${parent}" reports
  ) >/dev/null 2>&1 || rc=$?
  if [[ "${rc}" != 0 ]]; then guard_rc="${rc}"; break; fi
  rm -rf "${TMP}/rec-dup"
done
check "new_record refuses an existing record (append-only)" 4 "${guard_rc}"

# uutils mkdir (Ubuntu 26.04) can exit 0 without -p for a directory a racing caller has just
# created (issue #437). Stand in for the losing side of that race on any host: a mkdir that
# succeeds for an existing directory. The reservation must still refuse it.
LAX="${TMP}/bin-lax-mkdir"; mkdir -p "${LAX}"
cat > "${LAX}/mkdir" <<STUB
#!/usr/bin/env bash
[[ \$# == 1 && -d "\$1" ]] && exit 0
exec "$(command -v mkdir)" "\$@"
STUB
chmod +x "${LAX}/mkdir"
rc=0
(
  set -euo pipefail
  PATH="${LAX}:${PATH}"
  # shellcheck source=/dev/null
  source "${sb}/sim/harness/common/setup.sh"
  date() { echo 20000101T000000Z; }
  mkdir -p "${TMP}/rec-lax/20000101T000000Z"
  new_record "${TMP}/rec-lax" reports
) >/dev/null 2>&1 || rc=$?
check "new_record refuses an existing record when mkdir reports success for it" 4 "${rc}"

# Runs racing for one stamp (date is pinned): exactly one may get the record.
race="${TMP}/rec-race"
pids=()
for i in 1 2 3 4 5 6 7 8; do
  (
    set -euo pipefail
    # shellcheck source=/dev/null
    source "${sb}/sim/harness/common/setup.sh"
    date() { echo 20000101T000000Z; }
    # a refused caller exits inside new_record; new_work replaces this trap for the winner
    trap 'echo "${REC:-}" > "${TMP}/race.${i}.rec"' EXIT
    new_record "${race}" reports
    echo "${REC}" > "${TMP}/race.${i}.rec"
    echo "${i}" >> "${REC}/reports/owner"
    rm -rf "${WORK}"
  ) >/dev/null 2>"${TMP}/race.${i}.err" &
  pids+=("$!")
done
won=(); lost=0; statuses=()
for i in 1 2 3 4 5 6 7 8; do
  rc=0
  wait "${pids[i-1]}" || rc=$?
  statuses+=("${rc}")
  case "${rc}" in
    0) won+=("${i}") ;;
    4) lost=$((lost + 1)) ;;
  esac
done
owner="$(cat "${race}/20000101T000000Z/reports/owner" 2>/dev/null || true)"
if [[ "${#won[@]}" == 1 && "${lost}" == 7 && "${owner}" == "${won[0]}" ]]; then
  pass "new_record gives a raced stamp to exactly one run (seven exit 4, winner's record intact)"
else
  fail "new_record race: ${#won[@]} winners, ${lost} exit 4, owner file '${owner}' (want 1, 7, the winner)"
  for i in 1 2 3 4 5 6 7 8; do
    printf '    worker %s: exit %s, record %s, stderr: %s\n' "${i}" "${statuses[i-1]}" \
      "$(cat "${TMP}/race.${i}.rec" 2>/dev/null)" "$(cat "${TMP}/race.${i}.err")" >&2
  done
fi

rc=0
(
  # shellcheck source=/dev/null
  source "${sb}/sim/harness/common/setup.sh"
  new_record
) >/dev/null 2>&1 || rc=$?
check "new_record needs a record parent" 2 "${rc}"

# Interleave two invocations of the real array runner at the SNM submit. While
# the typical request is in use, the fleet stub runs the grid up to that same
# submit and fails it. Then the typical submit reads its still-live request.
# Exercise logical and physical spellings even on hosts with a physical TMPDIR.
ln -s "$(new_sandbox "overlap")" "${TMP}/overlap-link"
sb="${TMP}/overlap-link"
echo "sibling request" > "${sb}/sim/array/.req_snm.json"
typ=20000101T000001Z
grid=20000101T000002Z
rc=0
(
  export sb grid stamp="${typ}"
  export PATH="${BIN}:${PATH}" PDK_ROOT="${STUB_PDK}" PDK=ihp-sg13g2
  date() { echo "${stamp}"; }
  klt() {
    if [[ "$1" == sim && "$2" == */.req_snm.json ]]; then
      echo "$2" > "${sb}/${stamp}.path"
      if [[ "${stamp}" != "${grid}" ]]; then
        local inner_rc=0
        stamp="${grid}" "${sb}/sim/array/run_array.sh" || inner_rc=$?
        echo "${inner_rc}" > "${sb}/grid.rc"
      fi
      cp "$2" "${sb}/${stamp}.json"
      return 5
    fi
    command klt "$@"
  }
  export -f date klt
  "${sb}/sim/array/run_array.sh" --typical
) >"${TMP}/overlap.out" 2>"${TMP}/overlap.err" || rc=$?
check "typical run reached its injected fleet failure" 6 "${rc}"
check "grid run reached its injected fleet failure" 6 "$(cat "${sb}/grid.rc")"
check "a request beside the benches survives both runs" "sibling request" "$(cat "${sb}/sim/array/.req_snm.json")"
if python3 -I - "${sb}" "${typ}" "${grid}" <<'PY_OVERLAP'
import json
import sys
from pathlib import Path

sb = Path(sys.argv[1])
array = sb / "sim/array"
work_dirs = set()
for stamp, processes in zip(sys.argv[2:], [1, 5]):
    path = Path((sb / f"{stamp}.path").read_text().strip())
    request = json.loads((sb / f"{stamp}.json").read_text())
    assert len(request["corners"]["process"]) == processes, (stamp, request["corners"])
    assert (path.parent / request["netlist"]).resolve().samefile(array / "bench_snm.cir")
    assert path.parent.parent.samefile(sb / "sim/build") and not path.parent.exists(), path
    work_dirs.add(path.parent.resolve())
    assert (array / "records" / stamp / "negctl/request_snm.json").is_file()
assert len(work_dirs) == 2, work_dirs
PY_OVERLAP
then
  pass "overlapping runs submit their own SNM requests, clean up and keep both records"
else
  fail "overlapping runs submit their own SNM requests, clean up and keep both records"
fi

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
    rdir="${word_rec}/receipts/pilot_${label}"
    [[ -s "${rdir}/submit.json" && -s "${word_rec}/requests/request_pilot_${label}.submission.json" ]] || ok=0
    jq -e '.job_id == "klt-sim-stub00001" and .bucket == "<bucket>" and
           .job_uri == ("s3://<bucket>/jobs/" + .job_id)' "${rdir}/submit.json" >/dev/null || ok=0
    grep -qF 's3://<bucket>/jobs/stub' "${rdir}/submit.stderr" || ok=0
  done
  [[ "$(grep -c 'submit-only' "${TMP}/stub.log")" == 4 ]] || ok=0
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

echo "4. a mid-series failure removes the private work directory"

leak_check() { # <runner> <completed-request> <failing-request> [runner args...]
  local runner="$1" first="$2" second="$3" sb rc
  shift 3
  local label="${runner}${*:+ $*}"
  sb="$(new_sandbox "leak")"
  rc="$(FAULT_AFTER="${first}" FAULT_ON="${second}" run_script "${sb}" "sim/${runner}" "$@")"
  check "${label}: injected failure after ${first} was written" 9 "${rc}"
  if [[ -d "${sb}/sim/build" && -z "$(find "${sb}/sim/build" -mindepth 1 -print -quit)" &&
        -z "$(find "${sb}/sim/${runner%/*}" -maxdepth 1 -name '.*.json' -print -quit)" ]]; then
    pass "${label}: all transient requests cleaned up"
  else
    fail "${label}: expected an empty sim/build and no transient requests beside the benches"
  fi
}

leak_check bitcell/run_bitcell.sh .typ_snm.json .typ_write.json
leak_check column/run_column.sh .req_read.json .req_write.json
leak_check array/run_array.sh .req_snm.json .req_write.json
leak_check array/run_write_mc.sh .req_wmc_main.json .req_wmc_repeat.json
leak_check macro/run_macro.sh .req_pulse_high.json .req_pulse_low.json
leak_check macro/run_macro.sh .req_pulse_high.json .req_pulse_low.json --probe

echo "5. run_smoke.sh (local ngspice, no klt) still runs end to end"

sb="$(new_sandbox "engineer's checkout | smoke")"
cp -R "${STUB_PDK}" "${sb}/local-pdk"
rc="$(STUB_PDK=local-pdk run_script "${sb}" sim/pdk-smoke/run_smoke.sh)"
check "run_smoke.sh loads the checkout-relative PDK from a path containing spaces" 0 "${rc}"
rec="$(find "${sb}/sim/pdk-smoke/records" -mindepth 1 -maxdepth 1 -type d | head -1)"
if [[ -n "${rec}" && -f "${rec}/record.json" && -d "${rec}/netlists" && -d "${rec}/logs" ]]; then
  pass "run_smoke.sh writes records/<STAMP>/ with netlists/, logs/ and record.json"
else
  fail "run_smoke.sh writes records/<STAMP>/ with netlists/, logs/ and record.json"
fi
check "all four logs redact the local PDK path" 4 \
  "$(grep -lF 'Loading ${PDK_ROOT}/' "${rec}"/logs/*.log | wc -l)"
# Relocate the PDK and replay the archived decks after the runner cleaned up WORK.
replay="${TMP}/smoke-replay"
mkdir "${replay}"
mv "${sb}/local-pdk" "${replay}/relocated pdk"
decks=("${rec}"/netlists/*.cir)
check "four smoke decks are archived" 4 "${#decks[@]}"
for deck in "${decks[@]}"; do
  sed 's|${PDK_ROOT}|./relocated pdk|g' "${deck}" > "${replay}/replay.cir"
  if (cd "${replay}" && "${BIN}/ngspice" -b replay.cir >/dev/null); then
    pass "archived ${deck##*/} resolves the relocated PDK"
  else
    fail "archived ${deck##*/} resolves the relocated PDK"
  fi
done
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

# wrdata splits its filename at spaces (the stub does too), so a checkout path
# with a space must not reach the deck. The PDK path stays space-free.
sb="$(new_sandbox "smoke space")"
got="$(run_script "${sb}" sim/pdk-smoke/run_smoke.sh)"
check "run_smoke.sh exits 0 from a checkout path with a space" 0 "${got}"
rec="$(find "${sb}/sim/pdk-smoke/records" -mindepth 1 -maxdepth 1 -type d | head -1)"
check "every sweep is archived from a checkout path with a space" 4 \
  "$(find "${rec}/logs" -name '*.sweep.txt' -size +0 | wc -l)"
if grep -qF "${sb}" "${rec}"/netlists/*.cir; then
  fail "run_smoke.sh keeps the checkout path out of the archived decks"
else
  pass "run_smoke.sh keeps the checkout path out of the archived decks"
fi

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

if [[ "${FAILED}" == 0 ]]; then
  echo "test_setup.sh: all checks passed"
else
  echo "test_setup.sh: FAILURES above" >&2
  exit 1
fi
