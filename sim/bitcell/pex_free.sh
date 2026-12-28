# Source me:  source "${REPO}/sim/bitcell/pex_free.sh"
#
# The PDK-free bitcell extraction, stated once (issue #412): the one
# `klt pex --extract-only` command that both the post-layout mint
# (sim/bitcell/run_pex.sh stage 1) and its reproducibility check
# (layout/verify.sh step 11, issue #228) run, plus the checks each made on
# its result. The parasitic extraction `klt pex` performs is deterministic,
# so this run must reproduce the netlist digest the committed
# sim/bitcell/records/<UTC>/ record pins -- with no PDK install (CI has
# none). The measured (PDK-bound, batch-fleet) legs are not this helper's.
#
# Exposes:
#   pex_free_extract PIN GDS REF SCRATCH
#       Run the extraction at an already resolved klt pin PIN -- through
#       signoff_klt_at (scripts/klt_pin.sh), never the host `klt`, a dev
#       build -- on GDS against the reference netlist REF, with every output
#       under SCRATCH: free.spice, free-envelope.json, free-out/ and
#       free.stderr. On success sets PEX_FREE_NETLIST and PEX_FREE_ENVELOPE
#       (the first two paths) and returns 0. --extract-only measures nothing,
#       so exit 4 with a `not_checked` envelope in mode `extract-only` is the
#       result; any other tool exit or envelope returns 1 with a diagnostic
#       on stderr, and the caller keeps its own exit code (6 in the mint, 1
#       in the verifier) and its own pin policy: the mint resolves the
#       signoff pin once for both its stages, the verifier takes the selected
#       record's tool.klt_pin.
#
# This file is sourced, not executed, so it has no shebang.
# shellcheck shell=bash

_pex_free_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "${_pex_free_dir}/../../scripts/klt_pin.sh"
unset _pex_free_dir

pex_free_extract() {
  local pin="$1" gds="$2" ref="$3" scratch="$4" rc=0
  PEX_FREE_NETLIST="${scratch}/free.spice"
  PEX_FREE_ENVELOPE="${scratch}/free-envelope.json"
  signoff_klt_at "$pin" pex "$gds" --deck sg13g2 --extract-only --reference-netlist "$ref" \
    -o "$PEX_FREE_NETLIST" --envelope-out "$PEX_FREE_ENVELOPE" \
    --outdir "${scratch}/free-out" --format json >/dev/null 2> "${scratch}/free.stderr" || rc=$?
  if [[ "$rc" -ne 4 ]]; then
    echo "${0##*/}: PDK-free klt pex --extract-only at klayout-tools==${pin} exited $rc (want 4)" >&2
    tail -5 "${scratch}/free.stderr" >&2 || true
    return 1
  fi
  python3 -I - "$PEX_FREE_ENVELOPE" <<'PY' || return 1
import json, sys
d = json.load(open(sys.argv[1]))
assert d["status"] == "not_checked", d["status"]
assert d["measurement"]["mode"] == "extract-only", d["measurement"]["mode"]
PY
  return 0
}
