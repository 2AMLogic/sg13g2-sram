#!/usr/bin/env bash
# Unit tests for scripts/klt_pin.sh (issue #313).
# Runs against both the live repo and isolated temp repos with stubbed uvx.
#   ./scripts/test_klt_pin.sh
set -uo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
FAILS=0

ok()   { printf 'ok   %s\n' "$1"; }
fail() { printf 'FAIL %s\n' "$1" >&2; FAILS=$((FAILS + 1)); }

# 1. Live repo: signoff_klt_pin returns the committed pin from any cwd
LIVE_PIN="$(
  set -euo pipefail
  cd "$TMP"
  # shellcheck source=/dev/null
  source "$SRC/scripts/klt_pin.sh"
  signoff_klt_pin
)"
EXPECTED_PIN="$(sed -n 's/^[[:space:]]*KLT_VERSION:[[:space:]]*"\([^"]\{1,\}\)"[[:space:]]*$/\1/p' "$SRC/.github/workflows/signoff.yml" | head -n 1)"
if [ -n "$LIVE_PIN" ] && [ "$LIVE_PIN" = "$EXPECTED_PIN" ]; then
  ok "live repo pin from outside repo: $LIVE_PIN"
else
  fail "live repo pin: expected '$EXPECTED_PIN', got '$LIVE_PIN'"
fi

# Helper: build a temp repo copy with scripts/klt_pin.sh
make_repo() {
  local r="$TMP/$1"
  mkdir -p "$r/scripts" "$r/.github/workflows"
  cp "$SRC/scripts/klt_pin.sh" "$r/scripts/"
  printf '%s' "$r"
}

# 2. Both workflows match -> succeeds
R="$(make_repo match)"
printf 'env:\n  KLT_VERSION: "1.2.3"\n' >"$R/.github/workflows/signoff.yml"
printf 'env:\n  KLT_VERSION: "1.2.3"\n' >"$R/.github/workflows/ci.yml"
OUT="$(bash -c 'set -euo pipefail; source "$1/scripts/klt_pin.sh"; signoff_klt_pin' _ "$R" 2>"$TMP/err")"
if [ "$OUT" = "1.2.3" ]; then
  ok "matching signoff.yml and ci.yml -> 1.2.3"
else
  fail "matching workflows: got '$OUT' (err: $(cat "$TMP/err"))"
fi

# 3. Only signoff.yml present (no ci.yml) -> succeeds
R="$(make_repo signoff-only)"
printf 'env:\n  KLT_VERSION: "2.0.1"\n' >"$R/.github/workflows/signoff.yml"
OUT="$(bash -c 'set -euo pipefail; source "$1/scripts/klt_pin.sh"; signoff_klt_pin' _ "$R" 2>"$TMP/err")"
if [ "$OUT" = "2.0.1" ]; then
  ok "signoff.yml without ci.yml -> 2.0.1"
else
  fail "signoff-only: got '$OUT' (err: $(cat "$TMP/err"))"
fi

# 4. Missing signoff.yml -> fails with diagnostic
R="$(make_repo missing)"
if bash -c 'set -euo pipefail; source "$1/scripts/klt_pin.sh"; signoff_klt_pin' _ "$R" >"$TMP/out" 2>"$TMP/err"; then
  fail "missing signoff.yml unexpectedly succeeded"
elif grep -q 'does not exist' "$TMP/err"; then
  ok "missing signoff.yml refused"
else
  fail "missing signoff.yml: unexpected stderr '$(cat "$TMP/err")'"
fi

# 5. Empty, missing, or commented-out KLT_VERSION -> fails
for case_name in empty none commented; do
  R="$(make_repo "bad-$case_name")"
  case "$case_name" in
    empty)     printf 'env:\n  KLT_VERSION: ""\n' >"$R/.github/workflows/signoff.yml" ;;
    none)      printf 'env:\n  OTHER: "1.0.0"\n' >"$R/.github/workflows/signoff.yml" ;;
    commented) printf 'env:\n  # KLT_VERSION: "0.9.2"\n' >"$R/.github/workflows/signoff.yml" ;;
  esac
  if bash -c 'set -euo pipefail; source "$1/scripts/klt_pin.sh"; signoff_klt_pin' _ "$R" >"$TMP/out" 2>"$TMP/err"; then
    fail "bad signoff.yml ($case_name) unexpectedly succeeded"
  elif grep -q 'cannot parse KLT_VERSION' "$TMP/err"; then
    ok "bad signoff.yml ($case_name) refused"
  else
    fail "bad signoff.yml ($case_name): unexpected stderr '$(cat "$TMP/err")'"
  fi
done

