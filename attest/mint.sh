#!/usr/bin/env bash
# Mint a T1 attestation envelope in this directory (issue #155). Run from
# anywhere:   ./attest/mint.sh 10
#
# Envelopes are append-only evidence: never hand-edit one to change a result.
# A re-mint after a change to a path the inventory content-hashes is a new
# result -- commit it as such and say why in the commit message (git history is
# the trail). CI only ever `--check`s these envelopes; it must never re-sign
# them, because a gate that re-signs itself is not a gate.
#
# WHY THIS ALWAYS ROUTES THROUGH uvx AT THE CI PIN, NEVER THE HOST `klt`
# ---------------------------------------------------------------------
# CI grades these envelopes with a pinned klayout-tools (`KLT_VERSION` in
# .github/workflows/signoff.yml), so the committed artifact has to be reproducible
# by anyone at that pin. Measured 2026-11-14 against origin/main @ eed93e9, on
# item 10:
#
#   * pinned klt, `-o FILE`              -- reproduces the committed
#     attest/item10.envelope.json byte-identically (`cmp` clean). The envelope
#     carries no timestamp, so the mint is deterministic.
#   * host klt, `-o FILE`                -- the pinned `--check` reports
#     `status: match`, exit 0. It PASSES. What is wrong with it is that it
#     stamps `provenance.klt_version` in a *committed* artifact with an
#     unreleased dev-build string (measured: "0.9.2.dev1024+g8da9718f0cb6"),
#     which nobody can reproduce later. That -- committed-artifact determinism
#     -- is the reason this script refuses the host tool.
#   * host klt, `--format json > FILE`   -- additionally emits a top-level
#     `manifest_entry` block, and the pinned `--check` on that envelope exits 3
#     naming `manifest_entry`. This is the separate foot-gun in the reflex form.
#
# So do NOT read this as "CI rejects any host-klt envelope" -- that claim was
# measured FALSE (the `-o` form passes the pinned check). Two distinct reasons:
# determinism for the `-o` form, an outright rc=3 for `--format json >`.
# Hence: `-o`, never `--format json >`; and `uvx --from`, never bare `klt`.
#
# This deliberately diverges from layout/reports/generate.sh, which calls the
# host `klt` directly. That is right for DRC/LVS reports (newest deck wins) and
# wrong here (the artifact is graded at a pin and records the minting version).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# shellcheck source=/dev/null
source "$ROOT/scripts/klt_pin.sh"

# Only ever read the pin; a sixth hardcoded copy is exactly the bug.
# ATTEST_MINT_CI_WORKFLOW is a test hook (point it at a copy of a workflow to
# exercise the unparseable-pin branch) -- not for normal use.
PIN_SOURCE="${ATTEST_MINT_CI_WORKFLOW:-.github/workflows/signoff.yml}"

die() { printf '%s\n' "$@" >&2; exit 1; }

pin_sync_set() {
  cat >&2 <<'EOS'

The klt pin is recorded at 5 sites, which must be kept in sync:
  .github/workflows/signoff.yml   KLT_VERSION (read by scripts/klt_pin.sh)
  README.md                       signoff-record mint invocation
  README.md                       item 10 --check invocation
  manifests/README.md             grading invocation
  manifests/README.md             the "Bump both together" prose
Find the current locations with:
  git grep -nE '^[[:space:]]*KLT_VERSION:|klayout-tools==[0-9]|^Graded with klayout-tools release' \
    -- .github/workflows/signoff.yml README.md manifests/README.md
EOS
}

# The old unlock note here -- "waiting on a klayout-tools *release* carrying
# --skip-local-only", filed as 2AMLogic/klayout-tools#5694 -- is RESOLVED:
# 0.9.2 shipped the flag (#5209). Items 1 and 9 mint again through the
# refresh path below. The flag requires --attest plus -o and carries each
# skipped local_only command's committed outcome from the existing envelope,
# so it is a refresh of committed evidence, never a cold mint.

usage() {
  cat >&2 <<'EOS'
usage: ./attest/mint.sh <item> [REGENERATED_HASH]

Mints attest/item<item>.envelope.json with the CI-pinned klayout-tools.

  1    refresh-mints the design-checks envelope (--skip-local-only carries
       the 25 local_only entries' committed outcomes; no PDK needed)
  2    mints the layout envelope from layout/sram_256x32/macro.gds. Needs
       REGENERATED_HASH from a run of
       ./layout/reports/generate-macro-bitcell-psd.sh --gds-hash
       This observed digest must match the signoff stream.
  9    refresh-mints the sim envelope (--skip-local-only skips the fleet
       cold start, carrying its committed outcome; no fleet submit)
  10   mints the repo-hygiene envelope

There is deliberately no "mint everything" mode: each envelope is evidence,
and a blanket re-sign is how an unreviewed result gets committed.
EOS
  exit 2
}

[ "$#" -ge 1 ] || usage
ITEM="$1"
shift

REGENERATED_HASH=""
case "$ITEM" in
  1|9|10)
    # mintable below; 1 and 9 refresh through the --skip-local-only path
    [ "$#" -eq 0 ] || usage
    ;;
  2)
    [ "$#" -eq 1 ] || usage
    REGENERATED_HASH="$1"
    [[ "$REGENERATED_HASH" =~ ^sha256:[0-9a-f]{64}$ ]] || die \
      "refusing to mint item 2: REGENERATED_HASH must be sha256: followed by" \
      "64 lowercase hex digits -- the hash your own run of the generator" \
      "produced -- not '$REGENERATED_HASH'." \
      "" \
      "Nothing was launched, no file written."
    ;;
  *)
    die "unknown attestation item: '$ITEM'" \
        "" \
        "Mintable: 1, 2, 9 (refresh-only, --skip-local-only) and 10." \
        "No file was written."
    ;;
