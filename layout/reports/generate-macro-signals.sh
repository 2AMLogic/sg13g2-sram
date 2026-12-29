#!/usr/bin/env bash
# Mint the pin-routed candidate views and evidence for #108 at the signoff tool pin: the GDS, socket and LEF
# under layout/sram_256x32/pin-routed/, the extraction with point-to-net probes (every macro pin square against
# the device terminals of its net), DRC, ERC and layout/reports/macro-record-signals.json. The #107 candidate
# under fanout/ and the signoff stream in layout/sram_256x32/ are earlier layouts and are not touched.
# LEF abstraction uses the installed IHP SG13G2 PDK's technology LEF.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
source scripts/klt_pin.sh
D=layout/sram_256x32
OUT="$D/pin-routed"
REPORTS=layout/reports
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
PIN="$(signoff_klt_pin)"
K=(uv run --with "klayout-tools==$PIN" --with klayout==0.30.12 klt)

mkdir "$WORK/pin-routed"
(cd "$D" && uv run --with klayout==0.30.12 python - "$WORK" <<'PY'
import json
from pathlib import Path
import sys

import generate as g
import rails_check

work = Path(sys.argv[1])
layout, gen, top = g.build()
g.write_gds(layout, str(work / "pin-routed/macro.gds"))
g.write_socket(gen, top, str(work / "pin-routed/macro.socket.json"))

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
pins = gen.pin_probes()
# Extract's metal0 is SG13G2 Metal1 and its metal4 is Metal5.
roles = {(0, 0): "metal0", (1, 0): "metal1", (4, 0): "metal4"}
bb = top.dbbox()
with (work / "probe-args").open("wb") as f:
    def probe(name, role, x, y):
        arg = f"name={name},layer={role},x={x - bb.left:.3f},y={y - bb.bottom:.3f}"
        f.write(b"--probe\0" + arg.encode() + b"\0")
    for net, points in probes.items():
        for i, (x, y) in enumerate(points):
            probe(f"{net}:{i}", roles[(0, 0)], x, y)
    for name, p in pins.items():
        probe(f"pin:{name}", roles[(1, 0)], *p["pin"])
        for k, (_, x, y) in enumerate(p["terminals"]):
            probe(f"port:{name}:{k}", roles[(0, 0)], x, y)
    for net in g.SUPPLY_NETS:
        probe(f"trunk:{net}", roles[(4, 0)], gen.trunk_x[net], gen.trunks[net]["label_y"])

analysis = {
    "rails_connectivity": rails_check.analyse(layout, top, gen),
    "rails_vs_wordline_gap": rails_check.wordline_gap_clearance(layout, top, gen),
    "leaf": gen.leaf_report,
    "hier": gen.hier_report,
    "escape_pins": {k: len(v) for k, v in gen.escape_pins.items()},
    "pin_escapes": gen.pin_escape_report,
    "fanout": gen.fanout_report,
    "pins": {"report": gen.pin_report,
             "lane_y_um": {n: round(gen.pin_report[n]["lane_y"] - bb.bottom, 3) for n in g.SUPPLY_NETS},
             "probes": {n: [path for path, _, _ in p["terminals"]] for n, p in pins.items()}},
    "interface_probe_counts": {n: len(v) for n, v in interface.items()},
    "probe_counts": {n: len(v) for n, v in probes.items()},
    "schematic_device_count": gen.schematic_device_count(),
}
(work / "analysis.json").write_text(json.dumps(analysis))
PY
)

CANDIDATE="$WORK/pin-routed"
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
    --omit-antenna-tables --format json > "$WORK/erc.json" || [[ $? == 4 ]]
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
REFERENCE_AREA_UM2 = 49488.5  # the shipped sg13g2_sram macro's area (spec/area-pulse-power-decision.md): recorded, no threshold


