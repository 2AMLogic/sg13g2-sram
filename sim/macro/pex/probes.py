"""Bind the flat, lumped-RC macro to the pin and device correspondence from item 4."""

from pathlib import Path
from dataclasses import replace
import re
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "layout/reports"))
import lvs_macro as lvs
sys.path.insert(0, str(ROOT / "sim/array"))
from array_post import _join_continuations


def extracted_devices(netlist):
    """Read the pinned PDK writer's devices, keeping both terminal and metal hub names.

    Only the connectivity audit contracts the series resistors. The simulator
    receives the original PEX file, including every terminal leg and capacitor.
    """
    lines = _join_continuations(netlist.read_text())
    hubs = {}
    for line in lines:
        if line.startswith("R") and not line.startswith("Rvsubs_dctie "):
            _, leg, hub, ohms = line.split()
            if leg in hubs or float(ohms) <= 0:
                raise ValueError(f"unexpected lumped resistor: {line}")
            hubs[leg] = hub
    if not hubs or hubs.keys() & set(hubs.values()):
        raise ValueError("expected single-level parasitic stars")

    classes = {"sg13_lv_nmos": "NFET", "sg13_lv_pmos": "PFET"}
    devices, terminals = {}, {}
    for i, line in enumerate(lines):
        if not line.startswith("X"):
            continue
        name, drain, gate, source, body, model, *params = line.split()
        comment = lines[i - 1].split()
        if comment[:3] != ["*", "device", "instance"] or comment[3] != name[1:]:
            raise ValueError(f"missing physical site for {name}")
        site = comment[6]
        if site in devices or model not in classes:
            raise ValueError(f"unexpected MOS at {site}: {line}")
        geometry = dict(p.split("=") for p in params)
        if not all(geometry[p].endswith("U") for p in ("W", "L")):
            raise ValueError(f"unsupported MOS dimensions at {site}")
        terminals[site] = (drain, gate, source, body)
        nets = tuple(hubs.get(n, n) for n in terminals[site])
        devices[site] = lvs.Mos(nets, classes[model], float(geometry["L"][:-1]), float(geometry["W"][:-1]))
    return devices, terminals


def probe_map(netlist):
    """Find storage nodes by WL and BL/BLB connectivity, independent of extraction order."""
    devices, terminals = extracted_devices(netlist)
    periphery, stubs = lvs.extraction(lvs.EXTRACTED)
    # KLayout's SI-to-µm conversion can read a 0.3U width as 0.30000000000000004.
    periphery = {site: replace(d, length=round(d.length, 12), width=round(d.width, 12))
                 for site, d in periphery.items()}
    boundary = lvs.peripheral_nets(devices, periphery)
    cells = {site: d for site, d in devices.items() if site not in periphery}
    lvs.verify_cells(cells, boundary, stubs, lvs.bitcell_signature(lvs.SCHEMATIC))
    report = lvs.load(lvs.REPORTS / "lvs-macro.json")
    reference = {row["layout"]: row["reference"] for row in report["net_correspondence"]
                 if row["layout_circuit"] == "MACRO" and row["reference_circuit"] == "MACRO"}
    per_net = {n: reference[b] for n, b in boundary.items()}
    # A swapped port must fail even if both legs have the same set of pin names.
    for row in report["net_correspondence"]:
        if row["pin"] and row["layout_circuit"] == "MACRO" and per_net.get(row["reference"]) != row["reference"]:
            raise ValueError(f"unpaired physical pin {row['reference']}")

    probes = {}
    for site, device in cells.items():
        drain, gate, source, _ = device.nets
        wl = re.fullmatch(r"WL\[(\d+)\]", per_net.get(gate, ""))
        if not wl:
            continue
        bl, storage = (drain, source) if drain in boundary else (source, drain)
        bitline = re.fullmatch(r"S\[(\d+)\]_(BLB?)([01])", per_net[bl])
        if not bitline:
            raise ValueError(f"unexpected access device at {site}")
        lane, function, column = bitline.groups()
        node = "q" if function == "BL" else "qb"
        path = f"xs[{lane}].xa{column}.{node}[{wl[1]}]"
        if path in probes:
            raise ValueError(f"ambiguous storage node {path}")
        probes[path] = {"storage": storage, "wordline": gate, "bitline": bl,
                        "access_gate": terminals[site][1],
                        "access_bitline": terminals[site][0 if bl == drain else 2]}
    if len(probes) != 2 * lvs.CELLS or len({v["storage"] for v in probes.values()}) != len(probes):
        raise ValueError("expected two distinct storage nodes for each of 8192 cells")
    # Column-bias fixtures open only the complementary pull-up/pull-down
    # outputs on these three controls. All their original RC loads remain.
    drivers = {}
    for name in ("WL[45]", "PRE_B", "WE"):
        hub, = (n for n, ref in per_net.items() if ref == name)
        cuts = [(site, i) for site in periphery for i in (0, 2) if devices[site].nets[i] == hub]
        if sorted(devices[s].model for s, _ in cuts) != ["NFET", "PFET"]:
            raise ValueError(f"expected the CMOS output pair on {name}")
        drivers[name] = {"hub": hub, "devices": dict(cuts)}
    return probes, drivers


def observed_nets(mapping):
    """Associate each observable with its physical hubs and cell-side access terminals."""
    result = {}
    for name, lane, column in (("margin_and_write_completion", 1, 0),
                               ("read0", 0, 0), ("read1", 0, 1)):
        paths = [f"xs[{lane}].xa{column}.{n}[45]" for n in ("q", "qb")]
        result[name] = {"address": f"0x{0x5A + column:02X}", "lane": lane,
                        "storage": {p: mapping[p] for p in paths}}
    return result


def parasitics(netlist, hubs):
    """RC at the observed hubs, in the physical netlist's lumped-star convention."""
    result = {h: {"terminal_legs": 0, "largest_leg_ohm": 0., "ground_cap_f": 0.,
                  "coupling_cap_f": 0.} for h in sorted(hubs)}
    with netlist.open() as f:
        for line in f:
            if line.startswith("R"):
                _, _, hub, resistance = line.split()
                if hub in result:
                    result[hub]["terminal_legs"] += 1
                    result[hub]["largest_leg_ohm"] = max(result[hub]["largest_leg_ohm"], float(resistance))
            elif line.startswith("C"):
                _, a, b, capacitance = line.split()
                for hub, other in ((a, b), (b, a)):
                    if hub in result:
                        key = "ground_cap_f" if other in ("vsubs", "0") else "coupling_cap_f"
                        result[hub][key] += float(capacitance)
    return result