# 6. signoff.yml and ci.yml disagree -> fails with mismatch diagnostic
R="$(make_repo mismatch)"
printf 'env:\n  KLT_VERSION: "0.9.2"\n' >"$R/.github/workflows/signoff.yml"
printf 'env:\n  KLT_VERSION: "0.9.1"\n' >"$R/.github/workflows/ci.yml"
if bash -c 'set -euo pipefail; source "$1/scripts/klt_pin.sh"; signoff_klt_pin' _ "$R" >"$TMP/out" 2>"$TMP/err"; then
  fail "workflow mismatch unexpectedly succeeded"
elif grep -q 'KLT_VERSION mismatch' "$TMP/err"; then
  ok "signoff.yml/ci.yml mismatch refused"
else
  fail "workflow mismatch: unexpected stderr '$(cat "$TMP/err")'"
fi

# 7. Unparseable ci.yml when present -> fails
R="$(make_repo bad-ci)"
printf 'env:\n  KLT_VERSION: "0.9.2"\n' >"$R/.github/workflows/signoff.yml"
printf 'env:\n  KLT_VERSION: ""\n' >"$R/.github/workflows/ci.yml"
if bash -c 'set -euo pipefail; source "$1/scripts/klt_pin.sh"; signoff_klt_pin' _ "$R" >"$TMP/out" 2>"$TMP/err"; then
  fail "unparseable ci.yml unexpectedly succeeded"
elif grep -q 'cannot parse KLT_VERSION' "$TMP/err"; then
  ok "unparseable ci.yml refused"
else
  fail "unparseable ci.yml: unexpected stderr '$(cat "$TMP/err")'"
fi

# 8. Explicit workflow override reads only the supplied file
R="$(make_repo override)"
printf 'env:\n  KLT_VERSION: "0.9.2"\n' >"$R/.github/workflows/signoff.yml"
printf 'env:\n  KLT_VERSION: "0.0.0"\n' >"$R/.github/workflows/ci.yml"
printf 'env:\n  KLT_VERSION: "9.8.7"\n' >"$R/custom.yml"
OUT="$(bash -c 'set -euo pipefail; source "$1/scripts/klt_pin.sh"; signoff_klt_pin "$1/custom.yml"' _ "$R" 2>"$TMP/err")"
if [ "$OUT" = "9.8.7" ]; then
  ok "explicit workflow override -> 9.8.7"
else
  fail "explicit workflow override: got '$OUT' (err: $(cat "$TMP/err"))"
fi

# 9. signoff_klt invokes uvx with pinned klayout-tools, preserves arg boundaries and exit code
mkdir -p "$TMP/bin"
cat >"$TMP/bin/uvx" <<'EOS'
#!/usr/bin/env bash
printf '%s\n' "$@" >"$STUB_ARGV"
exit "${STUB_RC:-0}"
EOS
chmod +x "$TMP/bin/uvx"

R="$(make_repo runner)"
printf 'env:\n  KLT_VERSION: "0.9.2"\n' >"$R/.github/workflows/signoff.yml"
printf 'env:\n  KLT_VERSION: "0.9.2"\n' >"$R/.github/workflows/ci.yml"
STUB_ARGV="$TMP/argv.txt" PATH="$TMP/bin:$PATH" \
  bash -c 'set -euo pipefail; source "$1/scripts/klt_pin.sh"; signoff_klt drc --check "path with spaces.json"' _ "$R"
EXPECTED_ARGV=$'--from\nklayout-tools==0.9.2\nklt\ndrc\n--check\npath with spaces.json'
if [ "$(cat "$TMP/argv.txt")" = "$EXPECTED_ARGV" ]; then
  ok "signoff_klt argv and boundary preservation"
else
  fail "signoff_klt argv mismatch: $(cat "$TMP/argv.txt")"
fi

RC=0
STUB_RC=3 STUB_ARGV="$TMP/argv.txt" PATH="$TMP/bin:$PATH" \
  bash -c 'set -euo pipefail; source "$1/scripts/klt_pin.sh"; signoff_klt erc' _ "$R" || RC=$?
if [ "$RC" -eq 3 ]; then
  ok "signoff_klt propagates exit status (3)"
else
  fail "signoff_klt exit propagation: expected 3, got $RC"
fi

