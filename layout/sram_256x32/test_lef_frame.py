"""``macro.lef`` and ``macro.gds`` are one frame, and the supply ports are reachable from above (issue #391).

Reads only the committed files (no layout build, no klt, no PDK), so it is quick:

    cd layout/sram_256x32 && uv run --with pytest --with klayout pytest -q test_lef_frame.py
"""

import os
import re
from functools import cache

import klayout.db as kdb
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
LEF = os.path.join(HERE, "macro.lef")
GDS = os.path.join(HERE, "macro.gds")

# LEF routing layer -> (GDS drawing layer, rank from the substrate up)
LAYERS = {"Metal1": ((8, 0), 1), "Metal2": ((10, 0), 2), "Metal3": ((30, 0), 3),
          "Metal4": ((50, 0), 4), "Metal5": ((67, 0), 5)}
SUPPLIES = ("VDD", "VSS")


def _um_box(values: list[float]) -> kdb.Box:
    return kdb.Box(*(round(v * 1000) for v in values))


@cache
def _lef():
    """``(header, pins, obs)``: header statements, ``{pin: [(layer, Box)]}`` and ``{layer: Region}`` in dbu."""
    header, pins, obs = {}, {}, {}
    pin = layer = None
    in_obs = False
    for line in open(LEF):
        t = line.split()
        if not t:
            continue
        if t[0] == "FOREIGN":
            header["FOREIGN"] = (float(t[2]), float(t[3]))
        elif t[0] == "ORIGIN":
            header["ORIGIN"] = (float(t[1]), float(t[2]))
        elif t[0] == "SIZE":
            header["SIZE"] = (float(t[1]), float(t[3]))
        elif t[0] == "PIN":
            pin, in_obs = t[1], False
            pins[pin] = []
        elif t[0] == "OBS":
            pin, in_obs = None, True
        elif t[0] == "LAYER":
            layer = t[1]
        elif t[0] in ("RECT", "POLYGON"):
            v = [float(x) for x in t[1:t.index(";")]]
            if t[0] == "RECT":
                shape = kdb.Polygon(_um_box(v))
            else:
                shape = kdb.Polygon([kdb.Point(round(x * 1000), round(y * 1000)) for x, y in zip(v[::2], v[1::2])])
            if in_obs:
                obs.setdefault(layer, kdb.Region()).insert(shape)
            else:
                pins[pin].append((layer, shape.bbox()))
    return header, pins, obs


@cache
def _gds():
    layout = kdb.Layout()
    layout.read(GDS)
    return layout, layout.cell("macro")


def _metal(layout, cell, layer: str) -> kdb.Region:
    return kdb.Region(cell.begin_shapes_rec(layout.layer(*LAYERS[layer][0]))).merged()


def frame_problems(header: dict, bbox: kdb.Box) -> list[str]:
    """Ways the LEF header disagrees with a GDS top cell that a flow places by its own origin."""
    out = [f"{k} is {header[k]}, not (0, 0)" for k in ("FOREIGN", "ORIGIN") if header[k] != (0.0, 0.0)]
    size = tuple(round(v * 1000) for v in header["SIZE"])
    if (bbox.left, bbox.bottom) != (0, 0):
        out.append(f"GDS bbox lower-left is ({bbox.left}, {bbox.bottom}) nm, not (0, 0)")
    if (bbox.width(), bbox.height()) != size:
        out.append(f"GDS bbox is {bbox.width()} x {bbox.height()} nm, LEF SIZE is {size[0]} x {size[1]}")
    return out


def test_lef_and_gds_share_a_frame():
    assert frame_problems(_lef()[0], _gds()[1].bbox()) == []


def test_frame_check_has_teeth():
    header, bbox = _lef()[0], _gds()[1].bbox()
    assert frame_problems(header, bbox.moved(-230900, -154810))
    assert frame_problems(dict(header, FOREIGN=(-230.9, -154.81)), bbox)


def test_every_lef_port_is_drawn_metal():
    layout, top = _gds()
    _, pins, _ = _lef()
    metal = {name: _metal(layout, top, name) for name in {l for ports in pins.values() for l, _ in ports}}
    bare = [(p, l, str(b)) for p, ports in pins.items() for l, b in ports if not (kdb.Region(b) - metal[l]).is_empty()]
    assert pins and all(pins.values()) and bare == []


@pytest.mark.parametrize("net", SUPPLIES)
def test_supply_port_is_reachable_from_above(net):
    """A via stack from above reaches the port: no OBS over it on its own layer or any higher one."""
    layout, top = _gds()
    _, pins, obs = _lef()
    assert set(obs) <= set(LAYERS)
    open_ports = [
        (layer, box) for layer, box in pins[net]
        if all((kdb.Region(box) & region).is_empty() for name, region in obs.items()
               if LAYERS[name][1] >= LAYERS[layer][1])
    ]
    assert open_ports
    # the port is the metal the net's own label names, and no other supply's
    other = SUPPLIES[1 - SUPPLIES.index(net)]
    labels = {}
    it = top.begin_shapes_rec(layout.layer(67, 25))
    while not it.at_end():
        if it.shape().is_text():
            labels[it.shape().text.string] = it.shape().text.transformed(it.trans()).position()
        it.next()
    for _, box in open_ports:
        assert box.contains(labels[net]) and not box.contains(labels[other])


def test_def_placement_and_gds_merge_puts_metal_under_the_pins(tmp_path):
    """Place the macro by its LEF at a non-zero location and merge the GDS, as place-and-route does."""
    at = kdb.Vector(100_000, 200_000)
    path = tmp_path / "top.def"
    path.write_text(
        'VERSION 5.8 ;\nDIVIDERCHAR "/" ;\nBUSBITCHARS "[]" ;\nDESIGN top ;\nUNITS DISTANCE MICRONS 1000 ;\n'
        "DIEAREA ( 0 0 ) ( 1000000 1000000 ) ;\n"
        f"COMPONENTS 1 ;\n- u macro + PLACED ( {at.x} {at.y} ) N ;\nEND COMPONENTS\nEND DESIGN\n")
    opts = kdb.LoadLayoutOptions()
    cfg = opts.lefdef_config
    cfg.lef_files = [LEF]
    cfg.read_lef_with_def = False
    cfg.macro_layout_files = [GDS]
    cfg.macro_resolution_mode = 2  # always take the macro's geometry from the GDS
    opts.lefdef_config = cfg
    merged = kdb.Layout()
    merged.read(str(path), opts)
    top = merged.cell("top")
    _, pins, _ = _lef()
    metal = {name: _metal(merged, top, name) for name in {l for ports in pins.values() for l, _ in ports}}
    missed = [(p, l) for p, ports in pins.items() for l, b in ports
              if not (kdb.Region(b.moved(at)) - metal[l]).is_empty()]
    assert missed == []