def read(name):
    return json.loads((work / name).read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


analysis = read("analysis.json")
fanout = analysis["fanout"]
expected = analysis["probe_counts"]
if any(r["failed"] for r in analysis["pin_escapes"].values()):
    sys.exit(f"FAIL: macro ports that could not leave their block: {analysis['pin_escapes']}")
extracted = read("extract.json")
by_name = {p["name"]: p for p in extracted["probes"]}
requested = {f"{net}:{i}" for net, count in expected.items() for i in range(count)}
for name, port in analysis["pins"]["probes"].items():
    requested.add(f"pin:{name}")
    requested.update(f"port:{name}:{k}" for k in range(len(port)))
requested.update(("trunk:VDD", "trunk:VSS"))
if len(by_name) != len(extracted["probes"]) or set(by_name) != requested:
    sys.exit("FAIL: extraction result omitted or duplicated a requested probe")
if any(p["found"] is False or p["cluster_id"] is None for p in by_name.values()):
    sys.exit("FAIL: a probe found no extracted cluster")


def one_cluster(names):
    ids = {by_name[n]["cluster_id"] for n in names}
    return len(ids) == 1, sorted(ids, key=str)


clusters = defaultdict(set)
counts = defaultdict(int)
for name in by_name:
    if name.startswith(("pin:", "port:", "trunk:")):
        continue
    net, _ = name.rsplit(":", 1)
    counts[net] += 1
    clusters[net].add(by_name[name]["cluster_id"])
if dict(counts) != expected:
    sys.exit("FAIL: extraction result omitted a requested fan-out probe")
owners = {}
for net, ids in clusters.items():
    if len(ids) != 1:
        sys.exit(f"FAIL: {net} spans {len(ids)} extracted clusters")
    cluster = next(iter(ids))
    if cluster in owners:
        sys.exit(f"FAIL: {net} is shorted to {owners[cluster]}")
    owners[cluster] = net

# every macro port: its pin square on one cluster with each device terminal of its net, identified from the
# netlist and the placement, not from the pin's label; and no two ports on one cluster
def point(probe):
    return [by_name[probe]["x_um"], by_name[probe]["y_um"]]


signal = {}
open_or_short = []
for name, paths in analysis["pins"]["probes"].items():
    if name in ("VDD", "VSS"):
        continue
    terms = [f"port:{name}:{k}" for k in range(len(paths))]
    ok, ids = one_cluster([f"pin:{name}"] + terms)
    signal[name] = {
        "pin_um": point(f"pin:{name}"),
        "terminals": [{"block": path, "x_um": by_name[t]["x_um"], "y_um": by_name[t]["y_um"]}
                      for path, t in zip(paths, terms)],
        "pin_cluster": by_name[f"pin:{name}"]["cluster_id"],
        "terminal_clusters": sorted({by_name[t]["cluster_id"] for t in terms}, key=str),
        "connected": ok,
    }
    if not ok:
        open_or_short.append(name)
reps = {n: s["pin_cluster"] for n, s in signal.items()}
if len(set(reps.values())) != len(reps):
    open_or_short += sorted(n for n in reps if list(reps.values()).count(reps[n]) > 1)
# CLK is both a macro port and an inter-block net. Check the owner by
# name so we catch shorts to the array interface as well as to the fan-out.
for name, cluster in reps.items():
    if cluster in owners and owners[cluster] != name:
        sys.exit(f"FAIL: port {name} is shorted to {owners[cluster]}")
    if name in clusters and cluster not in clusters[name]:
        sys.exit(f"FAIL: port {name} is disconnected from its fan-out")
supply = {}
for net in ("VDD", "VSS"):
    ok, ids = one_cluster([f"pin:{net}", f"trunk:{net}"])
    supply[net] = {"square_um": point(f"pin:{net}"), "trunk_probe_um": point(f"trunk:{net}"),
                   "clusters": ids, "reaches_trunk": ok, "lane_y_um": analysis["pins"]["lane_y_um"][net]}
    if not ok or ids[0] in owners or ids[0] in reps.values():
        open_or_short.append(net)
if supply["VDD"]["clusters"] == supply["VSS"]["clusters"]:
    open_or_short.append("VDD/VSS")
if open_or_short:
    sys.exit(f"FAIL: macro ports not connected or shorted: {open_or_short}")

gds = work / "pin-routed/macro.gds"
drc = read("drc.json")
erc = read("erc.json")
for report in (drc, erc):
    provenance = report["provenance"]
    if (provenance["input"]["content_hash"] != "sha256:" + sha(gds)
            or provenance["klt_version"] != pin or not provenance["deck"]["released"]):
        sys.exit("FAIL: unexpected candidate report provenance")
if drc["status"] != "clean" or drc["violation_count"] != 0:
    sys.exit("FAIL: candidate DRC reported violations")
# "clean_partial" is the no-findings status of a run without --pdk (every antenna verdict is "unchecked")
if erc["erc_findings"] or erc["erc_status"] not in ("clean", "clean_partial"):
    sys.exit(f"FAIL: candidate ERC reports findings: {erc['erc_findings']}")
for net in erc["nets"]:
    if net["matched_islands"] != 1 or net["unlabelled_islands"] != 0:
        sys.exit(f"FAIL: candidate ERC island count for {net['name']}")


def routing_record(reports):
    undrawn = [f"{cell}/{net}" for cell, r in sorted(reports.items()) for net in r["failed"]]
    if undrawn:
        sys.exit(f"FAIL: candidate has unrouted leaf or hierarchical nets: {undrawn}")
    return {"cells": reports, "undrawn": undrawn}


outline = read("pin-routed/macro.socket.json")["outline"]
area = round(outline["x1"] * outline["y1"], 1)
before = json.loads(Path("layout/reports/macro-record-fanout.json").read_text())["macro_size_um"]
devices = {"extracted": extracted["device_count"], "schematic_flattened": analysis["schematic_device_count"]}
devices["match"] = devices["extracted"] == devices["schematic_flattened"]
if not devices["match"]:
    sys.exit(f"FAIL: extracted device count differs from the schematic: {devices}")
artifact = lambda name: {str(out / name): sha(work / "pin-routed" / name)}
record = {
    "record_command": "./layout/reports/generate-macro-signals.sh",
    "gds": artifact("macro.gds"),
    "lef": artifact("macro.lef"),
    "socket": artifact("macro.socket.json"),
    "top_cell": "macro",
    "macro_size_um": {"x": outline["x1"], "y": outline["y1"]},
    "area_um2": area,
    "area_ratio_vs_shipped_macro": round(area / REFERENCE_AREA_UM2, 2),
    "outline_change_from_fanout_candidate": {
        "before_um": before, "after_um": {"x": outline["x1"], "y": outline["y1"]},
        "area_growth_um2": round(area - round(before["x"] * before["y"], 1), 1),
        "why": "the latch blocks' children are packed 5 um apart instead of 4 (LATCH_PACK_GAP), so every D / Q port "
               "can still leave its block after the rail stubs; the pins and the routes themselves add nothing",
    },
    "pin_assignment": {
        "left_edge": "A[7:0], CEN, CLK, GWEN, WEN, VDD, VSS at the lower-left corner, as in the #107 candidate",
        "bottom_edge": "D[i], Q[i] east of the latch blocks they connect to (DQ_PIN_CLEAR, DQ_PIN_PITCH), no longer under slice i",
        "supply_ports": "the Metal5 trunks (#391); the Metal2 VDD / VSS squares now reach them",
    },
    "klt_version": pin,
    "deck": drc["provenance"]["deck"],
    "drc": {"status": drc["status"], "violation_count": drc["violation_count"]},
    "erc": {
        "status": erc["erc_status"],
        "supplies": {n["name"]: {k: n[k] for k in ("matched_islands", "unlabelled_islands")} for n in erc["nets"]},
        "findings": [{"rule": f["rule"], "net": f["net"]} for f in erc["erc_findings"]],
    },
    "signal_pins": {
        "expected": len(signal),
        "connected": sum(s["connected"] for s in signal.values()),
        "open_or_shorted": open_or_short,
        "ports": signal,
    },
    "supply_pins": supply,
    "devices": devices,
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
        "pin_escapes": analysis["pin_escapes"],
        "channel_height_um": fanout["channel_h"],
    },
    "pin_routes": analysis["pins"]["report"],
    "rails_vs_wordline_gap": analysis["rails_vs_wordline_gap"],
    "rails_connectivity": analysis["rails_connectivity"],
    "not_drawn": {
        "dangling_by_design": fanout["dangling_by_design"],
        "tracking": {
            "per-bit WEN[31:0] layout pins": "#126 (PR #130, #372)",
            "macro LVS": "#30", "power delivery signoff": "#31",
        },
    },
    "inputs": {name: sha(Path(name)) for name in (
        "design/macro/macro.spice", "layout/bitcell/generate.py", "layout/sram_256x32/generate.py",
        "layout/sram_256x32/rails_check.py", "layout/sram_256x32/macro.supply.json")},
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
mv "$WORK/drc.json" "$REPORTS/drc-macro-signals.json"
mv "$WORK/erc.json" "$REPORTS/erc-macro-signals.json"
mv "$WORK/record.json" "$REPORTS/macro-record-signals.json"
