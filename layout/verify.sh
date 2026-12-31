#!/usr/bin/env bash
# Check the committed bitcell layout against its generator and re-run its cell-level checks (DRC, extract,
# LVS) -- a pre-check, not the macro signoff flow. Run from anywhere:
#
#     ./layout/verify.sh
#
# Needs klt (>= 0.8.0, sg13g2 deck) and uv on PATH for steps 1-9. Steps 6-9 check the pin-routed candidate
# (layout/sram_256x32/pin-routed-native, issue #395) that generate.py builds, and the preserved #107 candidate and
# signoff stream against their records. Step 10 needs klt >= 0.9.0,
# which first carries `array-check`; it does not use the host klt at all but pins
# klayout-tools==0.9.1 through `uvx`, matching layout/reports/array-check-macro.json. Step 11
# (issue #228, the bitcell PEX digest) likewise bypasses the host klt: it pins `uvx` to the tool.klt_pin of the newest
# sim/bitcell/records/<UTC>/record.json it selects -- the pin that record was minted at -- and runs the mint's own
# PDK-free extraction helper (sim/bitcell/pex_free.sh).
# Step 12 (issue #229) validates the supply spec, checks layout/reports/erc-macro.json against its
# committed inputs and runs the erc negative controls (test_erc_controls.py; the controls
# run on the signoff-pinned klt through uvx, never the host klt). Nothing
# here writes into sim/. Step 1 builds in pytest scratch and never rewrites the committed bitcell GDS
# (issue #428). There is no step 5 (folded into step 1); later numbers are kept because other files cite them.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# shellcheck source=/dev/null
source "$ROOT/scripts/klt_pin.sh"
# shellcheck source=/dev/null
source "$ROOT/sim/bitcell/pex_free.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
# mktemp returns a relative path under a relative TMPDIR; steps that cd elsewhere need it absolute.
[[ $WORK == /* ]] || WORK="$PWD/$WORK"

CELL=layout/bitcell/sg13g2_sram_bitcell_6t.gds
TILE=layout/bitcell/sg13g2_sram_bitcell_tile2x2.gds
REF=design/bitcell/bitcell.spice

hr() { printf '\n=== %s ===\n' "$1"; }

hr "1. generator tests (determinism, committed GDS match, W/L read-back, LVS teeth)"
# Ambient pytest settings (environment variables, a parent directory's pytest.ini or conftest.py,
# installed plugins) must not deselect the byte comparisons. The variables are cleared inside `uv run`
# because a uv env file (UV_ENV_FILE) can set them again.
(cd layout/bitcell && uv run --with pytest --with klayout \
  env -u PYTEST_ADDOPTS -u PYTEST_PLUGINS PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
  pytest -c /dev/null --rootdir=. --noconftest -q test_bitcell.py)
if git diff --quiet -- "$CELL" "$TILE"; then
  echo "PASS: generator output is byte-identical to the committed GDS"
else
  echo "FAIL: the bitcell GDS differs from the Git index; commit the regenerated streams"; exit 1
fi

hr "2. DRC: bitcell and 2x2 mirror tile (klt drc --deck sg13g2)"
klt drc --deck sg13g2 "$CELL"
klt drc --deck sg13g2 "$TILE"

hr "3. extract + LVS: bitcell vs $REF"
klt extract --deck sg13g2 "$CELL" -o "$WORK/bitcell.spice"
klt lvs "{\"layout\":{\"netlist\":\"$WORK/bitcell.spice\",\"top\":\"sg13g2_sram_bitcell_6t\"},\
\"reference\":{\"netlist\":\"$ROOT/$REF\",\"top\":\"bitcell\",\"form\":\"subckt-call\"}}"

hr "4. extract + LVS: 2x2 tile vs four bitcell instances"
klt extract --deck sg13g2 "$TILE" -o "$WORK/tile.spice"
{ grep -v '^\*' "$REF"; cat <<'EOF'
.subckt tile2x2 BL0 BLB0 BL1 BLB1 WL0 WL1 VDD VSS
Xc00 BL0 BLB0 WL0 VDD VSS q00 qb00 bitcell
Xc10 BL1 BLB1 WL0 VDD VSS q10 qb10 bitcell
Xc01 BL0 BLB0 WL1 VDD VSS q01 qb01 bitcell
Xc11 BL1 BLB1 WL1 VDD VSS q11 qb11 bitcell
.ends
EOF
} > "$WORK/tile_ref.spice"
klt lvs "{\"layout\":{\"netlist\":\"$WORK/tile.spice\",\"top\":\"sg13g2_sram_bitcell_tile2x2\"},\
\"reference\":{\"netlist\":\"$WORK/tile_ref.spice\",\"top\":\"tile2x2\",\"form\":\"subckt-call\"},\
\"options\":{\"flatten_reference\":true}}"

hr "6. pin-routed candidate: regenerate GDS, socket and LEF"
D=layout/sram_256x32
CANDIDATE="$D/pin-routed-native"
CANDIDATE_KLT=(uv run --with "klayout-tools==$(signoff_klt_pin)" --with klayout==0.30.12 klt)
uv run --with klayout==0.30.12 python3 "$D/generate.py" "$WORK/macro.gds" \
  --socket "$WORK/macro.socket.json"
"${CANDIDATE_KLT[@]}" lef-abstract \
  "$WORK/macro.gds" --socket "$WORK/macro.socket.json" --macro-name macro \
  --cell-library sg13g2_stdcell --pdk ihp-sg13g2 --obs-mode coarse --require-power-pins \
  -o "$WORK/macro.lef" > /dev/null
for file in macro.gds macro.socket.json macro.lef; do
  if ! cmp -s "$WORK/$file" "$CANDIDATE/$file"; then
    echo "FAIL: regenerated $file differs from the committed candidate"
    exit 1
  fi
done
echo "PASS: regenerated candidate GDS, socket and LEF match the committed candidate"

hr "7. macro: socket-check and generator tests (8192 bitcells, LEF pins = netlist ports, every pin on its net)"
klt socket-check --socket "$CANDIDATE/macro.socket.json" "$CANDIDATE/macro.gds"
(cd $D && MACRO_DETERMINISM_GDS="$WORK/macro.gds" uv run --with pytest --with klayout==0.30.12 pytest -q test_lef_frame.py test_macro.py)

hr "8. macro: DRC of the full array (klt drc --deck sg13g2; coverage gaps are in the report) and the candidate records"
klt drc --deck sg13g2 --top macro $D/macro.gds
# The record check runs at the signoff pin (the report's provenance), never whichever
# klt is on PATH: --check's cheap mode re-hashes the deck from the running klt, and the
# record is minted by generate-drc-macro.sh against the pin's released deck (#251) -- a
# dev-build host klt ships a different deck and would report drift that is the tool's,
# not the layout's (same pattern as step 12).
signoff_klt drc --check layout/reports/drc-macro.json
# Bind each ERC report to the same GDS selected for DRC before klt follows its recorded path.
for variant in joins fanout signals signals-native; do
  case "$variant" in
    signals)        gds="$D/pin-routed/macro.gds" ;;
    signals-native) gds="$CANDIDATE/macro.gds" ;;
    *)             gds="$D/$variant/macro.gds" ;;
  esac
  erc="layout/reports/erc-macro-$variant.json"
  "${CANDIDATE_KLT[@]}" drc --check "layout/reports/drc-macro-$variant.json" "$gds"
  python3 layout/reports/check_macro_erc.py "$gds" "$erc" "layout/reports/macro-record-$variant.json"
  "${CANDIDATE_KLT[@]}" erc --check "$erc"
done

./layout/reports/generate-drc-native.sh --check

# Macro LVS (#30). The record binds the GDS, netlists and reports by hash. No pinned `lvs --check`: it cannot
# pass on these two reports (layout/README.md, "Macro LVS").
python3 -I layout/reports/lvs_macro.py check

hr "9. macro: signoff, fan-out, joins and signals records, supply connectivity and extraction coverage"
for rec_path in layout/reports/macro-record-bitcell-psd.json layout/reports/macro-record-fanout.json \
                layout/reports/macro-record-joins.json layout/reports/macro-record-signals.json layout/reports/macro-record-signals-native.json; do
python3 - "$rec_path" <<'PYEOF'
import hashlib, json, sys
rec_path = sys.argv[1]
rec = json.load(open(rec_path))
for key in ("gds", "lef", "socket"):
    for path, want in rec[key].items():
        got = hashlib.sha256(open(path, "rb").read()).hexdigest()
        if got != want:
            sys.exit(f"FAIL: {path} differs from {rec_path}")
if rec["leaf_signal_routing"]["undrawn"] or rec["hier_signal_routing"]["undrawn"]:
    sys.exit(f"FAIL: {rec_path} reports an undrawn signal net")
if rec["drc"]["status"] != "clean" or rec["drc"]["violation_count"] != 0:
    sys.exit(f"FAIL: {rec_path} reports a non-clean DRC result: {rec['drc']}")
c = rec["rails_connectivity"]
ds = c["supply_ds_pads"]
ok = (c["ties_on_own_rail"] == c["ties_expected"] and c["ties_floating"] == 0 and c["ties_on_other_rail"] == 0
      and c["vdd_vss_short_polygons"] == 0
      and all(v["on_rail"] == v["expected"] and v["on_other_rail"] == 0 for v in c["bitcell_risers"].values())
      and all(v["expected"] > 0 and v["on_own_rail"] == v["expected"] and v["on_other_rail"] == 0 and v["floating"] == 0
              for v in ds.values()))
if not ok:
    sys.exit(f"FAIL: {rec_path} reports a floating tie/D-S pad, a stray rail or a short")
if rec["rails_vs_wordline_gap"]["total"] != 0:
    sys.exit(f"FAIL: {rec_path} reports a rail shape below Metal4 in the wordline gap")
erc = rec["erc"]
islands = 2  # the rail network and the detached pin square, per supply
if rec_path.endswith("macro-record-bitcell-psd.json"):
    if erc["isolated_periphery_supply_ds_islands"] != {"VDD": 0, "VSS": 0}:
        sys.exit(f"FAIL: {rec_path} reports isolated periphery supply D/S islands in ERC")
else:
    if rec_path.endswith(("macro-record-signals.json", "macro-record-signals-native.json")):
        islands = 1  # the pin squares reach their trunks (issue #108)
        if erc["findings"] != [] or erc["status"] not in ("clean", "clean_partial"):
            sys.exit(f"FAIL: {rec_path} lists ERC findings: {erc['findings']}")
        sys.path.insert(0, "layout/sram_256x32")
        from check_signals import check_signals
        from pathlib import Path
        variant = "pin-routed" if rec_path.endswith("macro-record-signals.json") else "pin-routed-native"
        try:
            check_signals(rec, Path("layout/sram_256x32") / variant)
        except ValueError as error:
            sys.exit(f"FAIL: {rec_path} {error}")
        if rec["devices"]["extracted"] != rec["devices"]["schematic_flattened"] or not rec["devices"]["match"]:
            sys.exit(f"FAIL: {rec_path} device counts differ: {rec['devices']}")
        if rec["inter_block_fanout"]["escape_pins"].get("addr_latch") != 23 or rec["inter_block_fanout"]["escape_pins"].get("data_latch") != 65 \
                or rec["inter_block_fanout"]["escape_pins"].get("out_latch") != 65:
            sys.exit(f"FAIL: {rec_path} lacks the pin escapes: {rec['inter_block_fanout']['escape_pins']}")
    elif erc["findings"] != [{"rule": "erc.unconnected_net", "net": n} for n in ("VDD", "VSS")]:
        sys.exit(f"FAIL: {rec_path} lists ERC findings beyond the two detached supply squares")
    fanout = rec["inter_block_fanout"]
    if (set(fanout["nets_wired"]) != set(fanout["terminals_probed_per_net"])
            or any(n < 2 for n in fanout["terminals_probed_per_net"].values())
            or fanout["dangling_outputs_probed"] != 32):
        sys.exit(f"FAIL: {rec_path} lacks fan-out extraction coverage")
    if rec_path.endswith(("macro-record-joins.json", "macro-record-signals.json", "macro-record-signals-native.json")):  # issue #401: every device terminal of the 320 wordline / bit-line / BLM-BLBM nets, plus the array side
        ai = rec["array_interface"]
        if (ai["nets"] != 320 or ai["opens"] != 0 or ai["shorts"] != 0
                or sum(ai["terminals_probed_per_net"].values()) != 128 * 3 + 128 * 5 + 64 * 6
                or sorted(ai["terminals_probed_per_net"].values()) != sorted([3] * 128 + [5] * 128 + [6] * 64)):
            sys.exit(f"FAIL: {rec_path} lacks array-interface extraction coverage")
if any(erc["supplies"][n]["matched_islands"] != islands or erc["supplies"][n]["unlabelled_islands"] != 0 for n in ("VDD", "VSS")):
    sys.exit(f"FAIL: {rec_path} ERC island summary differs from the expected {islands} island(s) per supply")
print(
    f"PASS: {rec_path} matches the files; {c['ties_on_own_rail']}/{c['ties_expected']} ties, "
    f"{ds['VDD']['on_own_rail']}/{ds['VDD']['expected']} VDD D/S pads, "
    f"{ds['VSS']['on_own_rail']}/{ds['VSS']['expected']} VSS D/S pads and all bitcell risers on their rail; "
    f"ERC {islands} island(s)/supply; wordline gap clear; no undrawn signal net"
)
PYEOF
done

hr "10. macro: array regularity (klt array-check; pinned klt 0.9.1 -- reproduces the committed report: layout/reports/array-check-macro.json records provenance klt_version 0.9.1)"
# The clip, the abutment/symmetry invocations, the assertions on them and the provenance checks
# live in the mint script's --check mode (issue #247): one owner for both modes, so the mint and
# this check cannot drift apart.
./layout/reports/generate-array-check.sh --check

hr "11. bitcell PEX: PDK-free extraction digest matches the latest klt pex record"
# The PDK-free half of the bitcell post-layout evidence (issue #228): the
# parasitic extraction `klt pex` performs is deterministic, so re-running it
# without a PDK install (CI has none) must reproduce the netlist digest the
# committed sim/bitcell/records/<UTC>/ pex record pins. The measured
# (PDK-bound, batch-fleet) legs are never re-run here; their envelope and the
# PDK-bound digest live in the record. klt is pinned to the selected record's
# own tool.klt_pin (not the CI KLT_VERSION) for the same reason as step 10:
# the committed digest was minted at that pin and is reproducible only there,
# and the host `klt` is a dev build. The command and its result checks are the
# mint's own (sim/bitcell/pex_free.sh, issue #412), so the two cannot drift.
PEXREC="$(ls -d "$ROOT"/sim/bitcell/records/*/pex-envelope.json 2>/dev/null | sort | tail -1 || true)"
if [ -z "$PEXREC" ]; then
  echo "FAIL: no klt pex record under sim/bitcell/records/ (run sim/bitcell/run_pex.sh)"; exit 1
fi
PEXDIR="$(dirname "$PEXREC")"
KLTPIN="$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["tool"]["klt_pin"])' "$PEXDIR/record.json")"
echo "re-extracting at klayout-tools==$KLTPIN (tool.klt_pin in $PEXDIR/record.json)"
pex_free_extract "$KLTPIN" "$CELL" "$REF" "$WORK" || exit 1
python3 -I - "$PEX_FREE_NETLIST" "$PEX_FREE_ENVELOPE" "$PEXDIR" <<'PEXEOF'
import hashlib, json, sys
netlist, envelope, recdir = sys.argv[1:4]
got = hashlib.sha256(open(netlist, "rb").read()).hexdigest()
env = json.load(open(envelope))
rec = json.load(open(f"{recdir}/record.json"))
want = rec["extraction_digests"]["pdk_free_spice_sha256"]
if got != want:
    sys.exit(f"FAIL: PDK-free extraction digest {got} != {recdir}/record.json "
             f"pdk_free_spice_sha256 {want} -- the bitcell layout or the extraction "
             "deck changed, so mint a new pex record (records are append-only)")
# The generic-class model mismatch of the PDK-free deck (nfet/pfet vs the
# PDK-bound sg13_lv_*) is expected here and is quoted, not failed on.
mm = env["model_mismatch"]
kind = mm["kind"] if mm else None
print(f"PASS: PDK-free extraction digest matches {recdir}/record.json "
      f"(model_mismatch.kind={kind} on the PDK-free deck, as recorded)")
PEXEOF

hr "12. macro: supply spec current, as-built klt erc report reproduces, negative controls bite (issue #229)"
# Read-only: a spec that is not byte-identical to supply_spec.py's output stops the step
# as found (issue #322). The git guard then catches a spec regenerated but not committed.
uv run --with klayout python3 $D/supply_spec.py --check
if git diff --quiet -- $D/macro.supply.json; then
  echo "PASS: macro.supply.json matches supply_spec.py output and the committed spec"
else
  echo "FAIL: macro.supply.json differs from the committed spec; commit the regenerated spec"; exit 1
fi
# Always the signoff pin (the report's provenance), never whichever klt is on PATH.
ERC_PIN="$(signoff_klt_pin)"
signoff_klt_at "$ERC_PIN" erc --validate-spec $D/macro.supply.json
if signoff_klt_at "$ERC_PIN" erc --check layout/reports/erc-macro.json > /dev/null; then
  echo "PASS: layout/reports/erc-macro.json matches the committed macro.gds and spec (cheap hash mode)"
else
  echo "FAIL: erc-macro.json drifted from its inputs -- mint a new record (append-only), do not edit it"; exit 1
fi
(cd $D && uv run --with pytest --with klayout pytest -q test_erc_controls.py)
