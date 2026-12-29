"""Inputs and assertions for the full-macro LVS (issue #30), driven by generate-lvs-macro.sh.

Run via generate-lvs-macro.sh for its pinned klayout and klayout-tools. Subcommands:
  prepare WORK            bitcell-identity check, pin-only reference, extraction requests (intact and the two opens)
  compare-request OUT NETLIST
                          the compare request over an extracted netlist
  census FLAT ABSTRACT    account for every device and every bitcell boundary of the flat extraction
  record WORK             check the verdicts and write lvs-macro-record.json
  check                   verify the committed inputs and outputs against the record
"""

from __future__ import annotations

import collections
import hashlib
import json
import re
import sys
import tempfile
from dataclasses import dataclass
from itertools import permutations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "layout/reports"
GDS = ROOT / "layout/sram_256x32/pin-routed/macro.gds"
SOCKET = ROOT / "layout/sram_256x32/pin-routed/macro.socket.json"
SCHEMATIC = ROOT / "design/macro/macro.spice"
LEAF_GDS = ROOT / "layout/bitcell/sg13g2_sram_bitcell_6t.gds"
REFERENCE = REPORTS / "macro-lvs-reference.spice"
EXTRACTED = REPORTS / "macro-lvs-extracted.spice"
RECORD = REPORTS / "lvs-macro-record.json"
EVIDENCE = (GDS, SCHEMATIC, LEAF_GDS, SOCKET, REFERENCE, EXTRACTED,
            REPORTS / "generate-lvs-macro.sh", REPORTS / "lvs_macro.py",
            REPORTS / "lvs-macro.json", REPORTS / "lvs-macro-bitcell.json")
