# Source me:  source "$ROOT/scripts/klt_pin.sh"
#
# Single reader for the klayout-tools signoff pin (KLT_VERSION in
# .github/workflows/signoff.yml, verified against .github/workflows/ci.yml).
#
# Exposes:
#   signoff_klt_pin [workflow]   print the pinned version (e.g. 0.9.2) on stdout,
#                                or diagnose on stderr and return 1. With no
#                                argument, reads .github/workflows/signoff.yml
#                                and verifies .github/workflows/ci.yml matches
#                                when present.
#   signoff_klt [args...]        invoke `uvx --from "klayout-tools==<pin>" klt`
#                                at the signoff pin.
#   signoff_klt_at PIN [args...] invoke klt with a previously resolved pin.
#
# This file is sourced, not executed, so it has no shebang.
# shellcheck shell=bash

_klt_pin_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
_KLT_PIN_REPO="$(cd "${_klt_pin_dir}/.." && pwd)"
unset _klt_pin_dir

_parse_klt_version() {
  local wf="$1" pin
  if [ ! -f "$wf" ]; then
    printf '%s\n' "${0##*/}: cannot read KLT_VERSION: $wf does not exist" >&2
    return 1
  fi
  pin="$(sed -n \
    '/^[[:space:]]*KLT_VERSION:[[:space:]]*"[^"]\{1,\}"[[:space:]]*$/{s/^[[:space:]]*KLT_VERSION:[[:space:]]*"\([^"]\{1,\}\)"[[:space:]]*$/\1/p;q;}' \
    "$wf")"
  if [ -z "$pin" ]; then
    printf '%s\n' "${0##*/}: cannot parse KLT_VERSION from $wf" >&2
    return 1
  fi
  printf '%s\n' "$pin"
}

# Optional workflow path argument is used by callers such as attest/mint.sh.
# shellcheck disable=SC2120
signoff_klt_pin() {
  if [ "$#" -gt 0 ]; then
    _parse_klt_version "$1"
    return $?
  fi
  local signoff_wf="${_KLT_PIN_REPO}/.github/workflows/signoff.yml"
  local ci_wf="${_KLT_PIN_REPO}/.github/workflows/ci.yml"
  local pin ci_pin
  pin="$(_parse_klt_version "$signoff_wf")" || return 1
  if [ -f "$ci_wf" ]; then
    ci_pin="$(_parse_klt_version "$ci_wf")" || return 1
    if [ "$pin" != "$ci_pin" ]; then
      printf '%s\n' \
        "${0##*/}: KLT_VERSION mismatch: $signoff_wf has '$pin', $ci_wf has '$ci_pin'" >&2
      return 1
    fi
  fi
  printf '%s\n' "$pin"
}

signoff_klt() {
  local pin
  # shellcheck disable=SC2119
  pin="$(signoff_klt_pin)" || return $?
  signoff_klt_at "$pin" "$@"
}

signoff_klt_at() {
  local pin="$1"
  shift
  uvx --from "klayout-tools==${pin}" klt "$@"
}