# 10-12. The macro CI install step (layout-macro-tests.yml) installs the pin
#        signoff_klt_pin resolves, not a literal (issue #320).
# step_run WORKFLOW "STEP NAME" -> the step's run script: a plain scalar, or a
# block body dedented. Nonzero when the step or its run is absent.
step_run() { # workflow step-name
  awk -v want="$2" '
    function indent(s) { match(s, /^ */); return RLENGTH }
    body {
      if ($0 ~ /^[[:space:]]*$/) { print ""; next }
      if (indent($0) < n) exit
      print substr($0, n + 1); next
    }
    waiting && $0 ~ /^[[:space:]]*$/ { next }
    waiting { n = indent($0); waiting = 0; body = 1; print substr($0, n + 1); next }
    /^[[:space:]]*- name: / { instep = ($0 ~ ("^[[:space:]]*- name: " want "$")); next }
    instep && /^[[:space:]]*run:/ {
      rest = $0; sub(/^[[:space:]]*run:[[:space:]]*/, "", rest)
      if (rest ~ /^[|>][-+]?$/) { waiting = 1; next }
      print rest; found = 1; exit
    }
    END { if (!found && !body) exit 1 }
  ' "$1"
}

cat >"$TMP/bin/pip" <<'EOS'
#!/usr/bin/env bash
printf '%s\n' "$@" >"$STUB_ARGV"
exit "${STUB_RC:-0}"
EOS
chmod +x "$TMP/bin/pip"

# run_install_step DIR -> the install step, run from DIR as Actions runs `run:`
# without `shell:` (bash -e {0}), with pip stubbed to record its argv.
run_install_step() { # dir
  ( cd "$1" && PATH="$TMP/bin:$PATH" STUB_ARGV="$TMP/pip-argv.txt" bash -e "$TMP/install-step.sh" ) 2>"$TMP/err"
}

# with_pin WORKFLOW PIN -> the workflow with its KLT_VERSION declaration rewritten.
with_pin() { sed "s/KLT_VERSION: \"[^\"]*\"/KLT_VERSION: \"$2\"/" "$1"; }

# make_macro_repo NAME SIGNOFF_PIN CI_PIN -> sets R to a scratch copy of the pin
# helper, the install step and both KLT_VERSION workflows.
make_macro_repo() { # name signoff-pin ci-pin
  R="$TMP/$1"
  mkdir -p "$R/scripts" "$R/.github/workflows"
  cp "$SRC/scripts/klt_pin.sh" "$R/scripts/"
  cp "$TMP/install-step.sh" "$R/install-step.sh"
  with_pin "$SRC/.github/workflows/signoff.yml" "$2" >"$R/.github/workflows/signoff.yml"
  with_pin "$SRC/.github/workflows/ci.yml" "$3" >"$R/.github/workflows/ci.yml"
}

STEP="$(step_run "$SRC/.github/workflows/layout-macro-tests.yml" "Install pinned klayout-tools")" \
  || fail "macro workflow: no run script for the klayout-tools install step"
printf '%s\n' "$STEP" >"$TMP/install-step.sh"

# 10. Committed declarations: the step installs the signoff.yml pin
rm -f "$TMP/pip-argv.txt"
if run_install_step "$SRC" && [ "$(cat "$TMP/pip-argv.txt" 2>/dev/null)" = $'install\nklayout-tools=='"$EXPECTED_PIN" ]; then
  ok "macro install step at the committed pin -> klayout-tools==$EXPECTED_PIN"
else
  fail "macro install step at the committed pin: pip argv '$(cat "$TMP/pip-argv.txt" 2>/dev/null)' (err: $(cat "$TMP/err"))"
fi

# 11. Bumping only the two declarations moves the macro install with them
make_macro_repo bump 0.9.3 0.9.3
rm -f "$TMP/pip-argv.txt"
if run_install_step "$R" && [ "$(cat "$TMP/pip-argv.txt" 2>/dev/null)" = $'install\nklayout-tools==0.9.3' ]; then
  ok "two-declaration bump -> macro step installs klayout-tools==0.9.3"
else
  fail "two-declaration bump: pip argv '$(cat "$TMP/pip-argv.txt" 2>/dev/null)' (err: $(cat "$TMP/err"))"
fi

# 12. Declarations that disagree or cannot be read stop the step before pip runs
for case_name in mismatch missing; do
  make_macro_repo "stop-$case_name" 0.9.2 0.9.1
  case "$case_name" in
    mismatch) diag='KLT_VERSION mismatch' ;;
    missing)  rm "$R/.github/workflows/signoff.yml"; diag='does not exist' ;;
  esac
  rm -f "$TMP/pip-argv.txt"
  run_install_step "$R"; RC=$?
  if [ "$RC" -ne 0 ] && [ ! -e "$TMP/pip-argv.txt" ] && grep -q "$diag" "$TMP/err"; then
    ok "bad declarations ($case_name): step exits before pip"
  else
    fail "bad declarations ($case_name): rc=$RC pip-argv='$(cat "$TMP/pip-argv.txt" 2>/dev/null)' (err: $(cat "$TMP/err"))"
  fi
done

if [ "$FAILS" -eq 0 ]; then
  echo "all passed"
else
  echo "$FAILS failed"
  exit 1
fi