CELL = "bitcell"
CELLS = 8192
PINS = ("BL", "BLB", "WL", "VDD", "VSS")
# The design is low-voltage throughout. The SPICE netlists compared here carry only NFET / PFET, so both sides
# are required to be all-LV before the voltage class is lost.
LV_MODELS = {"sg13_lv_nmos", "sg13_lv_pmos"}
# The reduced reference keeps only W and L of a MOS call. NG (gate fingers) and M (instance multiplier) must be
# one; AD/AS/PD/PS are junction parasitics, which LVS does not compare. Any other parameter is rejected.
UNIT_PARAMS = ("NG", "M")
MOS_PARAMS = {"W", "L", *UNIT_PARAMS, "AD", "AS", "PD", "PS"}
HV_MARKER = (44, 0)  # ThickGateOx: the released sg13g2 deck's only MOS flavour marker
# The deliberate opens: one top-cell via removed from a scratch copy of the GDS. (layer, x, y) in dbu.
OPENS = {
    # the only Via2 under the CLK pin square: top-level pin wiring
    "clk-pin": ((29, 0), 250, 10960),
    # one of the 128 top-cell Via1 cuts that land the wordlines: a connection into the black-boxed array
    "wordline": ((19, 0), 230650, 310150),
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_lv_schematic(source: Path):
    """Read the original model names and connectivity before klt normalizes MOS calls."""
    import klayout.db as kdb
    from klayout_tools.netlist_normalize import defined_subckt_names, known_device_subckt_names

    hierarchy = {name.lower() for name in defined_subckt_names(source.read_text())}
    shadowed = hierarchy.intersection(known_device_subckt_names())
    if shadowed:
        sys.exit(f"FAIL: subcircuit definitions shadow primitive device models: {sorted(shadowed)}")

    models = set()
    unsupported = []  # KLayout swallows the message of an exit raised inside its reader callback

    class ModelReader(kdb.NetlistSpiceReaderDelegate):
        def parse_element(self, text, element):
            card = super().parse_element(text, element)
            model = card.model_name.lower()
            params = {name.upper(): value for name, value in card.parameters.items()}
            if element == "M" or (element == "X" and model not in hierarchy):
                models.add(model)
                if set(params) - MOS_PARAMS or any(params.get(name, 1) != 1 for name in UNIT_PARAMS):
                    unsupported.append(f"unsupported MOS parameters (NG and M must be 1): {text}")
            elif element == "X" and params:
                unsupported.append(f"unsupported parameters on a hierarchical call: {text}")
            return card

    netlist = kdb.Netlist()
    netlist.read(str(source), kdb.NetlistSpiceReader(ModelReader()))
    if unsupported:
        sys.exit(f"FAIL: {source.name}: {unsupported[0]}")
    if other := models - LV_MODELS:
        sys.exit(f"FAIL: not a low-voltage SG13G2 MOS model in {source.name}: {sorted(other)}")
    return netlist


def require_lv_layout(source: Path) -> None:
    """Reject thick-oxide marker geometry in any cell, parent-level shapes included."""
    import klayout.db as kdb

    layout = kdb.Layout()
    layout.read(str(source))
    layer = layout.find_layer(*HV_MARKER)
    if layer is None:
        return
    marked = sorted(c.name for c in layout.each_cell() if any(not s.is_text() for s in c.shapes(layer).each()))
    if marked:
        sys.exit(f"FAIL: thick-oxide (HV) marker {HV_MARKER} in {source.name}, cells: {marked}")


def bitcell_pin_positions() -> dict:
    """The five pin labels of the standalone bitcell, after proving the macro's ``bitcell`` is the same geometry."""
    import klayout.db as kdb

    macro, leaf = kdb.Layout(), kdb.Layout()
    macro.read(str(GDS))
    leaf.read(str(LEAF_GDS))
    a, b = macro.cell(CELL), leaf.cell("sg13g2_sram_bitcell_6t")
    if macro.dbu != leaf.dbu or a.bbox() != b.bbox():
        sys.exit("FAIL: the macro bitcell and the standalone bitcell differ in unit or outline")
    layers = {(ly.get_info(i).layer, ly.get_info(i).datatype) for ly in (macro, leaf) for i in ly.layer_indexes()}
    for ld in sorted(layers):
        difference = (kdb.Region(a.begin_shapes_rec(macro.layer(*ld)))
                      ^ kdb.Region(b.begin_shapes_rec(leaf.layer(*ld))))
        if difference.area():  # pin texts have no area
            sys.exit(f"FAIL: the macro bitcell differs from the standalone bitcell on {ld}")
    found = {}
    for i in leaf.layer_indexes():
        info = leaf.get_info(i)
        for shape in b.shapes(i).each():
            if shape.is_text() and shape.text.string in PINS:
                found.setdefault(shape.text.string, []).append([info.layer, info.datatype, shape.text.x, shape.text.y])
    if set(found) != set(PINS):
        sys.exit(f"FAIL: standalone bitcell pin labels: {sorted(found)}")
    return {name: found[name] for name in PINS}


def private_bitcell_calls(source: Path) -> set:
    """Resolve SPICE aliases and count actual terminal connections before dropping Q and QB."""
    netlist = read_lv_schematic(source)
    cell = netlist.circuit_by_name(CELL.upper())
    if cell is None or [p.name() for p in cell.each_pin()] != [*PINS, "Q", "QB"]:
        sys.exit("FAIL: unexpected bitcell interface")

    calls = set()
    for call in cell.each_ref():
        for pin in ("Q", "QB"):
            net = call.net_for_pin(cell.pin_by_name(pin).id())
            if (net is None or net.name == "0" or net.pin_count() or net.terminal_count()
                    or net.subcircuit_pin_count() != 1):
                sys.exit(f"FAIL: {call.circuit().name}/{call.name} {pin} is not a private storage node")
        calls.add((call.circuit().name, call.name))
    if len(calls) != 128:
        sys.exit(f"FAIL: expected 128 bitcell calls in the column definition, found {len(calls)}")
    return calls


def socket_ports() -> list:
    return [p["name"] for p in json.loads(SOCKET.read_text())["pins"]]


def require_socket_interface(source: Path) -> None:
    """The schematic's macro ports must be the socket's, no more and no fewer."""
    netlist = read_lv_schematic(source)  # owns the circuit
    macro = netlist.circuit_by_name("MACRO")
    declared = collections.Counter(p.name().upper() for p in macro.each_pin())
    socket = collections.Counter(p.upper() for p in socket_ports())
    if declared != socket:
        sys.exit(f"FAIL: macro ports differ from the socket: extra {sorted(declared - socket)}, "
                 f"missing {sorted(socket - declared)}")


def require_boundary_pairing(report: dict, ports: list) -> None:
    """Every top-level pin on either side of the compare is one socket port paired with itself."""
    rows = collections.Counter(((r["reference"] or "").upper(), (r["layout"] or "").upper())
                               for r in report["net_correspondence"]
                               if r["reference_circuit"] == "MACRO" and r["pin"])
    expected = collections.Counter((p.upper(), p.upper()) for p in ports)
    if rows != expected:
        sys.exit(f"FAIL: boundary pins differ from the socket: unexpected {sorted(rows - expected)}, "
                 f"without their own pairing {sorted(expected - rows)}")


def write_reference(source: Path = SCHEMATIC, target: Path = REFERENCE) -> None:
    calls_to_reduce = private_bitcell_calls(source)
    require_socket_interface(source)
    lines = source.read_text().replace("\n+", " ").splitlines()
    out, inside, scope = ["* Generated by layout/reports/lvs_macro.py from design/macro/macro.spice (issue #30):",
                                 "* the bitcell is a pin-only stub, compared on its own by lvs-macro-bitcell.json."], False, None
    for line in lines:
        words = line.split()
        tokens = [w.upper() for w in words]
        if tokens[:1] == [".SUBCKT"]:
            scope = tokens[1]
            if scope == CELL.upper():
                out += [f".subckt {CELL} {' '.join(PINS)}", ".ends"]
                inside = True
                continue
        if inside:
            inside = tokens[:1] != [".ENDS"]
            continue
        if tokens and tokens[0].startswith("X") and tokens[-1] == CELL.upper():
            key = (scope, tokens[0][1:])
            if len(words) != 9 or key not in calls_to_reduce:
                sys.exit(f"FAIL: unexpected bitcell call: {line}")
            calls_to_reduce.remove(key)
            line = " ".join(words[:6] + [CELL])
        out.append(line)
    if calls_to_reduce:
        sys.exit(f"FAIL: could not reduce verified bitcell calls: {sorted(calls_to_reduce)}")
    target.write_text("\n".join(out) + "\n")


def cut(source: Path, target: Path, layer: tuple, x: int, y: int) -> None:
    import klayout.db as kdb

    layout = kdb.Layout()
    layout.read(str(source))
    shapes = layout.cell("macro").shapes(layout.layer(*layer))
    hits = [s for s in shapes.each() if not s.is_text() and s.bbox().contains(kdb.Point(x, y))]
    if len(hits) != 1:
        sys.exit(f"FAIL: expected one via at {layer} {(x, y)}, found {len(hits)}")
    shapes.erase(hits[0])
    layout.write(str(target))


def prepare(work: Path) -> None:
    for gds in (GDS, LEAF_GDS):
        require_lv_layout(gds)
    positions = bitcell_pin_positions()
    write_reference()
    names = socket_ports()
    for case in ("intact", *OPENS):
        gds = GDS
        if case != "intact":
            gds = work / case / "macro.gds"
        (work / case).mkdir(parents=True, exist_ok=True)
        if case != "intact":
            cut(GDS, gds, *OPENS[case])
        # This request only extracts (keep_extracted); its one-second compare is expected to give no verdict.
        request = {
            "layout": {"file": str(gds), "deck": "sg13g2", "top": "macro", "declared_pins": names,
                       "rename_declared_pins": True, "abstract_cells": [CELL],
                       "abstract_cell_pins": {CELL: positions}},
            "reference": {"netlist": str(REFERENCE), "top": "macro", "form": "subckt-call"},
            "options": {"flatten_reference": [CELL], "keep_extracted": True, "compare_timeout_s": 1},
        }
        (work / case / "extract-request.json").write_text(json.dumps(request, indent=2))


def compare_request(out: Path, netlist: Path) -> None:
    out.write_text(json.dumps({
        "layout": {"netlist": str(netlist.resolve()), "top": "macro"},
        "reference": {"netlist": str(REFERENCE), "top": "macro", "form": "subckt-call"},
        "options": {"flatten_reference": [CELL], "anchor_top_level_pins": True, "derive_net_anchors": True,
                    "strict_top_level_pin_count": True},
    }, indent=2))


@dataclass(frozen=True)
class Mos:
    nets: tuple[str, str, str, str]  # D, G, S, B
    model: str
    length: float
    width: float

    @classmethod
    def read(cls, device):
        nets = tuple(device.net_for_terminal(t).name for t in ("D", "G", "S", "B"))
        return cls(nets, device.device_class().name, device.parameter("L"), device.parameter("W"))

    def signature(self, names):
        d, g, s, b = (names[n] for n in self.nets)
        # Equivalent SPICE units can differ by a floating-point ULP in micrometres.
        # Twelve decimal places retain dimensions far below one layout database unit.
        return self.model, round(self.length, 12), round(self.width, 12), g, b, tuple(sorted((d, s)))


def bitcell_signature(source: Path) -> list:
    """Use the same subckt-call conversion as klt lvs to read the reference classes and sizes."""
    import klayout.db as kdb
    from klayout_tools.netlist_normalize import normalize_reference_netlist

    read_lv_schematic(source)
    netlist = kdb.Netlist()
    with tempfile.TemporaryDirectory() as tmp:
        plain = Path(tmp) / "reference.spice"
        plain.write_text(normalize_reference_netlist(source.read_text()))
        netlist.read(str(plain), kdb.NetlistSpiceReader())
    cell = netlist.circuit_by_name(CELL.upper())
    names = {p: p for p in (*PINS, "Q", "QB")}
    devices = [Mos.read(d).signature(names) for d in cell.each_device()]
    if len(devices) != 6 or any(cell.each_subcircuit()):
        sys.exit("FAIL: the schematic bitcell must contain six MOS devices")
    return sorted(devices)


def extraction(path: Path) -> tuple[dict, list]:
    """Read connectivity and dimensions from SPICE, physical sites from the pinned writer's comments."""
    import klayout.db as kdb

    sites = {}
    for line in path.read_text().splitlines():
        if line.startswith("* device instance "):
            _, _, _, name, _, _, site, _ = line.split()
            sites[name] = site
    netlist = kdb.Netlist()
    netlist.read(str(path), kdb.NetlistSpiceReader())
    top = netlist.circuit_by_name("MACRO")
    devices = {}
    for device in top.each_device():
        site = sites[device.name]
        if site in devices:
            sys.exit(f"FAIL: ambiguous device position {site} in {path}")
        devices[site] = Mos.read(device)
    stubs = []
    for call in top.each_subcircuit():
        cell = call.circuit_ref()
        if cell.name != CELL.upper() or {p.name() for p in cell.each_pin()} != set(PINS):
            sys.exit(f"FAIL: unexpected subcircuit in extraction: {cell.name}")
        stubs.append(tuple(call.net_for_pin(cell.pin_by_name(p).id()).name for p in PINS))
    return devices, stubs


def peripheral_nets(flat: dict, periphery: dict) -> dict:
    """Pair the nets at the same physical MOS terminals in the two extractions, in both directions."""
    forward, reverse = {}, {}
    for site, stubbed in periphery.items():
        actual = flat.get(site)
        if actual is None or (actual.model, actual.length, actual.width) != (
                stubbed.model, stubbed.length, stubbed.width):
            sys.exit(f"FAIL: peripheral device class or geometry differs at {site}")
        for a, b in zip(actual.nets, stubbed.nets):
            if forward.setdefault(a, b) != b or reverse.setdefault(b, a) != a:
                sys.exit(f"FAIL: peripheral terminal connectivity differs at {site}: {a} / {b}")
    return forward


def cell_groups(devices: dict, boundary: dict):
    """Connected components after cutting at nets incident on the verified peripheral devices."""
    incident = collections.defaultdict(list)
    for site, device in devices.items():
        for net in set(device.nets):
            if net not in boundary:
                incident[net].append(site)
    seen = set()
    for first in devices:
        if first in seen:
            continue
        group, pending = [], [first]
        while pending:
            site = pending.pop()
            if site in seen:
                continue
            seen.add(site)
            group.append(devices[site])
            if len(group) > 6:
                sys.exit(f"FAIL: more than six devices share internal storage wiring at {site}")
            for net in devices[site].nets:
                pending.extend(incident.pop(net, ()))
        yield first, group


def verify_cells(devices: dict, boundary: dict, stubs: list, schematic: list) -> None:
    # Each abstract array net has a single pin function. Every crossing must have a decoder
    # output, one complementary bit-line pair, and both supplies.
    roles = {}
    for crossing in stubs:
        for pin, net in zip(PINS, crossing):
            if roles.setdefault(net, pin) != pin:
                sys.exit(f"FAIL: bitcell pin functions shorted on {net}")
    expected = set(stubs)
    for site, group in cell_groups(devices, boundary):
        nets = {net for d in group for net in d.nets}
        internal = nets.difference(boundary)
        external = {n: roles.get(boundary[n]) for n in nets.intersection(boundary)}
        if len(group) != 6 or len(internal) != 2 or len(external) != 5 or set(external.values()) != set(PINS):
            sys.exit(f"FAIL: incomplete 6T cell or wrong peripheral connections at {site}: {external}")
        # Q/QB have no external labels of record. Try both assignments, keeping BL, BLB,
        # the actual decoder net, supplies, device classes, individual W/L and bulk terminals fixed.
        for q, qb in permutations(internal):
            names = {**external, q: "Q", qb: "QB"}
            if sorted(d.signature(names) for d in group) == schematic:
                break
        else:
            sys.exit(f"FAIL: in-place bitcell topology or W/L differs from the schematic at {site}")
        pins = {pin: boundary[n] for n, pin in external.items()}
        crossing = tuple(pins[p] for p in PINS)
        if crossing not in expected:
            sys.exit(f"FAIL: duplicate or unexpected in-place bitcell crossing at {site}: {crossing}")
        expected.remove(crossing)
    if expected:
        sys.exit(f"FAIL: missing in-place bitcells at {len(expected)} crossings")


def census(flat: Path, abstract: Path) -> dict:
    devices, flat_calls = extraction(flat)
    periphery, stubs = extraction(abstract)
    if flat_calls:
        sys.exit("FAIL: the flat extraction contains subcircuit calls")
    bitlines = {(bl, blb) for bl, blb, *_ in stubs}
    wordlines = {s[2] for s in stubs}
    grid = {(bl, blb, wl, "VDD", "VSS") for bl, blb in bitlines for wl in wordlines}
    if len(bitlines) != 64 or len(wordlines) != 128 or len(stubs) != CELLS or set(stubs) != grid:
        sys.exit("FAIL: expected one bitcell per crossing of 64 bit-line pairs and 128 wordlines")

    boundary = peripheral_nets(devices, periphery)
    cells = {site: d for site, d in devices.items() if site not in periphery}
    verify_cells(cells, boundary, stubs, bitcell_signature(SCHEMATIC))
    outside = collections.Counter(d.model.lower() for d in periphery.values())
    return {"flat_devices": len(devices), "bitcells": len(stubs), "devices_in_bitcells": len(cells),
            "devices_outside_bitcells": dict(sorted(outside.items())),
            "storage_nodes_private_to_their_cell": 2 * len(stubs),
            "bit_line_pairs": len(bitlines), "wordlines": len(wordlines), "cells_per_wordline": len(bitlines),
            "peripheral_nets_paired_by_device_terminals": len(boundary),
            "in_place_bitcells_matching_schematic_devices_and_connections": len(stubs)}


# The flat extraction's diagnostics: category -> (message pattern, what it does and does not affect).
FLAT_WARNINGS = {
    "merged_net_labels": (r"merges \d+ distinct labels",
                          "One net carries several label texts and is named after all of them. The census and the "
                          "compare pair nets by device terminals and hierarchy, not by these internal names."),
    "split_net_labels": (r"is drawn on \d+ separate nets",
                         "One label text is on several unconnected nets, which get numbered names. The labels do not "
                         "connect them; the census pairs each by its device terminals."),
    "pin_promotion": (r"net\(s\) to top-level pins from label",
                      "Labels below the top cell became pins of the flat netlist. The 78 declared boundary ports "
                      "are checked on the abstract extraction, not on this pin list."),
    "ignored_layers": (r"outside '\S+' deck's connectivity graph",
                       "Shapes on a layer the deck does not connect: 189/4, the prBoundary outline, which conducts "
                       "nothing."),
}


def summarize_warnings(warnings: list) -> dict:
    """Count the flat extraction's warnings by category; an unexplained one fails the record."""
    counts = dict.fromkeys(FLAT_WARNINGS, 0)
    for message in warnings:
        hits = [name for name, (pattern, _) in FLAT_WARNINGS.items() if re.search(pattern, message)]
        if len(hits) != 1:
            sys.exit(f"FAIL: unclassified flat-extraction warning: {message}")
        counts[hits[0]] += 1
    return {"total": len(warnings),
            "categories": {name: {"count": n, "scope": FLAT_WARNINGS[name][1]} for name, n in counts.items()}}


def load(path: Path) -> dict:
    return json.loads(path.read_text())


def record(work: Path) -> None:
    report = load(REPORTS / "lvs-macro.json")
    leaf = load(REPORTS / "lvs-macro-bitcell.json")
    extraction = load(work / "intact/extract.json")
    for name, r in (("macro", report), ("bitcell", leaf)):
        if r["status"] != "match" or r["error_count"] or r["power_connectivity"]["status"] == "mismatch":
            sys.exit(f"FAIL: {name} LVS is not clean")
    ports = socket_ports()
    if len(ports) != 78:
        sys.exit(f"FAIL: expected 78 socket ports, found {len(ports)}")
    require_boundary_pairing(report, ports)
    environment = extraction["environment"]
    deck = extraction["provenance"]["deck"]
    if environment["layout_sha256"] != sha(GDS) or not deck["released"]:
        sys.exit("FAIL: the extraction does not bind the committed GDS and a released deck")
    if (sha(work / "intact/.klt/lvs/macro.spice") != sha(EXTRACTED)
            or report["environment"]["layout_sha256"] != sha(EXTRACTED)
            or report["environment"]["reference_sha256"] != sha(REFERENCE)):
        sys.exit("FAIL: macro LVS report inputs differ from the extracted and reduced netlists")
    if (leaf["environment"]["layout_sha256"] != sha(LEAF_GDS)
            or leaf["environment"]["reference_sha256"] != sha(SCHEMATIC)):
        sys.exit("FAIL: bitcell LVS report inputs differ from the leaf GDS and item 1 schematic")
    flat = load(work / "flat.json")
    counted = load(work / "census.json")
    if flat["device_count"] != counted["flat_devices"]:
        sys.exit("FAIL: the census does not account for all devices in the flat extraction")
    if flat["netlist_sha256"] != sha(work / "flat.spice"):
        sys.exit("FAIL: the census used a different flat netlist")
    if flat["provenance"]["input"]["content_hash"] != "sha256:" + sha(GDS) or not flat["provenance"]["deck"]["released"]:
        sys.exit("FAIL: the census extraction does not bind the committed GDS and a released deck")
    ignored = [(e["layer"], e["datatype"]) for e in flat["ignored_layers"]]
    if ignored != [(189, 4)]:
        sys.exit(f"FAIL: the flat extraction ignored unexpected layers: {ignored}")
    controls = {}
    for case, (layer, x, y) in OPENS.items():
        r = load(work / case / "lvs.json")
        errors = [m for m in r["mismatches"] if m["severity"] == "error"]
        if r["status"] != "mismatch" or not errors:
            sys.exit(f"FAIL: the {case} open was not detected: {r['status']}")
        # what the errors name: the reference and layout nets, and the reference devices left unpaired
        named = sorted({str(entry["reference"]) for m in errors for entry in (m.get("net"), m.get("device"))
                        if entry and entry.get("reference")})
        # opening wordline r strands its decoder driver, devices DEC_WD_D[r]_*
        if not any(n.upper().startswith({"clk-pin": "CLK", "wordline": "DEC_WD_"}[case]) for n in named):
            sys.exit(f"FAIL: the {case} mismatch does not name the opened connection: {named}")
        controls[case] = {"reference_names_in_errors": named[:8],
                          "removed_via": {"layer": list(layer), "at_dbu": [x, y], "cell": "macro"},
                          "status": r["status"], "error_count": r["error_count"],
                          "error_categories": sorted({m["category"] for m in errors})}
    RECORD.write_text(json.dumps({
        "record_command": "./layout/reports/generate-lvs-macro.sh",
        "inputs_and_outputs": evidence_hashes(),
        "tool": {"klt_version": report["provenance"]["klt_version"],
                 "klayout_version": report["provenance"]["klayout_version"],
                 "engine": report["engine"]},
        "extraction": {"layout_sha256": environment["layout_sha256"], "deck": deck,
                       "netlist_sha256": sha(EXTRACTED), "abstract_cells": extraction["abstracted_cells"]},
        "compare": {"status": report["status"], "counts": report["counts"], "boundary_ports_paired": len(ports),
                    "power_connectivity": report["power_connectivity"]["status"],
                    "warnings": [{"category": m["category"], "description": m["description"]}
                                 for m in report["mismatches"]]},
        "bitcell_geometry_identical_to_standalone": True,
        "bitcell_lvs": {"status": leaf["status"], "klt_version": leaf["provenance"]["klt_version"],
                        "deck": leaf["provenance"]["deck"]},
        "census_extraction": {"layout_sha256": sha(GDS), "netlist_sha256": flat["netlist_sha256"],
                              **{k: flat["provenance"][k] for k in ("klt_version", "klayout_version", "deck")},
                              "warnings": summarize_warnings(flat["warnings"])},
        "mos_voltage_class": {"required": sorted(LV_MODELS), "schematic_models_checked": True,
                              "layouts_free_of_marker": list(HV_MARKER)},
        "census": counted,
        "negative_controls": controls,
    }, indent=2) + "\n")


def evidence_hashes(root: Path = ROOT) -> dict:
    paths = [path.relative_to(ROOT) for path in EVIDENCE]
    return {str(path): sha(root / path) for path in paths}


def check(root: Path = ROOT) -> None:
    record = load(root / RECORD.relative_to(ROOT))
    expected = evidence_hashes(root)
    recorded = record["inputs_and_outputs"]
    different_paths = recorded.keys() ^ expected.keys()
    if different_paths:
        sys.exit(f"FAIL: incorrect evidence paths in {RECORD.name}: {sorted(different_paths)}")
    for path, digest in expected.items():
        if recorded[path] != digest:
            sys.exit(f"FAIL: evidence binding for {path} differs from {RECORD.name}")
    for extraction in ("extraction", "census_extraction"):
        if record[extraction]["layout_sha256"] != expected[str(GDS.relative_to(ROOT))]:
            sys.exit(f"FAIL: {extraction} used a different macro GDS")
    print("PASS: macro LVS record matches the committed GDS, schematic, socket, netlists and reports")


def main() -> None:
    command, args = sys.argv[1], [Path(a) for a in sys.argv[2:]]
    if command == "census":
        print(json.dumps(census(*args), indent=2))
    else:
        {"prepare": prepare, "compare-request": compare_request, "record": record, "check": check}[command](*args)


if __name__ == "__main__":
    main()