esac

ENVELOPE="attest/item${ITEM}.envelope.json"
SKIP_LOCAL_ONLY=()

if [ "$ITEM" = 2 ]; then
  STREAM="layout/sram_256x32/macro.gds"
  GENERATOR="./layout/reports/generate-macro-bitcell-psd.sh --gds-hash"
  [ -f "$STREAM" ] || die "layout stream not found: $STREAM"
  STREAM_HASH="$(sha256sum -- "$STREAM")"
  STREAM_HASH="sha256:${STREAM_HASH%% *}"
  [ "$REGENERATED_HASH" = "$STREAM_HASH" ] || die \
    "refusing to mint item 2: regenerated hash $REGENERATED_HASH does not match $STREAM ($STREAM_HASH)." \
    "Regenerate the signoff stream with $GENERATOR."
  ATTEST_ARGS=(--input "$STREAM" --generator "$GENERATOR" \
    --regenerated-hash "$REGENERATED_HASH")
  VERIFY_ARGS="--input $STREAM --generator \"$GENERATOR\" --regenerated-hash $REGENERATED_HASH"
else
  INVENTORY="attest/item${ITEM}.json"
  [ -f "$INVENTORY" ] || die "inventory not found: $INVENTORY"

  # 0.9.2's --skip-local-only (2AMLogic/klayout-tools#5209, shipped in the
  # 0.9.2 release; the release gap tracked as #5694 is thereby closed) does not
  # run the inventory's local_only commands: it requires --attest plus -o and
  # carries each skipped command's committed outcome from the existing envelope
  # (recorded as skipped_checks / "[SKIP] ... committed outcome: pass"). That
  # makes it a REFRESH of committed evidence, never a cold mint -- with no
  # committed envelope there is nothing to carry outcomes from, so the refusal
  # below states that distinction instead of silently minting a hollow one.
  #
  # The decision is made on the inventory's CONTENT (any object whose local_only
  # is the boolean true), never its text: a compact or re-indented inventory with
  # unchanged data must not silently drop --skip-local-only, because without it
  # `klt signoff --attest` generates and runs the fleet cold start. A parser that
  # is missing, or an inventory that does not parse to a count, stops the script
  # before anything is minted -- an error must not fall through to the ordinary
  # mint path.
  command -v jq >/dev/null 2>&1 || die \
      "jq is required to read $INVENTORY and was not found on PATH." \
      "Nothing was launched and no file was written."
  LOCAL_ONLY_COUNT="$(jq -r '[.. | objects | select(.local_only == true)] | length' \
    "$INVENTORY" 2>/dev/null)" || LOCAL_ONLY_COUNT=""
  case "$LOCAL_ONLY_COUNT" in
    ''|*[!0-9]*)
      die "cannot parse $INVENTORY as JSON (unreadable, empty or malformed)." \
          "Refusing to guess whether it has local_only entries. Nothing was" \
          "launched and no file was written."
      ;;
  esac
  if [ "$LOCAL_ONLY_COUNT" -gt 0 ]; then
    [ -f "$ENVELOPE" ] || die "refusing to cold-mint item $ITEM." \
        "" \
        "attest/item${ITEM}.json carries local_only entries, so this script" \
        "passes --skip-local-only -- and that flag requires -o to point at an" \
        "existing envelope, whose committed outcomes it carries for the skipped" \
        "commands. With no committed envelope there is nothing to carry from," \
        "so a cold mint here would be an evidence-less one: mint item $ITEM" \
        "once on a host that can run its local_only commands, commit that" \
        "envelope, and refresh it here afterwards. Nothing was launched and no" \
        "file was written."
    SKIP_LOCAL_ONLY=(--skip-local-only)
  else
    SKIP_LOCAL_ONLY=()
  fi
  ATTEST_ARGS=(--inventory "$INVENTORY" ${SKIP_LOCAL_ONLY[@]+"${SKIP_LOCAL_ONLY[@]}"})
  VERIFY_ARGS="--inventory $INVENTORY"
fi

PIN="$(signoff_klt_pin ${ATTEST_MINT_CI_WORKFLOW:+"$ATTEST_MINT_CI_WORKFLOW"})" || {
  printf '%s\n' \
    "refusing to mint rather than falling back to a default pin, which" \
    "would silently commit an envelope graded against a version nobody declared." >&2
  pin_sync_set
  exit 1
}

# -o into a temp file, then mv: a failed mint must not leave a truncated
# envelope behind. (klt's -o already writes nothing on exit 3 --
# 2AMLogic/klayout-tools#5538 -- so this is belt-and-braces, and cheap.)
# On the --skip-local-only refresh path the -o file is ALSO the source of the
# committed outcomes carried for skipped local_only commands, so the temp is
# seeded with the committed envelope's bytes first: identical outcomes, and a
# failed refresh still leaves the committed envelope untouched.
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

if [ ${#SKIP_LOCAL_ONLY[@]} -gt 0 ]; then
  cp "$ENVELOPE" "$WORK/envelope.json"
fi

echo "minting $ENVELOPE with klayout-tools==$PIN (pin from $PIN_SOURCE)" >&2
uvx --from "klayout-tools==$PIN" klt signoff --attest "$ITEM" \
  "${ATTEST_ARGS[@]}" -o "$WORK/envelope.json"

mv "$WORK/envelope.json" "$ENVELOPE"
echo "wrote $ENVELOPE" >&2
echo "verify with: uvx --from \"klayout-tools==$PIN\" klt signoff --attest $ITEM $VERIFY_ARGS --check $ENVELOPE" >&2
