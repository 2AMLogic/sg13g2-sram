#!/usr/bin/env bash
# Mint the #401 candidate views and evidence at the signoff tool pin: the fan-out candidate of #107 with every
# split device terminal joined (wordline driver drains, local bit lines, BLM / BLBM links). The #107 stream under
# layout/sram_256x32/fanout/ and its reports (drc-/erc-macro-fanout.json, macro-record-fanout.json) are preserved
# as committed; this script writes its own (drc-/erc-macro-joins.json, macro-record-joins.json). Earlier records
# pin earlier GDS hashes and are append-only evidence -- they are not rewritten. `layout/verify.sh` steps 8 and 9
# read these. LEF abstraction uses the installed IHP SG13G2 PDK's technology LEF. Run from anywhere:
#
#     ./layout/reports/generate-macro-joins.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
source scripts/klt_pin.sh
D=layout/sram_256x32
OUT="$D/joins"
REPORTS=layout/reports
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
PIN="$(signoff_klt_pin)"
K=(uv run --with "klayout-tools==$PIN" --with klayout==0.30.12 klt)

mkdir "$WORK/joins"
(cd "$D" && uv run --with klayout==0.30.12 python - "$WORK" <<'PY'
import json
from pathlib import Path
import sys

import generate as g
import rails_check

work = Path(sys.argv[1])
layout, gen, top = g.build()
g.write_gds(layout, str(work / "joins/macro.gds"))
g.write_socket(gen, top, str(work / "joins/macro.socket.json"))

probes = gen.fanout_probes()
# DOUTB has terminals in only one slice. Check that every complementary
# output is physically isolated from the fan-out and the other slices.
off = gen.place_of["bit_slice"]["XSA"]
x, y = gen.terminal("sense_amp", "OUTB")
for i in range(g.SLICES):
    sx, sy = gen.place_of[g.TOP][f"XS[{i}]"]
    probes[f"DOUTB[{i}]"] = [(x + (off[0] + sx) * g.DBU, y + (off[1] + sy) * g.DBU)]
# The array interface (issue #401): every periphery device terminal of each wordline, local bit line and BLM / BLBM
# link from the flattened schematic and the placement (``interface_probes``), plus the array side of the wordlines
# and bit lines (the GatPoly row's Metal1 landing at the array edge, the Metal1 stripe inside the array).
interface = gen.interface_probes()
for r in range(g.ROWS):
    interface[f"WL[{r}]"].append((g.WL_PAD_X, gen.wl_y(r)))
for i in range(g.SLICES):
    for nm in ("BL0", "BLB0", "BL1", "BLB1"):
        interface[f"XS[{i}]/{nm}"].append((gen.bl_stripe_x[nm] + i * 2 * g.bc.W_CELL, 100.3))
probes.update(interface)
bb = top.dbbox()
with (work / "probe-args").open("wb") as f:
    for net, points in probes.items():
        for i, (x, y) in enumerate(points):
            # Extract's metal0 is SG13G2 Metal1. Probe the streamed LEF frame.
            arg = f"name={net}:{i},layer=metal0,x={x - bb.left:.3f},y={y - bb.bottom:.3f}"
            f.write(b"--probe\0" + arg.encode() + b"\0")

analysis = {
    "rails_connectivity": rails_check.analyse(layout, top, gen),
    "rails_vs_wordline_gap": rails_check.wordline_gap_clearance(layout, top, gen),
    "leaf": gen.leaf_report,
    "hier": gen.hier_report,
    "escape_pins": {k: len(v) for k, v in gen.escape_pins.items()},
    "fanout": gen.fanout_report,
    "probe_counts": {n: len(v) for n, v in probes.items()},
    "interface_probe_counts": {n: len(v) for n, v in interface.items()},
}
(work / "analysis.json").write_text(json.dumps(analysis))
PY
)

CANDIDATE="$WORK/joins"
"${K[@]}" socket-check --socket "$CANDIDATE/macro.socket.json" "$CANDIDATE/macro.gds" \
  --format json > "$WORK/socket.json"
"${K[@]}" lef-abstract "$CANDIDATE/macro.gds" --socket "$CANDIDATE/macro.socket.json" --macro-name macro \
  --cell-library sg13g2_stdcell --pdk ihp-sg13g2 --obs-mode coarse --require-power-pins \
  -o "$CANDIDATE/macro.lef" > /dev/null
mapfile -d '' -t probes < "$WORK/probe-args"
"${K[@]}" extract --deck sg13g2 --top macro --no-netlist "${probes[@]}" "$CANDIDATE/macro.gds" \
  --format json > "$WORK/extract.json" &
extract_pid=$!
"${K[@]}" drc --deck sg13g2 --top macro "$CANDIDATE/macro.gds" --format json > "$WORK/drc.json" &
drc_pid=$!
(
  "${K[@]}" erc "$CANDIDATE/macro.gds" "$D/macro.supply.json" --top macro --deck sg13g2 \
    --omit-antenna-tables --format json > "$WORK/erc.json" || [[ $? == 3 ]]
) &
erc_pid=$!
checks_ok=1
wait "$extract_pid" || { echo "FAIL: candidate extraction failed" >&2; checks_ok=0; }
wait "$drc_pid" || { echo "FAIL: candidate DRC failed" >&2; checks_ok=0; }
wait "$erc_pid" || { echo "FAIL: candidate ERC failed" >&2; checks_ok=0; }
[[ "$checks_ok" == 1 ]]


python3 - "$WORK" "$OUT" "$PIN" <<'PY'
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import sys

work = Path(sys.argv[1])
out = Path(sys.argv[2])
pin = sys.argv[3]

def read(name):
    return json.loads((work / name).read_text())

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

analysis = read("analysis.json")
fanout = analysis["fanout"]
expected = analysis["probe_counts"]
extracted = read("extract.json")
clusters = defaultdict(set)
counts = defaultdict(int)
for probe in extracted["probes"]:
    net, _ = probe["name"].rsplit(":", 1)
    counts[net] += 1
    if probe["cluster_id"] is None:
        sys.exit(f"FAIL: no extracted cluster at {probe['name']}")
    clusters[net].add(probe["cluster_id"])
if dict(counts) != expected:
    sys.exit("FAIL: extraction result omitted a requested probe")
owners = {}
for net, ids in clusters.items():
    if len(ids) != 1:
        sys.exit(f"FAIL: {net} spans {len(ids)} extracted clusters")
    cluster = next(iter(ids))
    if cluster in owners:
        sys.exit(f"FAIL: {net} is shorted to {owners[cluster]}")
    owners[cluster] = net

gds = work / "joins/macro.gds"
drc = read("drc.json")
erc = read("erc.json")
for report in (drc, erc):
    provenance = report["provenance"]
    if (provenance["input"]["content_hash"] != "sha256:" + sha(gds)
            or provenance["klt_version"] != pin or not provenance["deck"]["released"]):
        sys.exit("FAIL: unexpected candidate report provenance")
if drc["status"] != "clean" or drc["violation_count"] != 0:
    sys.exit("FAIL: candidate DRC reported violations")
if sorted((f["rule"], f.get("net")) for f in erc["erc_findings"]) != [
    ("erc.unconnected_net", "VDD"), ("erc.unconnected_net", "VSS")
]:
    sys.exit("FAIL: candidate ERC differs from the two detached supply squares")
for net in erc["nets"]:
    if net["matched_islands"] != 2 or net["unlabelled_islands"] != 0:
        sys.exit(f"FAIL: candidate ERC island count for {net['name']}")

def routing_record(reports):
    undrawn = [f"{cell}/{net}" for cell, r in sorted(reports.items()) for net in r["failed"]]
    if undrawn:
        sys.exit(f"FAIL: candidate has unrouted leaf or hierarchical nets: {undrawn}")
    return {"cells": reports, "undrawn": undrawn}

outline = read("joins/macro.socket.json")["outline"]
artifact = lambda name: {str(out / name): sha(work / "joins" / name)}
record = {
    "record_command": "./layout/reports/generate-macro-joins.sh",
    "gds": artifact("macro.gds"),
    "lef": artifact("macro.lef"),
    "socket": artifact("macro.socket.json"),
    "top_cell": "macro",
    "macro_size_um": {"x": outline["x1"], "y": outline["y1"]},
    "klt_version": pin,
    "deck": drc["provenance"]["deck"],
    "drc": {"status": drc["status"], "violation_count": drc["violation_count"]},
    "erc": {
        "supplies": {n["name"]: {k: n[k] for k in ("matched_islands", "unlabelled_islands")}
                     for n in erc["nets"]},
        "findings": [{"rule": f["rule"], "net": f["net"]} for f in erc["erc_findings"]],
    },
    "leaf_signal_routing": routing_record(analysis["leaf"]),
    "hier_signal_routing": routing_record(analysis["hier"]),
    "array_interface": {
        "nets": len(analysis["interface_probe_counts"]),
        "terminals_probed_per_net": {n: counts[n] for n in analysis["interface_probe_counts"]},
        "device_terminals_per_net": {"WL[r]": 2, "XS[i]/BL0, BLB0, BL1, BLB1": 4, "XS[i]/BLM, BLBM": 6},
        "array_side_probed": "WL[r]: Metal1 landing of the GatPoly row at the array edge; XS[i]/BL*, BLB*: Metal1 stripe in the array",
        "opens": 0,
        "shorts": 0,
    },
    "inter_block_fanout": {
        "nets_wired": fanout["nets"],
        "terminals_probed_per_net": {n: counts[n] for n in fanout["nets"]},
        "dangling_by_design": fanout["dangling_by_design"],
        "dangling_outputs_probed": len(fanout["dangling_by_design"]),
        "slice_internal_links": fanout["slice_internal_links"],
        "escape_pins": analysis["escape_pins"],
        "slice_pin_offsets_um": fanout["slice_pins"],
        "channel_height_um": fanout["channel_h"],
    },
    "rails_vs_wordline_gap": analysis["rails_vs_wordline_gap"],
    "rails_connectivity": analysis["rails_connectivity"],
}
(work / "record.json").write_text(json.dumps(record, indent=2) + "\n")
# The reports name the installed candidate, after validating the staged bytes.
for name, result in (("drc", drc), ("erc", erc)):
    result["file"] = {"path": str(out / "macro.gds"), "scope": "repo"}
    (work / f"{name}.json").write_text(json.dumps(result, indent=2) + "\n")
PY

mkdir -p "$OUT"
for file in macro.gds macro.socket.json macro.lef; do
  mv "$CANDIDATE/$file" "$OUT/$file"
done
mv "$WORK/drc.json" "$REPORTS/drc-macro-joins.json"
mv "$WORK/erc.json" "$REPORTS/erc-macro-joins.json"
mv "$WORK/record.json" "$REPORTS/macro-record-joins.json"
