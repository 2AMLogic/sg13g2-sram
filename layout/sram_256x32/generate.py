#!/usr/bin/env python3
"""Generate the SG13G2 SRAM macro layout (GDS) from the committed netlists.

The 256 x 32 macro is organised mux-2 (``design/macro/README.md``): 128 rows x
64 physical columns, 32 ``bit_slice`` of 2 bit-line pairs each. Top cell
``macro``. Run from the repo root::

    uv run --with klayout python3 layout/sram_256x32/generate.py

Output (byte-stable; GDS timestamps are disabled): ``layout/sram_256x32/macro.gds``
and ``layout/sram_256x32/macro.socket.json`` (the socket descriptor that
``klt lef-abstract`` consumes), both in the LEF frame: macro bbox lower-left at (0, 0) (``write_gds``).

What is drawn
-------------
* **Array**: the ``bitcell`` of ``layout/bitcell/generate.py`` (imported, so the
  geometry has one source), tiled 128 x 64 with mirror abutment (odd rows
  mirrored in Y, odd columns in X). ``bl_pair`` is one column of 128 cells;
  ``bit_slice`` is two ``bl_pair`` (left normal, right X-mirrored) over the
  column path. Bit lines are continuous Metal1 stripes and wordlines
  continuous GatPoly rows across the whole array; no edge or corner dummies are
  drawn (ties are in-cell, ``layout/README.md``).
* **Periphery devices**: every other subcircuit in ``design/macro/macro.spice``
  (precharge, column mux, sense amp, write driver, gates, latches, predecoders,
  wordline drivers, control) is built as a cell of that name whose leaf
  devices are real transistors (Activ, GatPoly, Cont, Metal1, NWell, pSD) of
  the netlist's W and L, with Metal1 source/drain bars and a gate pad, each
  labelled with its net name. Devices are shelf-packed; the column-path cells
  are packed to fit the 2-column slice pitch directly under their bit lines.
* **Macro pins**: Metal2 squares on the macro boundary, each labelled on
  Metal2 text (10/25), named as in ``.subckt macro``.

Leaf-cell signal nets (issue #104)
---------------------------------
``MazeRouter`` is the net-aware router the periphery nets are drawn with: a two-layer (Metal2 vertical-
preferred, Metal3 horizontal-preferred, joined by Via2) maze on a 0.05 um lattice. Wires are M2.a wide, a
net keeps M2.b / M3.b to every other net's shape (and V2.b between vias), and nets cross on different layers.
Each terminal carries a VIA_PAD Metal2 square under its Via1 and each Via2 a PAD square on both layers
(issue #395: the PDK deck's endcap rules M2.c1 / M3.c1 / V2.c1 need 0.05 of metal beyond a via on both
sides of one axis, and its area rules M2.d / M3.d need 0.144 um2 of metal where nothing else joins the pad).
``flat_nets`` resolves the hierarchical nets of ``design/macro/macro.spice`` to flat nets per instance path
(supply, bit-line and wordline nets flagged as excluded). Every net with two or more D/G/S terminals inside
``inv``, ``inv_x4``, ``dlatch``, ``nand2/3/4``, ``nor2``, ``precharge``, ``column_mux``, ``sense_amp`` and
``write_driver`` is joined: Via1 on the terminal's Metal1 pad (an M1_PAD square each D/S/G terminal carries,
M1.d), then the router. The routes stay inside the cell
bounding box. The column-path cells are routed after the bit-line jogs and lanes, which are obstacles to them;
the other cells are packed ``LEAF_PACK_GAP`` apart to leave room. ``leaf_report`` lists, per cell, the nets
routed, the nets with one terminal, the nets excluded by rule and the nets the router could not join.

Latch and control nets (issue #106)
-----------------------------------
``route_hier`` joins, inside ``addr_latch``, ``data_latch``, ``out_latch`` and ``control``, the nets between their
leaf cells with the same router: one terminal per instance port (the leaf cell already joined its own terminals of
the port), a Via1 landing where the leaf cell drew none. The leaf cells' Metal2 / Metal3 are obstacles except the
shapes of the net being drawn. The leaf cells are packed ``HIER_PACK_GAP`` apart. ``hier_report`` lists, per cell, the
nets routed, the single-terminal nets (the cell's ports to other blocks, #95 children 4, 5), the nets excluded by rule
and the nets the router could not join.

Decoder nets (issue #105)
-------------------------
``route_hier`` also joins, inside ``predec3``, ``predec4``, ``wl_drivers`` and ``row_decoder``, the nets between their
child cells (``wl_driver`` is a routed leaf cell), with the same router, aimed by ``toward``; the children of the first
three are leaf cells, those of ``row_decoder`` are cells that ``route_hier`` already routed. A hierarchically routed cell
hands the cell above what a leaf cell does (``export_hier``: its Metal2 / Metal3 per net, body ties, Via2s, landings), so
the nesting needs no second mechanism. The wordline Metal2 stubs and Metal3 tracks that ``route_wordlines`` draws later
(``wl_reserve``) are obstacles; the stub leaves its terminal ``WL_STUB_DX`` sideways, and the wordline driver rows are far
enough apart to hold the track band.

What is NOT drawn (disclosed, not hidden)
-----------------------------------------
No signal routing between blocks and none to the pins (#95): the fan-out between blocks (4) and the pins (5). The ``VDD``/``VSS`` Metal2 squares are not
connected to the rails (#108) and are not declared as ports: the supply ports are the Metal5 trunks (#391). Every leaf-cell net and every periphery supply D/S terminal (#231) is drawn. The array
interface (wordlines, bit lines) is routed; the macro is placed, tapped and supplied, not fully
signal-connected. LVS (#30) and power delivery checks (#31) are the checks that must be run once routing exists.

Supply rails (issues #92, #102, #231)
-------------------------------------
The decoder-to-array gap holds the wordline Metal2 lanes and Metal3 tracks, so no rail uses
Metal1-Metal3 or Via1-Via3 there; only Metal4 crosses it.

* **Array**: every row seam carries a Metal1 pad on the VDD/VSS risers of each column (odd seams
  VDD, even seams VSS, as the mirror abutment merges the risers there), a Via1, and a Metal2
  strap across the array width, continued right of the array to the trunk (Via2, Metal3 pad,
  Via3, Metal4 pad, Via4). Seam 0 sits on the bit-line stacks, so it is a pad per column and a
  Metal4 strap.
* **Trunks**: two Metal5 stripes right of the array (VSS inner, VDD outer).
* **Periphery**: each device's tie Metal1 pad carries a Via1 and a Metal2 pad. A Metal2 stub,
  clear of the signal Metal2/Metal3, runs from it to a Via2/Metal3 pad/Via3 on the nearest Metal4
  lane of its net inside the same floorplan region (lanes every ``RAIL_LANE_PITCH``, VDD/VSS
  interleaved); lanes reach the trunk through a Via4. Every stack landing (Via2 / Via3 / Via4) draws a
  ``PAD`` square on each of its metals (issue #395). Where the Metal2 around a tie is taken by the leaf-cell
  nets, the stub leaves on Metal3 from a Via2 on the tie's pad, or is maze-routed (``tie_maze``) to a Via3 on
  the lane; ``tie_wiring`` records which. Each placed periphery D/S terminal whose resolved flat net in
  ``macro.spice`` is ``VDD`` or ``VSS`` (across repeated instances, independent of device polarity) is joined to
  its own device's tie on Metal1 when that tie shares the same supply net and Metal1 is clear, or else landed on
  Via1/Metal2 and routed to a lane of its supply; ``ds_wiring`` records which. Nothing below Metal4 enters the
  wordline gap.
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
import re
import sys
from dataclasses import dataclass, field

import klayout.db as kdb

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
NETLIST = os.path.join(ROOT, "design", "macro", "macro.spice")
GDS_PATH = os.path.join(HERE, "macro.gds")
SOCKET_PATH = os.path.join(HERE, "macro.socket.json")
TOP = "macro"

_spec = importlib.util.spec_from_file_location(
    "sg13g2_bitcell_generate", os.path.join(ROOT, "layout", "bitcell", "generate.py")
)
bc = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = bc
_spec.loader.exec_module(bc)

DBU = 0.001
GRID = 5  # manufacturing grid in dbu (0.005 um)

L_METAL2 = (10, 0)
L_METAL2_LBL = (10, 25)
L_VIA1 = (19, 0)
L_VIA2 = (29, 0)
L_METAL3 = (30, 0)
LAYER_NAMES = dict(bc._LAYER_NAMES)
LAYER_NAMES[L_VIA1] = "Via1"
LAYER_NAMES[L_VIA2] = "Via2"
LAYER_NAMES[L_METAL3] = "Metal3"
LAYER_NAMES[L_METAL2] = "Metal2"
LAYER_NAMES[L_METAL2_LBL] = "Metal2_text"

L_VIA3 = (49, 0)
L_METAL4 = (50, 0)
L_VIA4 = (66, 0)
L_METAL5 = (67, 0)
L_METAL5_LBL = (67, 25)
LAYER_NAMES[L_VIA3] = "Via3"
LAYER_NAMES[L_METAL4] = "Metal4"
LAYER_NAMES[L_VIA4] = "Via4"
LAYER_NAMES[L_METAL5] = "Metal5"
LAYER_NAMES[L_METAL5_LBL] = "Metal5_text"

VIA = 0.19  # V1.a / V2.a / V3.a: fixed 0.19 square
VIA_ENC = 0.05  # M*.c1 / V*.c1: endcap enclosure of a via, kept at 0.05 on all sides (the rule needs it on both
# sides of one axis; the deck's plain enclosure M*.c / V*.c is smaller)
VIA_PAD = VIA + 2 * VIA_ENC  # 0.29: a Via1 landing's Metal2 pad, merged with the net's wire (M2.d needs more only
# where nothing else joins the pad)
PAD = 0.40  # Metal2-5 pad of a Via2 / Via3 / Via4 landing, alone if no wire joins it: >= sqrt(M2.d..M5.d 0.144) = 0.38
# with margin, and VIA_PAD of endcap on every side
M1_PAD = 0.32  # Metal1 pad of a device terminal or a Via1 landing: >= sqrt(M1.d 0.09) = 0.30 with margin, and
# VIA_PAD of endcap on every side
TIE_ACT = 0.36  # tie Activ square: >= sqrt(Act.d 0.122) = 0.349 with margin
LANE_W = 0.40  # Metal4 lane
RAIL_LANE_PITCH = 4.0  # um between lanes of one net inside a region (VDD and VSS interleave at pitch / 2)
TRUNK_W = 0.80  # Metal5 trunk
TRUNK_OFFSET = 1.5  # um from the array right edge to the inner (VSS) trunk
TRUNK_PITCH = 1.4  # um between the VSS and VDD trunks
ROWS = 128
COLS = 64
SLICES = 32
PACK_GAP = 0.65  # um between packed cells (> NW.b 0.62; wells are inside the bbox)
DECODER_CLEAR = 1.0  # um between the address latch / control and the wordline gap: room for their body-tie stubs (issue #104)
LEAF_PACK_GAP = 1.2  # um between the devices of a signal-routed leaf cell: room for its Metal2/Metal3 nets (issue #104)
BLOCK_GAP = 3.0  # um between floorplan blocks
SLICE_MARGIN = 0.4  # um kept clear on each side of a slice's column path
PIN = 0.5  # um, macro pin square on Metal2
PIN_PITCH = 1.0  # um between left-edge pins

# ---- inter-block routing (rule values from `klt deck rules --deck sg13g2`) ----
M1_MIN_W = 0.16  # M1.a: minimum Metal1 width
M1_SPACE = 0.18  # M1.b: minimum Metal1 space or notch
V1 = 0.19  # V1.a: Via1 is a fixed 0.19 square
V1_SPACE = 0.22  # V1.b: minimum Via1 spacing (enforced on fallback supply landings; klt drc checks everywhere)
M2_W = 0.20  # M2.a
M2_SPACE = 0.21  # M2.b
V2 = 0.19  # V2.a
V2_SPACE = 0.22  # V2.b
M3_W = 0.20  # M3.a
M3_SPACE = 0.21  # M3.b
# Metal2/3 wires are 0.20 wide, so a Via (0.19) is enclosed by 0.005 per side (V2.c 0.005)
TRACK_PITCH = M3_W + M3_SPACE  # 0.41: private Metal3 track pitch (M2: same widths)
LANE_PITCH = 0.42  # Metal2 lane pitch in the wordline gap (>= M2_W + M2_SPACE)
TRACK_OFFSET = 0.5  # first private track above its decoder terminal row
LANE_MARGIN = 1.0  # um clear of the decoder edge / the array edge
WL_PAD_X = -0.25  # x of the wordline contact column, left of the array edge
WL_PAD_LEN = 0.80  # Metal2 of the wordline contact column (M2_W wide, the array-side lanes 0.21 away): >= M2.d / M2_W
BL_VIA_Y = -0.15  # y of the Via1 stack under each bit-line stripe
WL_FANOUT_GAP = round(2 * LANE_MARGIN + (ROWS - 1) * LANE_PITCH, 3)  # decoder-to-array gap
STUB_W = M2_W  # Metal2 stub from a tie to its lane
# a device's gate landing sits above its D/S terminal pads: the pads' half sizes plus M1_SPACE (Metal1) or M2_SPACE
# (Metal2, the same sum), with a margin
GATE_TERM_CLEAR = round(M1_PAD + M1_SPACE + 0.05, 3)  # 0.55: gate landing centre above the D/S terminal centre
GATE_BAR_CLEAR = round(-(bc.CO_ENC_ACT - bc.CO_ENC_M1) + M1_SPACE + 0.02 + M1_PAD / 2, 3)  # 0.34: above the Activ top

# ---- signal router (issue #104) ----
STEP = 50  # dbu: routing lattice pitch (0.05 um); wires are M2_W wide, centred on lattice nodes
WRONG_WAY = 4  # cost of a lattice step against a layer's preferred direction (Metal2 vertical, Metal3 horizontal)
MAX_ROUTE_TRIES = 30  # orderings tried per cell before a net is reported undrawn (issue #395: the via pads need more room)
MAX_EXPANSIONS = 400_000  # lattice nodes one search may settle before it is treated as cut off (an unreachable goal would
# otherwise settle the whole cell, and the rip-up orderings would each pay for it again)
ROUTE_MARGIN = 0.30  # um outside the devices' bbox a routed cell's wires may use (not the column path: its cells abut at the
# slice pitch, SLICE_MARGIN apart); the cell's bbox grows by what is drawn there, and the parent packs that bbox
VIA_COST = 16  # lattice steps a Via2 is worth (0.8 um): hopping layers for a short run is never worth it, so vias stay V2.b apart
LEAF_ROUTED = ("inv", "inv_x4", "dlatch", "nand2", "nand3", "nand4", "nor2",
               "precharge", "column_mux", "sense_amp", "write_driver", "wl_driver")
HIER_ROUTED = ("addr_latch", "data_latch", "out_latch", "control",
               "predec3", "predec4", "wl_drivers", "row_decoder")  # cells whose nets between child cells are routed (issues #106, #105)
HIER_PACK_GAP = 2.0  # um between the child cells of those: room for their Metal2 / Metal3 nets
WL_STUB_DX = -0.15  # um: the wordline Metal2 stub leaves its terminal sideways first, clear of the gate landing of the same driver
WL_ROW_TRACKS = 16  # wordline Metal3 tracks stacked above one decoder terminal row (``route_wordlines``)
COLPATH_CELLS = ("precharge", "column_mux", "sense_amp", "write_driver")
BLBM_CROSSING_CLEAR = M3_W + M3_SPACE  # M3.a + M3.b: Metal3 room a bit-line jog's lane must leave under a ``BLBM`` terminal band for the crossing ``route_leaf`` joins the net with
BLBM_JOGLANE_CLEAR = M2_W / 2 + M2_SPACE  # M2.a/2 + M2.b: how far right of the jog's own M2 terminal column the ``BLBM`` reserve starts (the reserve blocks a jog's lane landing, never its descent)
SUPPLY_NETS = ("VDD", "VSS")
TIE_MAZE_REACH = ((8.0, 5.0), (20.0, 10.0), (40.0, 16.0), (80.0, 40.0))  # um half-width / half-height of the tie maze window, smallest first


def dbu(v: float) -> int:
    return int(round(v / DBU))


def snap(v: float) -> float:
    """Round to the 0.005 um manufacturing grid."""
    return round(v / (GRID * DBU)) * (GRID * DBU)


KEEP = dbu(M2_SPACE + M2_W / 2)  # centre-line keep-out around another net's Metal2/Metal3 shape (M2.b / M3.b)
VIA_REACH = dbu(PAD + M2_SPACE) // STEP  # Chebyshev reach of a Via2 on the lattice: two PADs stay M2.b apart
PREACH = dbu(PAD / 2 + M2_SPACE)  # keep-out of a via's centre-line around another net's shape: its PAD stays M2.b away


# ---------------------------------------------------------------------------
# Netlist parsing
# ---------------------------------------------------------------------------
@dataclass
class Inst:
    name: str
    nets: list[str]
    ref: str
    params: dict[str, str]


@dataclass
class Subckt:
    name: str
    ports: list[str]
    insts: list[Inst] = field(default_factory=list)


def parse_netlist(path: str) -> dict[str, Subckt]:
    lines: list[str] = []
    for raw in open(path):
        raw = raw.rstrip("\n")
        if not raw.strip() or raw.lstrip().startswith("*"):
            continue
        if raw.startswith("+") and lines:
            lines[-1] += " " + raw[1:].strip()
        else:
            lines.append(raw.strip())
    subckts: dict[str, Subckt] = {}
    cur: Subckt | None = None
    for ln in lines:
        t = ln.split()
        head = t[0].lower()
        if head == ".subckt":
            cur = Subckt(t[1], t[2:])
            subckts[cur.name] = cur
        elif head == ".ends":
            cur = None
        elif cur is not None and t[0][0] in "Xx":
            params = dict(x.split("=", 1) for x in t[1:] if "=" in x)
            pos = [x for x in t[1:] if "=" not in x]
            cur.insts.append(Inst(t[0], pos[:-1], pos[-1], params))
    return subckts


def micron(s: str) -> float:
    m = re.fullmatch(r"([0-9.]+)u", s)
    if not m:
        raise ValueError(f"unsupported dimension {s!r}")
    return float(m.group(1))


# ---------------------------------------------------------------------------
# Flat-net resolution
# ---------------------------------------------------------------------------
_BL_NET = re.compile(r"^BLB?\d*$")
_WL_NET = re.compile(r"^WL(\[\d+\])?$")
DEVICE_REFS = ("sg13_lv_nmos", "sg13_lv_pmos")


def excluded_net(name: str) -> str | None:
    """Why a net is not signal-routed here: supply, bit line or wordline (routed by #92, #94)."""
    if name in SUPPLY_NETS:
        return "supply"
    if _BL_NET.match(name):
        return "bit line"
    if _WL_NET.match(name):
        return "wordline"
    return None


def flat_nets(nl: dict[str, Subckt], top: str = TOP) -> dict[str, dict]:
    """Resolve the hierarchical nets of ``top`` to flat nets, one per instance path.

    Returns ``{name: {"aliases": [...], "terminals": [(path, device, term)], "excluded": reason|None}}``
    where ``name`` is the alias nearest the top (``XS[3]/N1`` for a net internal to an instance) and a terminal is
    ``(instance path, device name, "D"/"G"/"S"/"B")``. A net is excluded when any alias is a supply,
    bit-line or wordline name. ``bitcell`` is a drawn leaf of the array and is not descended into."""
    parent: dict[tuple, tuple] = {}

    def find(a: tuple) -> tuple:
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a: tuple, b: tuple) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    terms: list[tuple[tuple, tuple[str, str, str]]] = []

    def walk(sub: str, path: tuple) -> None:
        for inst in nl[sub].insts:
            ipath = path + (inst.name,)
            if inst.ref in DEVICE_REFS:
                for t, n in zip("DGSB", inst.nets[:4]):
                    terms.append(((path, n), ("/".join(ipath[:-1]), inst.name, t)))
                    find((path, n))
            elif inst.ref in nl and inst.ref != "bitcell":
                for port, n in zip(nl[inst.ref].ports, inst.nets):
                    union((ipath, port), (path, n))
                walk(inst.ref, ipath)

    walk(top, ())
    groups: dict[tuple, list[tuple]] = {}
    for node in list(parent):
        groups.setdefault(find(node), []).append(node)
    members: dict[tuple, list] = {}
    for node, term in terms:
        members.setdefault(find(node), []).append(term)
    out: dict[str, dict] = {}
    for root, nodes in groups.items():
        nodes.sort(key=lambda pn: (len(pn[0]), pn[0], pn[1]))
        aliases = ["/".join(p + (n,)) for p, n in nodes]
        why = next((r for r in (excluded_net(n) for _, n in nodes) if r), None)
        out[aliases[0]] = {"aliases": aliases, "terminals": sorted(members.get(root, [])), "excluded": why}
    return out


# ---------------------------------------------------------------------------
# Net-aware router: Metal2 / Metal3 maze on a 0.05 um lattice
# ---------------------------------------------------------------------------
class MazeRouter:
    """Two-layer (layer 0 = Metal2, 1 = Metal3, joined by Via2) maze router.

    Wires are ``M2_W`` wide and centred on lattice nodes ``STEP`` apart. Every committed shape marks the nodes
    within ``KEEP`` of it as that net's (``owner`` = net id); a node claimed by two nets is blocked for both
    (-1), so a wire of another net never comes within the M2.b / M3.b spacing, and two nets cross only by using
    different layers. A via draws a ``PAD`` square on both layers, so it is placed only where a node and its
    ``PREACH`` surroundings are free of every other net on both layers (``powner``), and vias keep a Chebyshev
    distance of ``VIA_REACH`` from one another whatever their net. Terminals are Metal2 pads."""

    def __init__(self, left: int, bottom: int, right: int, top: int) -> None:
        h = dbu(M2_W / 2)
        self.i0, self.i1 = -(-(left + h) // STEP), (right - h) // STEP
        self.j0, self.j1 = -(-(bottom + h) // STEP), (top - h) // STEP
        self.nx, self.ny = self.i1 - self.i0 + 1, self.j1 - self.j0 + 1
        self.owner = [[[0] * self.ny for _ in range(self.nx)] for _ in range(2)]
        self.powner = [[[0] * self.ny for _ in range(self.nx)] for _ in range(2)]
        self.via_near: set[tuple[int, int]] = set()
        self.shapes: dict[int, list[tuple]] = {}  # net id -> [("wire", layer, a, b) | ("via", node)]

    @staticmethod
    def node(x: float, y: float) -> tuple[int, int]:
        return math.floor(dbu(x) / STEP + 0.5), math.floor(dbu(y) / STEP + 0.5)  # ties round up in every frame

    @staticmethod
    def via_box(node: tuple[int, int]) -> tuple[int, int, int, int]:
        """dbu box of the PAD square a via at ``node`` draws."""
        i, j = node
        h = dbu(PAD / 2)
        return i * STEP - h, j * STEP - h, i * STEP + h, j * STEP + h

    def inside(self, i: int, j: int) -> bool:
        return self.i0 <= i <= self.i1 and self.j0 <= j <= self.j1

    def _mark(self, own: list[list[int]], x0: int, y0: int, x1: int, y1: int, net: int, reach: int = KEEP) -> None:
        """On one layer's map (``owner``: wires, reach ``KEEP``; ``powner``: via PADs, reach ``PREACH``), claim every
        node whose centre-line would sit within ``reach`` of the dbu rectangle."""
        lo_i, hi_i = (x0 - reach) // STEP + 1, -(-(x1 + reach) // STEP) - 1
        lo_j, hi_j = (y0 - reach) // STEP + 1, -(-(y1 + reach) // STEP) - 1
        for i in range(max(lo_i, self.i0), min(hi_i, self.i1) + 1):
            col = own[i - self.i0]
            for j in range(max(lo_j, self.j0), min(hi_j, self.j1) + 1):
                o = col[j - self.j0]
                col[j - self.j0] = net if (o == 0 or o == net) and net > 0 else -1

    def _claim(self, layer: int, x0: int, y0: int, x1: int, y1: int, net: int) -> None:
        """A shape of ``net`` (dbu box) on ``layer``: its wire keep-out on the wire map and its via keep-out on the via map."""
        self._mark(self.owner[layer], x0, y0, x1, y1, net)
        self._mark(self.powner[layer], x0, y0, x1, y1, net, PREACH)

    def block(self, layer: int, x0: float, y0: float, x1: float, y1: float) -> None:
        """A hard obstacle (um box) on one layer, for every net."""
        self._claim(layer, dbu(x0), dbu(y0), dbu(x1), dbu(y1), -1)

    def own(self, layer: int, x0: float, y0: float, x1: float, y1: float, net: int) -> None:
        """Give ``net`` the nodes a wire could occupy inside its own shape (um box) on one layer: a wire there adds no
        geometry, so another net's keep-out around the shape does not apply to it."""
        h = M2_W / 2
        for own in (self.owner, self.powner):
            for i in range(max(-(-dbu(x0 + h) // STEP), self.i0), min(dbu(x1 - h) // STEP, self.i1) + 1):
                for j in range(max(-(-dbu(y0 + h) // STEP), self.j0), min(dbu(y1 - h) // STEP, self.j1) + 1):
                    if own[layer][i - self.i0][j - self.j0] in (0, -1, net):
                        own[layer][i - self.i0][j - self.j0] = net

    def pad(self, layer: int, node: tuple[int, int], net: int) -> None:
        """Claim the nodes around a terminal (its Metal2 landing is a VIA_PAD square)."""
        h = dbu(VIA_PAD / 2)
        i, j = node
        self._claim(layer, i * STEP - h, j * STEP - h, i * STEP + h, j * STEP + h, net)

    def connect(self, net: int, tree: set[tuple[int, int, int]], goals: set[tuple[int, int, int]],
                toward: tuple[int, int] | None = None):
        """Cheapest path from any (layer, i, j) of ``tree`` to a goal (layer, i, j); None if there is none.

        ``toward`` (an (i, j) node) turns the search into an A* aimed at it rather than one spreading in every
        direction, for a net of many terminals: the Manhattan distance to a node never overestimates a path to it (a
        lattice step costs at least 1), so the path found is still a cheapest one. Left at ``None`` the heuristic is
        0 and this *is* Dijkstra over the goal set. ``toward`` aims at *the one* goal: that heuristic is admissible
        only for the node it aims at, so an aimed call passes ``goals == {(0, *toward)}`` — with other goals in
        the set a first-popped goal can cost more than the cheapest path. ``route_net`` adds such goals (``alt``:
        the child cell's own shapes of the net, inside the child); without them the aimed and the unaimed search
        must agree, which ``test_router_aimed_and_unaimed_searches_agree`` checks."""
        import heapq

        assert toward is None or (0, *toward) in goals, (toward, goals)

        aimed = toward is not None
        gi, gj = toward if aimed else (0, 0)
        dist: dict[tuple, int] = {n: 0 for n in tree}
        prev: dict[tuple, tuple] = {}
        # Heap entries are (d + heuristic, d, layer, i, j). Unaimed the heuristic is 0, so the second element ties
        # wherever the first does and the pop order is the (d, layer, i, j) one a plain Dijkstra heap would give.
        heap = [((abs(i - gi) + abs(j - gj)) if aimed else 0, 0, l, i, j) for l, i, j in sorted(tree)]
        heapq.heapify(heap)
        owner, i0, i1, j0, j1 = self.owner, self.i0, self.i1, self.j0, self.j1
        powner = self.powner
        via_near = self.via_near
        big = 1 << 30
        budget = MAX_EXPANSIONS  # a search that has spread this far and found nothing is treated as cut off
        while heap:
            _, d, l, i, j = heapq.heappop(heap)
            if d > dist.get((l, i, j), big):
                continue
            budget -= 1
            if budget < 0:
                return None
            if (l, i, j) in goals:
                path = [(l, i, j)]
                while path[-1] in prev:
                    path.append(prev[path[-1]])
                return path[::-1]
            ch, cv = (WRONG_WAY, 1) if l == 0 else (1, WRONG_WAY)  # Metal2 prefers vertical, Metal3 horizontal
            own = owner[l]
            nxt = []
            for c, i2, j2 in ((ch, i + 1, j), (ch, i - 1, j), (cv, i, j + 1), (cv, i, j - 1)):
                if i0 <= i2 <= i1 and j0 <= j2 <= j1:
                    o = own[i2 - i0][j2 - j0]
                    if o == 0 or o == net:
                        nxt.append((c, l, i2, j2))
            if (i, j) not in via_near:  # the via's PAD needs its PREACH surroundings free of other nets on both layers
                o = powner[0][i - i0][j - j0]
                if (o == 0 or o == net) and powner[l][i - i0][j - j0] in (0, net):
                    nxt.append((VIA_COST, 1 - l, i, j))
            for c, l2, i2, j2 in nxt:
                n2 = (l2, i2, j2)
                if d + c < dist.get(n2, big):
                    dist[n2] = d + c
                    prev[n2] = (l, i, j)
                    h = (abs(i2 - gi) + abs(j2 - gj)) if aimed else 0
                    heapq.heappush(heap, (d + c + h, d + c, l2, i2, j2))
        return None

    def commit(self, net: int, path: list[tuple[int, int, int]]) -> None:
        h = dbu(M2_W / 2)
        out = self.shapes.setdefault(net, [])
        for (l, i, j), (l2, i2, j2) in zip(path, path[1:]):
            if l != l2:
                out.append(("via", (i, j)))
                for di in range(-VIA_REACH, VIA_REACH + 1):
                    for dj in range(-VIA_REACH, VIA_REACH + 1):
                        self.via_near.add((i + di, j + dj))
                x0, y0, x1, y1 = self.via_box((i, j))
                for lay in (0, 1):  # the via's PAD square is drawn on both layers
                    self._mark(self.owner[lay], x0, y0, x1, y1, net)
            else:
                last = out[-1] if out else None
                if (last and last[0] == "wire" and last[1] == l and last[3] == (i, j)
                        and (last[2][0] == i) == (i == i2) and (last[2][1] == j) == (j == j2)):
                    out[-1] = ("wire", l, last[2], (i2, j2))  # extend a straight run
                else:
                    out.append(("wire", l, (i, j), (i2, j2)))
                self._claim(l, min(i, i2) * STEP - h, min(j, j2) * STEP - h, max(i, i2) * STEP + h, max(j, j2) * STEP + h, net)

    def route_net(self, net: int, terminals: list[tuple[int, int]], directed: bool = False,
                  alt: dict[tuple[int, int], list[tuple[int, int, int]]] | None = None) -> bool:
        """Join the terminals (Metal2 pads, already claimed with ``pad``) into one tree. ``directed``: join the terminal
        nearest the tree next, searching toward it only (nets of many terminals). ``alt``: extra goal nodes per terminal
        (the same node on Metal3, where a child cell already draws this net's Metal3 there)."""
        if len(terminals) < 2:
            return True
        tree = {(0, *terminals[0])}
        todo = set(terminals[1:])
        todo -= {t for t in todo if (0, *t) in tree}
        while todo:
            if directed:
                near = min(sorted(todo), key=lambda t: min(abs(t[0] - n[1]) + abs(t[1] - n[2]) for n in tree))
                path = self.connect(net, tree, {(0, *near)} | set((alt or {}).get(near, ())), toward=near)
            else:
                path = self.connect(net, tree, {(0, *t) for t in todo})
            if path is None:
                return False
            self.commit(net, path)
            tree |= set(path)
            todo.discard(path[-1][1:])
        return True


def route_orders(names: list[str], size: dict[str, int]) -> list[list[str]]:
    """Net orderings to try: short nets first, long first, then reversed alphabetical."""
    by = sorted(names, key=lambda n: (size[n], n))
    return [by, by[::-1], sorted(names, reverse=True)]


OBST_HASH_PITCH = 5.0  # um cell size of the supply-rail obstacle spatial hash


class Obstacles:
    """Metal2/Metal3 obstacle hashes of one macro, indexed by an ``OBST_HASH_PITCH``-um grid, with the
    DRC-spacing model the supply-rail stubs are checked against: ``clear`` is the Metal2 rule (M2.b plus a
    0.01 margin to every other net's shape, or to a same-net shape not merging with the candidate; a corner
    overlap of two same-net shapes narrower than the stub is a sliver under M2.a), ``clear3`` the Metal3 rule
    (M3.b plus the same margin). Signal shapes are stored under net ``None`` and block every net."""

    def __init__(self) -> None:
        self.m2: dict[tuple[int, int], list[tuple[str | None, kdb.DBox]]] = {}
        self.m3: dict[tuple[int, int], list[kdb.DBox]] = {}

    @staticmethod
    def cells_of(b: kdb.DBox):
        for gx in range(int(b.left // OBST_HASH_PITCH), int(b.right // OBST_HASH_PITCH) + 1):
            for gy in range(int(b.bottom // OBST_HASH_PITCH), int(b.top // OBST_HASH_PITCH) + 1):
                yield gx, gy

    def add(self, net: str | None, b: kdb.DBox) -> None:
        item = (net, b)
        for c in self.cells_of(b):
            self.m2.setdefault(c, []).append(item)

    def add_m3(self, b: kdb.DBox) -> None:
        for c in self.cells_of(b):
            self.m3.setdefault(c, []).append(b)

    def clear(self, net: str, b: kdb.DBox) -> bool:
        e = b.enlarged(M2_SPACE + 0.01, M2_SPACE + 0.01)
        for c in self.cells_of(e):
            for n, ob in self.m2.get(c, ()):
                if e.overlaps(ob) and (n != net or not b.touches(ob)):
                    return False  # other net, or same net but neither merged nor 0.21 apart
                if n == net and e.overlaps(ob) and b.touches(ob):
                    ov = b & ob
                    if not ov.empty() and min(ov.width(), ov.height()) < STUB_W - 0.001:
                        return False  # a corner overlap of two same-net shapes is a sliver narrower than M2.a
        return True

    def clear3(self, b: kdb.DBox) -> bool:
        e = b.enlarged(M3_SPACE + 0.01, M3_SPACE + 0.01)
        return not any(e.overlaps(ob) for c in self.cells_of(e) for ob in self.m3.get(c, ()))


@dataclass
class RailState:
    """Draw target and bookkeeping the supply-rail tie searches share: the rails cell shapes are added to,
    the Via2s already committed per (region, net, lane) x position, and the lanes already serving a tie."""

    rc: kdb.Cell
    via2_at: dict[tuple[int, str, float], list[float]] = field(default_factory=dict)
    used: dict[tuple[int, str], set[float]] = field(default_factory=dict)


def in_wl_gap(x0: float, x1: float) -> bool:
    """An x-span intersecting the open wordline fan-out gap (0 to -WL_FANOUT_GAP): nothing below Metal4 may
    enter it, though a wire edge may reach its boundary."""
    return x1 > -WL_FANOUT_GAP and x0 < 0


def lane_positions(regions: list[kdb.Box], trunk_x: dict[str, float],
                   seam_pads: dict[str, list[float]]) -> dict[tuple[int, str], list[float]]:
    """Metal4 lane y positions per (region, net): per region, VDD at y0 + 0.6 + j * pitch, VSS half a pitch above.
    A lane keeps clear of every strap pad (Metal4 pad at a trunk) inside its x-range and of the other net's lanes;
    it moves (nearest free spot) rather than the pitch."""
    hp = PAD / 2  # the Metal4 pads at the trunk
    lanes: dict[tuple[int, str], list[float]] = {}
    for ri, rb in enumerate(regions):
        y0, y1 = rb.bottom * DBU, rb.top * DBU
        span = {n: (min(rb.left * DBU, trunk_x[n] - hp), max(rb.right * DBU, trunk_x[n] + hp)) for n in trunk_x}
        pads = {n: [y for m in trunk_x if span[n][0] <= trunk_x[m] + hp and trunk_x[m] - hp <= span[n][1]
                    for y in seam_pads[m]] for n in trunk_x}
        lanes[(ri, "VDD")], lanes[(ri, "VSS")] = [], []
        for j in range(int((y1 - 0.3 - y0) // RAIL_LANE_PITCH) + 1):
            for net, off in (("VDD", 0.6), ("VSS", 0.6 + RAIL_LANE_PITCH / 2)):
                nominal = y0 + off + j * RAIL_LANE_PITCH
                if nominal > y1 - 0.3:
                    continue
                other = "VSS" if net == "VDD" else "VDD"
                for d in [0.0] + [s_ * 0.1 * i for i in range(1, 16) for s_ in (1, -1)]:
                    y = nominal + d
                    if y0 + 0.3 > y or y > y1 - 0.3:
                        continue
                    if any(abs(y - o) < LANE_W / 2 + hp + M3_SPACE for o in pads[net]):
                        continue
                    if any(abs(y - o) < LANE_W + M3_SPACE for o in lanes[(ri, other)]):
                        continue
                    break
                else:
                    raise AssertionError(f"no lane position near y={nominal} in region {ri}")
                lanes[(ri, net)].append(round(y, 3))
    return lanes


# ---------------------------------------------------------------------------
# Layout helpers
# ---------------------------------------------------------------------------
class Gen:
    def __init__(self) -> None:
        self.layout = kdb.Layout()
        self.layout.dbu = DBU
        for lp, name in LAYER_NAMES.items():
            self.layout.set_info(self.layout.layer(*lp), kdb.LayerInfo(lp[0], lp[1], name))
        self.devs: dict[tuple[str, float, float], tuple[kdb.Cell, dict]] = {}
        self.cells: dict[str, kdb.Cell] = {}
        self.nl = parse_netlist(NETLIST)
        # placement record: subckt -> {instance name: (dx, dy in dbu)}; devices
        # also keep their D/G/S terminal points (um, in the parent's frame)
        self.place_of: dict[str, dict[str, tuple[int, int]]] = {}
        self.dev_pts: dict[str, dict[str, dict[str, tuple[float, float]]]] = {}
        # leaf-cell signal routing (issue #104): what was drawn and what was not, per cell
        self.leaf_report: dict[str, dict] = {}
        self.leaf_terms: dict[str, dict[str, list[tuple[float, float]]]] = {}  # cell -> net -> M1 landing points
        self.leaf_vias: dict[str, list[dict]] = {}
        self.leaf_shapes: dict[str, dict[str, dict[int, kdb.Region]]] = {}  # cell -> net -> {0: Metal2, 1: Metal3} drawn
        self.leaf_ties: dict[str, list[tuple[float, float]]] = {}  # cell -> body-tie points (their Metal2 / Metal3 pads)
        # routing of the nets between leaf cells (issue #106): report and terminal points per cell
        self.hier_report: dict[str, dict] = {}
        self.hier_landed: dict[str, set[str]] = {}  # hierarchical cell -> ports whose terminal already carries a landing
        self.hier_terms: dict[str, dict[str, list[tuple[float, float]]]] = {}

    def li(self, lp: tuple[int, int]) -> int:
        return self.layout.layer(*lp)

    def box(self, cell: kdb.Cell, lp, x0: float, y0: float, x1: float, y1: float) -> None:
        cell.shapes(self.li(lp)).insert(kdb.Box(dbu(x0), dbu(y0), dbu(x1), dbu(y1)))

    def text(self, cell: kdb.Cell, lp, s: str, x: float, y: float) -> None:
        cell.shapes(self.li(lp)).insert(kdb.Text(s, kdb.Trans(dbu(x), dbu(y))))

    # ---- one transistor ---------------------------------------------------
    def mos(self, kind: str, w: float, l: float) -> tuple[kdb.Cell, dict]:
        key = (kind, w, l)
        if key in self.devs:
            return self.devs[key]
        pad, gap = bc.PAD, bc.GAP
        assert w >= pad - 1e-9, f"W={w} below the contact-pad height {pad}"
        h = w
        name = f"sg13_lv_{kind}_w{w:g}_l{l:g}".replace(".", "p")
        c = self.layout.create_cell(name)
        x_s = (0.0, pad)
        x_g = (pad + gap, pad + gap + l)
        x_d = (x_g[1] + gap, x_g[1] + gap + pad)
        xw = x_d[1]
        self.box(c, bc.L_ACTIV, 0.0, 0.0, xw, h)
        # contacts: as many as fit at Cnt.b 0.18 spacing, centred, on grid
        n = int((h - 2 * bc.CO_ENC_ACT + 0.18) // (bc.CO + 0.18))
        while True:
            total = n * bc.CO + (n - 1) * 0.18
            m = math.floor(((h - total) / 2) / 0.005 + 1e-9) * 0.005
            if m >= bc.CO_ENC_ACT - 1e-9 and (h - total - m) >= bc.CO_ENC_ACT - 1e-9:
                break
            n -= 1
        ys = [m + i * (bc.CO + 0.18) for i in range(n)]
        # each D/S terminal: its contacts' bar, at least an M1_PAD square centred on the terminal (M1.d; the bar is
        # one box so the terminal reads as one pad)
        for xs in (x_s, x_d):
            cx = 0.5 * (xs[0] + xs[1])
            for y in ys:
                self.box(c, bc.L_CONT, cx - bc.CO / 2, y, cx + bc.CO / 2, y + bc.CO)
            self.box(c, bc.L_METAL1, cx - M1_PAD / 2, min(ys[0] - bc.CO_ENC_M1, h / 2 - M1_PAD / 2),
                     cx + M1_PAD / 2, max(ys[-1] + bc.CO + bc.CO_ENC_M1, h / 2 + M1_PAD / 2))
        # gate: poly over the channel with a landing pad above. The landing clears the D/S pads by M1_SPACE
        # (GATE_TERM_CLEAR, its Metal1 and Metal2 pads) and the top of the bars by M1_SPACE (GATE_BAR_CLEAR)
        gx = 0.5 * (x_g[0] + x_g[1])
        gcy = snap(max(h + GATE_BAR_CLEAR, h / 2 + GATE_TERM_CLEAR))
        y_pad0 = snap(gcy - bc.POLY_PAD / 2)
        self.box(c, bc.L_GATPOLY, x_g[0], -bc.GATE_ENDCAP, x_g[1], y_pad0 + 0.02)
        self.box(c, bc.L_GATPOLY, gx - 0.15, y_pad0, gx + 0.15, y_pad0 + bc.POLY_PAD)
        self.box(c, bc.L_CONT, gx - bc.CO / 2, gcy - bc.CO / 2, gx + bc.CO / 2, gcy + bc.CO / 2)
        self.box(c, bc.L_METAL1, gx - M1_PAD / 2, gcy - M1_PAD / 2, gx + M1_PAD / 2, gcy + M1_PAD / 2)
        # body tie: one TIE_ACT-square Activ with one Cont and a Metal1 pad, to the right of
        # the drain. pSD of the device (PMOS) or of the tie (NMOS p-tap) is kept
        # PSD_TO_NACT from the other polarity's Activ (pSD.e class), which sets the offset.
        tx0 = xw + bc.PSD_ENC_ACT + bc.PSD_TO_NACT
        tx0 = math.ceil(tx0 / 0.005 - 1e-9) * 0.005
        tx1 = tx0 + TIE_ACT
        ty0 = (h - TIE_ACT) / 2 if h > TIE_ACT else 0.0
        ty0 = math.floor(ty0 / 0.005 + 1e-9) * 0.005
        ty1 = ty0 + TIE_ACT
        self.box(c, bc.L_ACTIV, tx0, ty0, tx1, ty1)
        tcx, tcy = 0.5 * (tx0 + tx1), 0.5 * (ty0 + ty1)
        self.box(c, bc.L_CONT, tcx - bc.CO / 2, tcy - bc.CO / 2, tcx + bc.CO / 2, tcy + bc.CO / 2)
        # Metal1 pad (M1_PAD), a Via1, and the Metal2 PAD the rails leave from (issue #92)
        self.box(c, bc.L_METAL1, tcx - M1_PAD / 2, tcy - M1_PAD / 2, tcx + M1_PAD / 2, tcy + M1_PAD / 2)
        self.box(c, L_VIA1, tcx - VIA / 2, tcy - VIA / 2, tcx + VIA / 2, tcy + VIA / 2)
        self.box(c, L_METAL2, tcx - PAD / 2, tcy - PAD / 2, tcx + PAD / 2, tcy + PAD / 2)
        if kind == "pmos":
            # pSD encloses the PFET gate by PSD_ENC_GATE where it ends at the Activ (pSD.i), by PSD_ENC_ACT elsewhere
            self.box(c, bc.L_PSD, -bc.PSD_ENC_ACT, -bc.PSD_ENC_GATE, xw + bc.PSD_ENC_ACT, h + bc.PSD_ENC_GATE)
            # n-well tie (n+ Activ, no pSD) inside the device's well
            self.box(c, bc.L_NWELL, -bc.NW_ENC_PACT, -bc.NW_ENC_PACT, tx1 + bc.NW_ENC_NACT, h + bc.NW_ENC_PACT)
        else:
            # p-substrate tie: pSD over the tie
            self.box(c, bc.L_PSD, tx0 - bc.PSD_ENC_ACT, ty0 - bc.PSD_ENC_ACT, tx1 + bc.PSD_ENC_ACT, ty1 + bc.PSD_ENC_ACT)
        pts = {
            "D": (0.5 * (x_s[0] + x_s[1]), h / 2),
            "G": (gx, gcy),
            "S": (0.5 * (x_d[0] + x_d[1]), h / 2),
            "B": (tcx, tcy),
        }
        self.devs[key] = (c, pts)
        return c, pts

    # ---- packing ----------------------------------------------------------
    def pack(self, items: list[kdb.Cell], max_w: float, pack_gap: float = PACK_GAP,
             lattice: bool = False, row_gap: float | None = None) -> tuple[list[tuple[kdb.Cell, int, int]], int, int]:
        """Shelf-pack cells by bbox. Returns [(cell, dx, dy)] placing each
        bbox's lower-left at the shelf position, plus the packed width/height.
        ``lattice``: offsets are multiples of ``STEP``, so a child's routing lattice is the parent's. ``row_gap``:
        the space between shelves, where it differs from the one between cells (the wordline driver rows)."""
        gap, mw = dbu(pack_gap), dbu(max_w)
        rgap = gap if row_gap is None else dbu(row_gap)
        out: list[tuple[kdb.Cell, int, int]] = []
        x = y = row_h = used = 0
        for c in items:
            bb = c.bbox()
            if x > 0 and x + bb.width() > mw:
                y += row_h + rgap
                x = row_h = 0
            dx, dy = x - bb.left, y - bb.bottom
            if lattice:
                dx, dy = -(-dx // STEP) * STEP, -(-dy // STEP) * STEP
                x, y = dx + bb.left, dy + bb.bottom
            assert dx % GRID == 0 and dy % GRID == 0, (c.name, dx, dy)
            out.append((c, dx, dy))
            x += bb.width() + gap
            row_h = max(row_h, bb.height())
            used = max(used, x - gap)
        return out, used, y + row_h

    def place(self, parent: kdb.Cell, child: kdb.Cell, dx: int, dy: int, trans: kdb.Trans | None = None) -> None:
        t = trans or kdb.Trans.R0
        parent.insert(kdb.CellInstArray(child.cell_index(), kdb.Trans(t.rot, t.is_mirror(), dx, dy)))

    # ---- generic subcircuit ----------------------------------------------
    def subckt(self, name: str, max_w: float | None = None) -> kdb.Cell:
        if name in self.cells:
            return self.cells[name]
        sc = self.nl[name]
        cell = self.layout.create_cell(name)
        self.cells[name] = cell
        items: list[kdb.Cell] = []
        meta: list[tuple[Inst, kdb.Cell, dict | None]] = []
        for inst in sc.insts:
            if inst.ref in ("sg13_lv_nmos", "sg13_lv_pmos"):
                kind = inst.ref.rsplit("_", 1)[1]
                dc, pts = self.mos(kind, micron(inst.params["w"]), micron(inst.params["l"]))
                items.append(dc)
                meta.append((inst, dc, pts))
            else:
                ch = self.build(inst.ref)
                items.append(ch)
                meta.append((inst, ch, None))
        area = sum(c.bbox().width() * c.bbox().height() for c in items) * DBU * DBU
        widest = max(c.bbox().width() for c in items) * DBU
        mw = max_w if max_w is not None else max(widest, math.sqrt(area) * 1.6)
        placed, _, _ = self.pack(items, mw, HIER_PACK_GAP if name in HIER_ROUTED else
                                 LEAF_PACK_GAP if name in LEAF_ROUTED and name not in COLPATH_CELLS else PACK_GAP,
                                 lattice=name in HIER_ROUTED,
                                 row_gap=max(HIER_PACK_GAP, self.wl_band_overshoot()) if name == "wl_drivers" else None)
        self.place_of[name] = {}
        self.dev_pts[name] = {}
        for (inst, ch, pts), (_, dx, dy) in zip(meta, placed):
            self.place(cell, ch, dx, dy)
            self.place_of[name][inst.name] = (dx, dy)
            if pts is not None:
                self.dev_pts[name][inst.name] = {t: (p[0] + dx * DBU, p[1] + dy * DBU) for t, p in pts.items()}
                # SPICE order: d g s b (B is the body tie)
                for term, net in zip("DGSB", inst.nets[:4]):
                    px, py = pts[term]
                    self.text(cell, bc.L_METAL1_LBL, net, px + dx * DBU, py + dy * DBU)
        if name in COLPATH_CELLS:
            self.route_leaf(name, cell, phase="pads")  # their nets are routed after the bit-line jogs (``bit_slice``)
        elif name == "wl_driver":  # placed once per wordline: keeps room for ``route_wordlines`` over its terminal
            band = self.wl_reserve(name, "WL", worst=True)
            self.route_leaf(name, cell, [(l, kdb.Box(dbu(a), dbu(b), dbu(c), dbu(d))) for l, a, b, c, d in band])
        elif name in LEAF_ROUTED:
            self.route_leaf(name, cell)
        elif name in HIER_ROUTED:
            self.route_hier(name, cell)
        return cell

    def build(self, name: str) -> kdb.Cell:
        if name == "bitcell":
            return self.bitcell()
        if name == "bl_pair":
            return self.bl_pair()
        if name == "bit_slice":
            return self.bit_slice()
        if name in ("precharge", "column_mux", "sense_amp", "write_driver"):
            return self.subckt(name, max_w=2 * bc.W_CELL - 2 * SLICE_MARGIN)
        return self.subckt(name)


    # ---- routing ----------------------------------------------------------
    def terminal(self, cellname: str, net: str) -> tuple[float, float] | None:
        """Metal1 terminal point (um, in ``cellname``'s frame) of the first
        device in the subcircuit hierarchy whose D/G/S is on ``net`` (a port of
        ``cellname``), from the placement record."""
        for inst in self.nl[cellname].insts:
            off = self.place_of[cellname].get(inst.name)
            if off is None:
                continue
            if inst.name in self.dev_pts[cellname]:
                for t, n in zip("DGS", inst.nets[:3]):
                    if n == net:
                        return self.dev_pts[cellname][inst.name][t]
            else:
                sub = self.nl[inst.ref]
                for port, n in zip(sub.ports, inst.nets):
                    if n == net:
                        r = self.terminal(inst.ref, port)
                        if r is not None:
                            return (r[0] + off[0] * DBU, r[1] + off[1] * DBU)
        return None

    # ---- leaf-cell signal routing (issue #104) ------------------------------
    def draw_shapes(self, cell: kdb.Cell, shapes: list[tuple]) -> tuple[dict[int, kdb.Region], list[dict]]:
        """Draw a ``MazeRouter`` net's wires (Metal2 / Metal3) and Via2s into ``cell``; returns the net's regions per
        layer and its vias."""
        drawn = {0: kdb.Region(), 1: kdb.Region()}
        vias: list[dict] = []
        for sh in shapes:
            if sh[0] == "wire":
                _, l, a, b = sh
                self.seg(cell, L_METAL2 if l == 0 else L_METAL3, M2_W,
                         a[0] * STEP * DBU, a[1] * STEP * DBU, b[0] * STEP * DBU, b[1] * STEP * DBU)
                drawn[l].insert(kdb.Box(dbu(min(a[0], b[0]) * STEP * DBU - M2_W / 2), dbu(min(a[1], b[1]) * STEP * DBU - M2_W / 2),
                                        dbu(max(a[0], b[0]) * STEP * DBU + M2_W / 2), dbu(max(a[1], b[1]) * STEP * DBU + M2_W / 2)))
            else:
                x, y = sh[1][0] * STEP * DBU, sh[1][1] * STEP * DBU
                self.via_pad(cell, L_VIA2, x, y)
                self.rect(cell, L_METAL2, x, y, PAD, PAD)
                self.rect(cell, L_METAL3, x, y, PAD, PAD)
                vias.append({"x": round(x, 3), "y": round(y, 3)})
        return drawn, vias

    def draw_landings(self, cell: kdb.Cell, terms: list[tuple[float, float]]) -> None:
        """A net's Via1 landings on its terminal points (the device drew each point's M1_PAD square)."""
        for x, y in sorted(set(terms)):
            self.m1_via1(cell, x, y)

    def route_leaf(self, name: str, cell: kdb.Cell, extra: list[tuple[int, kdb.Box]] = (), phase: str = "all") -> None:
        """Draw the intra-cell signal nets of a leaf cell on Metal2/Metal3 (Via1 landings on the Metal1 terminals).

        A net is drawn when it has two or more D/G/S terminals in the cell; supply nets and the bit-line nets
        (routed at slice level) are not signal-routed here, and a net with one terminal has nothing to join.
        Whatever is not drawn is listed in ``leaf_report``. The routes stay inside the cell's bounding box, so
        placement and every other cell are unchanged. ``phase`` "pads" only draws the terminal landings (so the
        slice's bit-line jogs, which are drawn next, keep clear of them) and sets nothing else up: the maze, the
        body-tie records and the report are built when the wires are routed; "wires" the nets between them."""
        pts = self.dev_pts[name]
        by_net: dict[str, list[tuple[str, str, tuple[float, float]]]] = {}
        for inst in self.nl[name].insts:
            if inst.name in pts:
                for t, n in zip("DGS", inst.nets[:3]):
                    by_net.setdefault(n, []).append((inst.name, t, pts[inst.name][t]))
        names = sorted(n for n, v in by_net.items() if not excluded_net(n) and len(v) >= 2)
        node = {n: [MazeRouter.node(x, y) for _, _, (x, y) in by_net[n]] for n in names}
        terms = {n: [p for _, _, p in by_net[n]] for n in names}
        if phase == "pads":
            for n in names:
                self.draw_landings(cell, terms[n])
            return
        report = {"routed": {}, "single_terminal": [], "excluded": {}, "failed": []}
        for n, v in sorted(by_net.items()):
            why = excluded_net(n)
            if why:
                report["excluded"][n] = {"reason": why, "terminals": len(v)}
            elif len(v) < 2:
                report["single_terminal"].append(n)
        ids = {n: k + 1 for k, n in enumerate(names)}
        bb = cell.bbox()
        if name not in COLPATH_CELLS:
            bb = bb.enlarged(dbu(ROUTE_MARGIN), dbu(ROUTE_MARGIN))
        mz = MazeRouter(bb.left, bb.bottom, bb.right, bb.top)
        # fixed obstacles: body-tie Metal2 pads, bit-line terminals (their Metal2 comes at slice level) and,
        # in the column path, the slice's bit-line Metal3 lanes
        hp = VIA_PAD / 2
        hpp = PAD / 2
        for inst in self.nl[name].insts:
            if inst.name in pts:
                tx, ty = pts[inst.name]["B"]
                self.leaf_ties.setdefault(name, []).append((tx, ty))
                mz.block(0, tx - hpp, ty - hpp, tx + hpp, ty + hpp)
                mz.block(1, tx - hpp, ty - hpp, tx + hpp, ty + hpp)  # room for a Via2 + Metal3 pad on the tie (rails)
        for n, v in by_net.items():
            if excluded_net(n) == "bit line":
                for _, _, (x, y) in v:  # the slice's bit-line jog lands a VIA_PAD square here
                    mz.block(0, x - hp, y - hp, x + hp, y + hp)
        for layer, eb in extra:  # Metal2 jogs and Metal3 lanes the parent already drew over the cell (bit lines)
            mz.block(layer, eb.left * DBU, eb.bottom * DBU, eb.right * DBU, eb.top * DBU)
        # a port's terminal keeps its VIA_REACH surroundings free of vias, so the cell above can land one there
        ports = set(self.nl[name].ports)
        for n in names:
            if n in ports:
                for t in node[n]:
                    mz.via_near.update((t[0] + a, t[1] + b) for a in range(-VIA_REACH, VIA_REACH + 1) for b in range(-VIA_REACH, VIA_REACH + 1))
        mz, failed = self.search_routes(bb, mz, names, ids, node)
        for n in names:
            if phase == "all":
                self.draw_landings(cell, terms[n])
            if n in failed:
                report["failed"].append(n)
                continue
            report["routed"][n] = len(by_net[n])
            drawn, vias = self.draw_net(cell, mz, ids[n], terms[n])
            self.leaf_shapes.setdefault(name, {})[n] = drawn
            self.leaf_vias.setdefault(name, []).extend({"net": n, **v} for v in vias)
        self.leaf_terms[name] = {n: [(t[0] * STEP * DBU, t[1] * STEP * DBU) for t in sorted(set(node[n]))]
                                 for n in names if n not in failed}
        self.leaf_report[name] = report

    def search_routes(self, bb: kdb.Box, base: MazeRouter, names: list[str], ids: dict[str, int],
                      node: dict[str, list[tuple[int, int]]], directed: bool = False,
                      alt: dict | None = None) -> tuple[MazeRouter, list[str]]:
        """Route ``names`` over ``base`` (its obstacles and claims), trying up to ``MAX_ROUTE_TRIES`` orderings; returns
        the router of the ordering that left the fewest nets undrawn, and those nets."""
        size = {n: max(1, sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a in node[n] for b in node[n])) for n in names}
        best = None
        tried: list[list[str]] = []
        orders = route_orders(names, size) if names else [[]]
        while orders and len(tried) < MAX_ROUTE_TRIES:
            order = orders.pop(0)
            if order in tried:
                continue
            tried.append(order)
            mz = MazeRouter(bb.left, bb.bottom, bb.right, bb.top)
            mz.owner = [[col[:] for col in lay] for lay in base.owner]
            mz.powner = [[col[:] for col in lay] for lay in base.powner]
            mz.via_near = set(base.via_near)
            for n in names:
                for t in node[n]:
                    mz.pad(0, t, ids[n])
            failed = []
            for n in order:
                if best is not None and len(failed) >= len(best[1]):
                    break  # more undrawn nets than the best ordering already: this one cannot replace it
                if not mz.route_net(ids[n], sorted(set(node[n])), directed, alt):
                    failed.append(n)
            if best is None or len(failed) < len(best[1]):
                best = (mz, failed)
            if not failed:
                break
            # rip up and reroute: the nets that did not fit go first next time
            orders.append(failed + [n for n in order if n not in failed])
            orders.append([n for n in order if n not in failed] + failed[::-1])
        return best if best else (base, [])

    def draw_net(self, cell: kdb.Cell, mz: MazeRouter, nid: int, terms: list[tuple[float, float]],
                 own: dict[int, kdb.Region] | None = None) -> tuple[dict[int, kdb.Region], list[dict]]:
        """Draw one routed net into ``cell``; returns its regions per layer and its Via2s. ``terms``: the net's
        terminal points, each carrying its Via1 landing's VIA_PAD Metal2 square. ``own``: shapes of the same
        net already in the cell (a leaf cell's, in this cell's frame); every gap under the layer's spacing between
        them and the new wires is filled (a morphological closing), as the net is one shape."""
        drawn, vias = self.draw_shapes(cell, mz.shapes.get(nid, []))
        for x, y in sorted(set(terms)):
            drawn[0].insert(kdb.Box(dbu(x - VIA_PAD / 2), dbu(y - VIA_PAD / 2), dbu(x + VIA_PAD / 2), dbu(y + VIA_PAD / 2)))
        for l in (0, 1):
            if own:
                drawn[l] += own[l]
        # two parts of one net that run closer than the layer's spacing (a wire folding back beside itself) are
        # joined: the gap is filled, so the pair is one shape instead of a spacing violation
        for l, lp in ((0, L_METAL2), (1, L_METAL3)):
            rg = drawn[l].merged()
            if own:
                h = dbu(M2_SPACE) // 2
                fill = rg.sized(h).sized(-h) - rg
                cell.shapes(self.li(lp)).insert(fill)
                drawn[l] += fill
                continue
            gaps = rg.space_check(dbu(M2_SPACE)) + rg.notch_check(dbu(M2_SPACE))
            for ep in gaps.each():
                # the check clips the facing edges where the gap opens, at off-grid points: grow the box outward to
                # the manufacturing grid (the deck's off-grid rule, issue #395)
                b = ep.bbox()
                fill = kdb.Box(b.left // GRID * GRID, b.bottom // GRID * GRID,
                               -(-b.right // GRID) * GRID, -(-b.top // GRID) * GRID)
                cell.shapes(self.li(lp)).insert(fill)
                drawn[l].insert(fill)
        return drawn, vias

    # ---- wordline room (issue #105) -------------------------------------------
    def wl_band_overshoot(self) -> float:
        """How far (um) the wordline Metal2 stubs and Metal3 tracks of one terminal row reach above the top of a
        ``wl_driver`` cell, with the spacing the next row's cell keeps to them."""
        c = self.cells["wl_driver"]
        top = TRACK_OFFSET + (WL_ROW_TRACKS - 1) * TRACK_PITCH
        return max(0.0, self.terminal("wl_driver", "WL")[1] + top + M3_W / 2 + M3_SPACE - c.bbox().top * DBU)

    def wl_reserve(self, name: str, port: str, worst: bool = False) -> list[tuple[int, float, float, float, float]]:
        """Metal2 / Metal3 boxes (layer, um, in ``name``'s frame) that ``route_wordlines`` will draw over the wordline
        terminals of ``name`` (ports ``port`` or ``port[r]``): the Metal2 stub up from each terminal and, ``TRACK_OFFSET``
        + k * ``TRACK_PITCH`` above its row, the Metal3 track that runs right to the decoder edge. In a frame that holds
        the whole row, k follows from the terminal's place in it (the rightmost gets the lowest track). A cell
        that is placed once per terminal (``worst``) cannot know k, so it keeps the whole band of ``WL_ROW_TRACKS``
        tracks across its width."""
        bb = self.cells[name].bbox()
        terms = [self.terminal(name, p) for p in self.nl[name].ports if p == port or re.fullmatch(re.escape(port) + r"\[\d+\]", p)]
        terms = [t for t in terms if t is not None]
        out: list[tuple[int, float, float, float, float]] = []
        hw3 = M3_W / 2
        hv = VIA_PAD / 2
        if worst:
            top = TRACK_OFFSET + (WL_ROW_TRACKS - 1) * TRACK_PITCH
            for tx, ty in terms:
                sx = snap(tx + WL_STUB_DX)
                out.append((0, tx - hv, ty - hv, tx + hv, ty + hv))  # the landing's Metal2 pad
                out.append((0, sx - M2_W / 2, ty - M2_W / 2, sx + M2_W / 2, ty + top + M2_W / 2))
                out.append((1, bb.left * DBU - ROUTE_MARGIN, ty + TRACK_OFFSET - hw3, bb.right * DBU + ROUTE_MARGIN, ty + top + hw3))
            return out
        rows: dict[float, list[tuple[float, float]]] = {}
        for t in terms:
            rows.setdefault(round(t[1], 2), []).append(t)
        for row in rows.values():
            assert len(row) <= WL_ROW_TRACKS, (name, len(row))
            for k, (tx, ty) in enumerate(sorted(row, key=lambda t: -t[0])):
                yt = ty + TRACK_OFFSET + k * TRACK_PITCH
                sx = snap(tx + WL_STUB_DX)
                out.append((0, tx - hv, ty - hv, tx + hv, ty + hv))  # the landing's Metal2 pad
                out.append((0, sx - M2_W / 2, ty - M2_W / 2, sx + M2_W / 2, yt + M2_W / 2))
                out.append((1, sx - M2_W / 2, yt - hw3, bb.right * DBU + ROUTE_MARGIN, yt + hw3))
        return out

    def route_hier(self, name: str, cell: kdb.Cell) -> None:
        """Draw the nets between the leaf cells of ``name`` (Metal2 / Metal3, Via1 landings on terminals with no landing yet).

        A net is the name an instance port is wired to; it is joined at one terminal per instance (the leaf cell
        already joined its own terminals of the port), supply nets are not drawn. The leaf cells' own Metal2 / Metal3
        shapes are obstacles, except the shapes of the nets being drawn, which the new wires may overlap. Nets that do
        not fit are listed in ``hier_report``."""
        insts = [i for i in self.nl[name].insts if i.ref in self.nl and i.ref not in DEVICE_REFS]
        by_net: dict[str, list[tuple[str, str, tuple[float, float], bool]]] = {}
        for inst in insts:
            dx, dy = (v * DBU for v in self.place_of[name][inst.name])
            for port, n in zip(self.nl[inst.ref].ports, inst.nets):
                t = self.terminal(inst.ref, port)
                if t is not None:
                    landed = self.port_landed(inst.ref, port)
                    by_net.setdefault(n, []).append((inst.name, port, (t[0] + dx, t[1] + dy), landed))
        report = {"routed": {}, "single_terminal": [], "excluded": {}, "failed": []}
        routed_here: dict[str, tuple[dict[int, kdb.Region], list[dict]]] = {}
        names = sorted(n for n, v in by_net.items() if not excluded_net(n) and len(v) >= 2)
        for n, v in sorted(by_net.items()):
            why = excluded_net(n)
            if why:
                report["excluded"][n] = {"reason": why, "terminals": len(v)}
            elif len(v) < 2:
                report["single_terminal"].append(n)
        ids = {n: k + 1 for k, n in enumerate(names)}
        bb = cell.bbox().enlarged(dbu(ROUTE_MARGIN), dbu(ROUTE_MARGIN))
        mz = MazeRouter(bb.left, bb.bottom, bb.right, bb.top)
        node = {n: [mz.node(x, y) for _, _, (x, y), _ in by_net[n]] for n in names}
        hp = PAD / 2
        own_boxes: list[tuple[int, int, kdb.Box]] = []  # (layer, net id, box in dbu) of leaf-cell shapes of the nets drawn here
        own_by_inst: dict[str, list[tuple[int, int, kdb.Box]]] = {}
        for inst in insts:
            dx, dy = self.place_of[name][inst.name]
            port_net = dict(zip(self.nl[inst.ref].ports, inst.nets))
            for lx, ly in self.leaf_ties.get(inst.ref, []):
                x, y = lx + dx * DBU, ly + dy * DBU
                for l in (0, 1):
                    mz.block(l, x - hp, y - hp, x + hp, y + hp)
            for n, regs in self.leaf_shapes.get(inst.ref, {}).items():
                nid = ids.get(port_net.get(n, ""), -1)
                for l in (0, 1):
                    for b in (r for poly in regs[l].merged().each() for r in poly.decompose_trapezoids(kdb.Polygon.TD_simple)):
                        bx = b.bbox().moved(dx, dy)
                        mz._claim(l, bx.left, bx.bottom, bx.right, bx.top, nid)
                        if nid > 0:
                            own_boxes.append((l, nid, bx))
                            own_by_inst.setdefault(inst.name, []).append((l, nid, bx))
        near = VIA_REACH  # a new Via2's PAD keeps M2.b / M3.b from the leaf cells' own
        for inst in insts:
            dx, dy = self.place_of[name][inst.name]
            for v in self.leaf_vias.get(inst.ref, []):
                vi, vj = mz.node(v["x"] + dx * DBU, v["y"] + dy * DBU)
                mz.via_near.update((vi + a, vj + b) for a in range(-near, near + 1) for b in range(-near, near + 1))
        for l, nid, bx in own_boxes:
            mz.own(l, bx.left * DBU, bx.bottom * DBU, bx.right * DBU, bx.top * DBU, nid)
        for n in names:
            for t in node[n]:
                mz.own(0, t[0] * STEP * DBU - VIA_PAD / 2, t[1] * STEP * DBU - VIA_PAD / 2,
                       t[0] * STEP * DBU + VIA_PAD / 2, t[1] * STEP * DBU + VIA_PAD / 2, ids[n])
        # a wire may also arrive anywhere on the child cell's own Metal2 / Metal3 of the net, not only on the terminal
        # node: a child via within VIA_REACH of the terminal keeps a new one away, and the terminal's Metal2 pocket
        # may be closed. These goals lie inside the child, so the aimed search stays close to admissible
        alt: dict[tuple[int, int], list[tuple[int, int, int]]] = {}
        hh = dbu(M2_W / 2)
        for n in names:
            for (iname, _, _, _), t in zip(by_net[n], node[n]):
                goals = alt.setdefault(t, [])
                for l, nid, bx in own_by_inst.get(iname, ()):
                    if nid == ids[n]:
                        goals.extend((l, i, j) for i in range(max(-(-(bx.left + hh) // STEP), mz.i0), min((bx.right - hh) // STEP, mz.i1) + 1)
                                     for j in range(max(-(-(bx.bottom + hh) // STEP), mz.j0), min((bx.top - hh) // STEP, mz.j1) + 1))
        for l, x0, y0, x1, y1 in self.wl_reserve(name, "WL"):  # what ``route_wordlines`` draws over the wordline terminals
            mz.block(l, x0, y0, x1, y1)
        mz, failed = self.search_routes(bb, mz, names, ids, node, directed=True, alt=alt)
        for n in names:
            for (_, _, (x, y), landed) in by_net[n]:
                if not landed:
                    self.m1_via1(cell, x, y)
            if n in failed:
                report["failed"].append(n)
                continue
            report["routed"][n] = len(by_net[n])
            own = {l: kdb.Region() for l in (0, 1)}
            for l, nid, bx in own_boxes:
                if nid == ids[n]:
                    own[l].insert(bx)
            drawn, vias = self.draw_net(cell, mz, ids[n], [p for _, _, p, _ in by_net[n]], own)
            routed_here[n] = (drawn, vias)
        # Metal1 landings (um) made here, per drawn net, for the connectivity check (the others are the leaf cells' own)
        self.hier_terms[name] = {n: [(t[0] * STEP * DBU, t[1] * STEP * DBU)
                                     for (_, _, _, landed), t in zip(by_net[n], node[n]) if not landed]
                                 for n in names if n not in failed}
        self.hier_report[name] = report
        self.export_hier(name, insts, routed_here, report)

    def port_landed(self, ref: str, port: str) -> bool:
        """Whether ``terminal(ref, port)`` already carries a Via1 landing joined to the rest of the port's net in ``ref``."""
        if ref in self.leaf_report:
            return port in self.leaf_report[ref]["routed"]
        return port in self.hier_landed.get(ref, ())

    def export_hier(self, name: str, insts: list[Inst], routed_here: dict[str, tuple[dict[int, kdb.Region], list[dict]]],
                    report: dict) -> None:
        """Make ``name`` look like a leaf cell to the cell above (issue #105): its drawn Metal2 / Metal3 per net, body ties,
        Via2s and Metal1 landings, in its own frame and keyed by its net names (``instance/net`` for a net internal to a
        child), the child cells' own plus the nets joined here; and the ports whose terminal is already landed."""
        shapes: dict[str, dict[int, kdb.Region]] = {}
        vias: list[dict] = []
        terms: dict[str, list[tuple[float, float]]] = {}
        ties: list[tuple[float, float]] = []
        for inst in insts:
            dx, dy = self.place_of[name][inst.name]
            port_net = dict(zip(self.nl[inst.ref].ports, inst.nets))

            def key(n: str) -> str:
                return port_net.get(n, f"{inst.name}/{n}")

            for n, regs in self.leaf_shapes.get(inst.ref, {}).items():
                tgt = shapes.setdefault(key(n), {0: kdb.Region(), 1: kdb.Region()})
                for l in (0, 1):
                    tgt[l] += regs[l].moved(dx, dy)
            ties += [(x + dx * DBU, y + dy * DBU) for x, y in self.leaf_ties.get(inst.ref, [])]
            vias += [{**v, "net": key(v["net"]), "x": round(v["x"] + dx * DBU, 3), "y": round(v["y"] + dy * DBU, 3)}
                     for v in self.leaf_vias.get(inst.ref, [])]
            for n, ps in self.leaf_terms.get(inst.ref, {}).items():
                terms.setdefault(key(n), []).extend((x + dx * DBU, y + dy * DBU) for x, y in ps)
        for n, (drawn, vs) in routed_here.items():
            shapes[n] = drawn
            vias += [{"net": n, **v} for v in vs]
        for n, ps in self.hier_terms[name].items():
            terms.setdefault(n, []).extend(ps)
        for n in report["failed"]:
            terms.pop(n, None)
        self.leaf_shapes[name], self.leaf_vias[name], self.leaf_terms[name], self.leaf_ties[name] = shapes, vias, terms, ties
        landed: set[str] = set()
        for p in self.nl[name].ports:
            if p in report["routed"]:
                landed.add(p)
                continue
            for inst in insts:
                hit = [(cp, self.terminal(inst.ref, cp)) for cp, n in zip(self.nl[inst.ref].ports, inst.nets) if n == p]
                hit = [cp for cp, t in hit if t is not None]
                if hit:
                    if self.port_landed(inst.ref, hit[0]):
                        landed.add(p)
                    break
        self.hier_landed[name] = landed

    def rect(self, cell: kdb.Cell, lp, cx: float, cy: float, w: float, h: float) -> None:
        self.box(cell, lp, snap(cx - w / 2), snap(cy - h / 2), snap(cx + w / 2), snap(cy + h / 2))

    def via_pad(self, cell: kdb.Cell, via, x: float, y: float) -> None:
        self.rect(cell, via, x, y, V1, V1)

    def seg(self, cell: kdb.Cell, lp, w: float, x0: float, y0: float, x1: float, y1: float) -> None:
        """Manhattan wire of width w between two centre points (square ends)."""
        self.box(cell, lp, snap(min(x0, x1) - w / 2), snap(min(y0, y1) - w / 2),
                 snap(max(x0, x1) + w / 2), snap(max(y0, y1) + w / 2))

    def m1_via1(self, cell: kdb.Cell, x: float, y: float) -> None:
        """Via1 on a device terminal's Metal1 pad (``mos`` drew the M1_PAD square there), with a VIA_PAD Metal2 pad over it."""
        self.via_pad(cell, L_VIA1, x, y)
        self.rect(cell, L_METAL2, x, y, VIA_PAD, VIA_PAD)

    def blbm_reserve(self) -> list[kdb.Box]:
        """Metal2 boxes (``bit_slice`` frame, um) over the ``column_mux`` ``BLBM`` terminal bands that
        ``route_bitlines`` keeps every bit-line jog clear of. Each band is the span of the terminals
        whose y sits within 1 um of each other, grown by ``BLBM_CROSSING_CLEAR`` on every side but
        never into the jog's own M2 terminal column (``BLBM_JOGLANE_CLEAR`` right of it), so the
        reserve blocks a jog's lane landing, not its descent. A jog pushed below its band leaves
        ``BLBM_CROSSING_CLEAR`` of clear Metal3 under the lane's bottom for the crossing
        ``route_leaf`` joins ``BLBM`` with (issue #159)."""
        out: list[kdb.Box] = []
        for inst in self.nl["bit_slice"].insts:
            off = self.place_of["bit_slice"].get(inst.name)
            if off is None or inst.ref != "column_mux":
                continue
            pts = [(x + off[0] * DBU, y + off[1] * DBU)
                   for sub in self.nl[inst.ref].insts
                   if sub.name in self.dev_pts[inst.ref]
                   for t, n in zip("DGS", sub.nets[:3]) if n == "BLBM"
                   for x, y in [self.dev_pts[inst.ref][sub.name][t]]]
            if not pts:
                continue
            tx = self.terminal(inst.ref, "BLB0")
            assert tx is not None, inst.ref
            x0 = tx[0] + off[0] * DBU + BLBM_JOGLANE_CLEAR
            bands: list[list[tuple[float, float]]] = []
            for p in sorted(pts, key=lambda p: -p[1]):
                if bands and bands[-1][0][1] - p[1] < 1.0:
                    bands[-1].append(p)
                else:
                    bands.append([p])
            for band in bands:
                out.append(kdb.Box(dbu(max(x0, min(p[0] for p in band) - BLBM_CROSSING_CLEAR)),
                                   dbu(min(p[1] for p in band) - BLBM_CROSSING_CLEAR),
                                   dbu(max(p[0] for p in band) + BLBM_CROSSING_CLEAR),
                                   dbu(max(p[1] for p in band) + BLBM_CROSSING_CLEAR)))
        return out

    def route_bitlines(self, cell: kdb.Cell) -> None:
        """Bit-line stripe bottoms to one BL/BLB terminal of the precharge and of
        the column mux. Per net: Via1 stack under the stripe, a Metal3 lane at the
        stripe's own x, and a Metal2 jog from each terminal to the lane (the jog
        y moves down in 0.1 um steps until it clears the other nets' Metal2, and
        the ``BLBM`` terminal bands of ``blbm_reserve`` until it clears those too)."""
        self.bl_terms: dict[str, list[tuple[float, float]]] = {}
        sl = {}  # net -> (stripe x, [terminal (x, y)])
        for inst in self.nl["bit_slice"].insts:
            if inst.ref != "bl_pair":
                continue
            col = int(inst.name[-1])
            fx = (lambda x, c=col: (c + 1) * bc.W_CELL - x if c % 2 else c * bc.W_CELL + x)
            sl[f"BL{col}"] = (snap(fx(bc.xc("pad_bl"))), [])
            sl[f"BLB{col}"] = (snap(fx(bc.xc("pad_blb"))), [])
        for inst in self.nl["bit_slice"].insts:
            off = self.place_of["bit_slice"].get(inst.name)
            if off is None or inst.ref not in ("precharge", "column_mux"):
                continue
            sub = self.nl[inst.ref]
            for port, n in zip(sub.ports, inst.nets):
                if n in sl:
                    t = self.terminal(inst.ref, port)
                    assert t is not None, (inst.name, port)
                    sl[n][1].append((snap(t[0] + off[0] * DBU), snap(t[1] + off[1] * DBU)))
        # every net's Metal2 pads are obstacles for the others from the start
        def pad_region(x: float, y: float, size: float = VIA_PAD) -> kdb.Region:
            return kdb.Region(kdb.Box(dbu(x - size / 2), dbu(y - size / 2), dbu(x + size / 2), dbu(y + size / 2)))

        # the periphery tie pads (Metal2, issue #92) are obstacles for every net
        supply = kdb.Region()
        for t in self.ties(cell):
            h = dbu(PAD / 2)
            supply.insert(kdb.Box(dbu(t["x"]) - h, dbu(t["y"]) - h, dbu(t["x"]) + h, dbu(t["y"]) + h))
        # the column-path cells' terminal landings (issue #104) are obstacles for every bit-line jog
        for inst in self.nl["bit_slice"].insts:
            off = self.place_of["bit_slice"].get(inst.name)
            if off is not None and inst.ref in COLPATH_CELLS:
                sub = kdb.Region(self.cells[inst.ref].begin_shapes_rec(self.li(L_METAL2)))
                supply += sub.transformed(kdb.Trans(off[0], off[1]))
        # the ``BLBM`` terminal bands (issue #159) are obstacles too: a jog pushed below its band
        # leaves the band's Metal3 crossing free under the jog's lane for ``route_leaf``
        for b in self.blbm_reserve():
            supply.insert(b)
        placed: dict[str, kdb.Region] = {}
        for net, (xs, terms) in sl.items():
            placed[net] = pad_region(xs, BL_VIA_Y, PAD)
            for tx, ty in terms:
                placed[net] += pad_region(tx, ty)
        for net, (xs, terms) in sl.items():
            self.m1_via1_stripe(cell, xs)
            mine = kdb.Region()
            lane_bot = BL_VIA_Y
            for tx, ty in sorted(terms, key=lambda t: -t[1]):
                self.m1_via1(cell, tx, ty)
                for k in range(0, 40):
                    yh = snap(ty - 0.1 * k)
                    cand = pad_region(xs, yh, PAD)  # the Via2 landing on the lane
                    for (x0, y0, x1, y1) in ((tx, ty, tx, yh), (tx, yh, xs, yh)):
                        w = M2_W
                        cand.insert(kdb.Box(dbu(min(x0, x1) - w / 2), dbu(min(y0, y1) - w / 2),
                                            dbu(max(x0, x1) + w / 2), dbu(max(y0, y1) + w / 2)))
                    other = supply.dup()
                    for n2, rg in placed.items():
                        if n2 != net:
                            other += rg
                    if (cand.sized(dbu(M2_SPACE) - 1) & other).is_empty():
                        break
                else:
                    raise AssertionError(f"no clear Metal2 jog for {net} at {tx},{ty}")
                self.seg(cell, L_METAL2, M2_W, tx, ty, tx, yh)
                self.seg(cell, L_METAL2, M2_W, tx, yh, xs, yh)
                self.via_pad(cell, L_VIA2, xs, yh)
                self.rect(cell, L_METAL2, xs, yh, PAD, PAD)
                mine += cand
                lane_bot = min(lane_bot, yh)
                self.bl_terms.setdefault(net, []).append((tx, ty))
            # the lane's ends sit VIA_ENC past the Via2s on them (V2.c1 endcap)
            self.box(cell, L_METAL3, snap(xs - M3_W / 2), snap(lane_bot - VIA_PAD / 2), snap(xs + M3_W / 2), snap(BL_VIA_Y + VIA_PAD / 2))
            placed[net] = placed[net] + mine
        self.bl_stripe_x = {n: v[0] for n, v in sl.items()}

    def m1_via1_stripe(self, cell: kdb.Cell, xs: float) -> None:
        """Via1/Via2 stack just below the bottom of a Metal1 stripe (the stripe
        itself is not altered; the pad abuts its bottom end)."""
        # the pad is VIA_PAD wide and reaches VIA_ENC below the Via1 (V1.c1 endcap on both axes)
        pad_bot = BL_VIA_Y - V1 / 2 - VIA_ENC
        self.box(cell, bc.L_METAL1, snap(xs - VIA_PAD / 2), snap(pad_bot), snap(xs + VIA_PAD / 2), 0.0)
        self.via_pad(cell, L_VIA1, xs, BL_VIA_Y)
        self.rect(cell, L_METAL2, xs, BL_VIA_Y, PAD, PAD)
        self.via_pad(cell, L_VIA2, xs, BL_VIA_Y)

    def wl_y(self, r: int) -> float:
        """y centre of wordline r's GatPoly row (odd rows are Y-mirrored)."""
        yc = 0.5 * (bc.Y_WL[0] + bc.Y_WL[1])
        return snap(r * bc.H_CELL + yc if r % 2 == 0 else (r + 1) * bc.H_CELL - yc)

    def route_wordlines(self, top: kdb.Cell) -> None:
        """Wordline r: poly pad at the array's left edge -> Cont -> Metal1 -> Via1 ->
        Metal2/Via2 -> Metal3 (y = wl_y) -> Metal2 lane (private x) -> Metal3 track
        (private y above the decoder terminal) -> Via1 on the wl_driver output."""
        rd = self.place_of[TOP]["row_decoder"]
        x_e = rd[0] * DBU + self.cells["row_decoder"].bbox().right * DBU
        self.wl_terms: dict[int, tuple[float, float]] = {}
        for r in range(ROWS):
            t = self.terminal("row_decoder", f"WL[{r}]")
            assert t is not None, r
            self.wl_terms[r] = (snap(t[0] + rd[0] * DBU), snap(t[1] + rd[1] * DBU))
        # private Metal3 track per net, stacked above its terminal row
        rows: dict[float, list[int]] = {}
        for r, (_, ty) in self.wl_terms.items():
            rows.setdefault(round(ty, 2), []).append(r)
        track: dict[int, float] = {}
        ys_sorted = sorted(rows)
        for i, ty in enumerate(ys_sorted):
            nets = sorted(rows[ty], key=lambda r: -self.wl_terms[r][0])
            for k, r in enumerate(nets):
                track[r] = snap(self.wl_terms[r][1] + TRACK_OFFSET + k * TRACK_PITCH)
            if i + 1 < len(ys_sorted):  # the next row's Metal2 landing pad must stay clear
                assert track[nets[-1]] + VIA_PAD / 2 + M2_SPACE <= ys_sorted[i + 1] - VIA_PAD / 2, ty
        # lane order: a before b when a's decoder track is within Metal3 spacing of
        # b's array-side run (so a's run ends before b's starts)
        pitch = M3_W + M3_SPACE
        before = {r: set() for r in range(ROWS)}
        for a in range(ROWS):
            for b in range(ROWS):
                if a != b and abs(track[a] - self.wl_y(b)) < pitch - 1e-6:
                    before[b].add(a)
        order: list[int] = []
        done: set[int] = set()
        while len(order) < ROWS:
            ready = [r for r in range(ROWS) if r not in done and before[r] <= done]
            assert ready, "cyclic wordline lane constraints"
            order.append(ready[0])
            done.add(ready[0])
        lane = {r: snap(x_e + LANE_MARGIN + i * LANE_PITCH) for i, r in enumerate(order)}
        assert max(lane.values()) + M2_W / 2 + M2_SPACE <= WL_PAD_X - M2_W / 2, "lanes overrun the array pad column"
        # periphery tie pads (Metal2, issue #92) the terminal stub must keep M2.b clear of
        tie_pads = [kdb.DBox(t["x"] - PAD / 2, t["y"] - PAD / 2, t["x"] + PAD / 2, t["y"] + PAD / 2)
                    for t in self.ties(top)]
        for r in range(ROWS):
            tx, ty = self.wl_terms[r]
            ya, yt, xl = self.wl_y(r), track[r], lane[r]
            self.m1_via1(top, tx, ty)
            # stub up to the private track; if a tie pad sits beside it, jog right (toward the track) first
            for jog in [WL_STUB_DX, 0.0] + [round(0.2 * i, 3) for i in range(2, 16)]:
                sx = snap(tx + jog)
                parts = [kdb.DBox(sx - M2_W / 2, ty - M2_W / 2, sx + M2_W / 2, yt + M2_W / 2)]
                if jog:
                    parts.append(kdb.DBox(tx - M2_W / 2, ty - M2_W / 2, sx + M2_W / 2, ty + M2_W / 2))
                grown = [pt.enlarged(M2_SPACE, M2_SPACE) for pt in parts]
                if not any(gr.overlaps(tp) for gr in grown for tp in tie_pads):
                    break
            else:
                raise AssertionError(f"no tie-clear Metal2 stub for wordline {r}")
            assert jog == WL_STUB_DX, (r, jog)  # ``wl_reserve`` kept this stub's room clear in the decoder cells
            if jog:
                self.seg(top, L_METAL2, M2_W, tx, ty, sx, ty)
            self.seg(top, L_METAL2, M2_W, sx, ty, sx, yt)
            self.via_pad(top, L_VIA2, sx, yt)
            self.seg(top, L_METAL3, M3_W, sx, yt, xl, yt)
            if abs(yt - ya) < V2 + V2_SPACE - 1e-6:
                # the track is less than a Via2 pitch from the wordline's y: the lane's two Via2 would be V2.b apart,
                # so the two Metal3 runs are joined by Metal3 at the lane's x instead
                self.seg(top, L_METAL3, M3_W, xl, yt, xl, ya)
            else:
                self.via_pad(top, L_VIA2, xl, yt)
            # the private lane runs VIA_ENC past the Via2s at both its ends (V2.c1 endcap; the lanes are M2_W wide,
            # so the pad cannot grow sideways)
            self.box(top, L_METAL2, snap(xl - M2_W / 2), snap(ya - VIA_ENC), snap(xl + M2_W / 2), snap(yt + VIA_PAD / 2))
            self.via_pad(top, L_VIA2, xl, ya)
            self.seg(top, L_METAL3, M3_W, xl, ya, WL_PAD_X, ya)
            self.via_pad(top, L_VIA2, WL_PAD_X, ya)
            # the contact column: Cont on M1_PAD, Via1, a M2_W-wide Metal2 bar (M2.d) carrying the Via2
            self.rect(top, bc.L_METAL1, WL_PAD_X, ya, M1_PAD, M1_PAD)
            self.via_pad(top, L_VIA1, WL_PAD_X, ya)
            self.rect(top, L_METAL2, WL_PAD_X, ya, M2_W, WL_PAD_LEN)
            # Cont on a GatPoly landing pad, joined to the row's left end
            self.rect(top, bc.L_GATPOLY, WL_PAD_X, ya, bc.POLY_PAD, bc.POLY_PAD)
            self.box(top, bc.L_GATPOLY, snap(WL_PAD_X + bc.POLY_PAD / 2), snap(ya - 0.08), 0.0, snap(ya + 0.08))
            self.rect(top, bc.L_CONT, WL_PAD_X, ya, bc.CO, bc.CO)
        self.wl_lane = lane
        self.wl_track = track

    # ---- array ------------------------------------------------------------
    def bitcell(self) -> kdb.Cell:
        if "bitcell" not in self.cells:
            c = self.layout.create_cell("bitcell")
            bc.draw(self.layout, c, with_labels=False)
            self.cells["bitcell"] = c
        return self.cells["bitcell"]

    def bl_pair(self) -> kdb.Cell:
        """One bit-line pair: 128 bitcells, odd rows mirrored in Y."""
        if "bl_pair" in self.cells:
            return self.cells["bl_pair"]
        cell = self.layout.create_cell("bl_pair")
        self.cells["bl_pair"] = cell
        leaf = self.bitcell()
        w, h = dbu(bc.W_CELL), dbu(bc.H_CELL)
        for r in range(ROWS):
            if r % 2:
                self.place(cell, leaf, 0, (r + 1) * h, kdb.Trans.M0)
            else:
                self.place(cell, leaf, 0, r * h)
            # wordline label at the left end of the poly row
            self.text(cell, bc.L_GATPOLY_LBL, f"WL[{r}]", 0.5 * (bc.X["g_wl_l"][0] + bc.X["g_wl_l"][1]), (r + 0.5) * bc.H_CELL)
        # supply taps at every row seam: mirror abutment merges the risers there (even seams VSS,
        # odd seams VDD). Metal1 pad on the riser, Via1, and a Metal2 strap across the column.
        xcp, hp = bc.xc("pad_c"), VIA_PAD / 2
        for k in range(ROWS + 1):
            ys = k * bc.H_CELL
            self.box(cell, bc.L_METAL1, xcp - hp, ys - hp, xcp + hp, ys + hp)
            self.box(cell, L_VIA1, xcp - VIA / 2, ys - VIA / 2, xcp + VIA / 2, ys + VIA / 2)
            if k == 0:
                # the bottom seam sits on the bit-line Via1/Via2 stacks below the array: a full-width
                # strap would short every bit line, so it is a pad and the rails leave on Metal4
                self.box(cell, L_METAL2, xcp - PAD / 2, ys - PAD / 2, xcp + PAD / 2, ys + PAD / 2)
            else:
                self.box(cell, L_METAL2, 0.0, ys - hp, bc.W_CELL, ys + hp)
        return cell

    def bit_slice(self) -> kdb.Cell:
        """Two bl_pairs over their column path (precharge x2, mux, SA, write driver)."""
        if "bit_slice" in self.cells:
            return self.cells["bit_slice"]
        cell = self.layout.create_cell("bit_slice")
        self.cells["bit_slice"] = cell
        w = dbu(bc.W_CELL)
        pair = self.bl_pair()
        arr_h = dbu(ROWS * bc.H_CELL)
        for inst in self.nl["bit_slice"].insts:
            if inst.ref == "bl_pair":
                col = int(inst.name[-1])
                if col % 2:
                    self.place(cell, pair, (col + 1) * w, 0, kdb.Trans.M90)
                else:
                    self.place(cell, pair, col * w, 0)
        y = -dbu(2.0)
        self.colpath_top = y
        self.place_of["bit_slice"] = {}
        for inst in self.nl["bit_slice"].insts:
            if inst.ref in ("bl_pair",) or inst.ref in ("sg13_lv_nmos", "sg13_lv_pmos"):
                continue
            ch = self.build(inst.ref)
            bb = ch.bbox()
            dx = dbu(SLICE_MARGIN) - bb.left
            dy = y - bb.top
            assert dx % GRID == 0 and dy % GRID == 0
            self.place(cell, ch, dx, dy)
            self.place_of["bit_slice"][inst.name] = (dx, dy)
            y = y - bb.height() - dbu(PACK_GAP)
        self.colpath_bottom = y + dbu(PACK_GAP)
        assert arr_h > 0
        self.route_bitlines(cell)
        # the column-path cells route around the jogs (a cell is shared by the slice's instances of it)
        jogs = [kdb.Region(cell.shapes(self.li(lp))) for lp in (L_METAL2, L_METAL3)]  # Metal2 jogs, Metal3 lanes
        for ref in COLPATH_CELLS:
            extra = []
            for inst in self.nl["bit_slice"].insts:
                off = self.place_of["bit_slice"].get(inst.name)
                if inst.ref == ref and off is not None:
                    cb = self.cells[ref].bbox().moved(off[0], off[1]).enlarged(dbu(1.0), dbu(1.0))
                    for layer, rg in enumerate(jogs):
                        for poly in (rg & kdb.Region(cb)).each():
                            extra.append((layer, poly.bbox().moved(-off[0], -off[1])))
            self.route_leaf(ref, self.cells[ref], extra, phase="wires")
        return cell

    # ---- macro ------------------------------------------------------------
    def macro(self) -> kdb.Cell:
        top = self.layout.create_cell(TOP)
        self.cells[TOP] = top
        ports = self.nl[TOP].ports
        sl_w = 2 * dbu(bc.W_CELL)
        bs = self.bit_slice()
        self.place_of[TOP] = {}
        inst_by_ref = {i.ref: i.name for i in self.nl[TOP].insts if not i.name.startswith("XS[")}
        for inst in self.nl[TOP].insts:
            m = re.fullmatch(r"XS\[(\d+)\]", inst.name)
            if m:
                dx = int(m.group(1)) * sl_w
                self.place(top, bs, dx, 0)
                self.place_of[TOP][inst.name] = (dx, 0)
        col_bottom = bs.bbox().bottom
        arr_w = SLICES * sl_w

        # left block: address latch, control, row decoder, right-aligned to the array
        by = 0
        right = -dbu(WL_FANOUT_GAP)
        regions: list[kdb.Box] = []
        for ref in ("addr_latch", "control", "row_decoder"):
            ch = self.build(ref)
            bb = ch.bbox()
            dx = right - (dbu(DECODER_CLEAR) if ref != "row_decoder" else 0) - bb.right
            dy = by - bb.bottom
            assert dx % GRID == 0 and dy % GRID == 0
            self.place(top, ch, dx, dy)
            regions.append(bb.moved(dx, dy))
            self.place_of[TOP][ref] = (dx, dy)
            self.place_of[TOP][inst_by_ref[ref]] = (dx, dy)
            by += bb.height() + dbu(BLOCK_GAP)

        # bottom block: data latch and output latch under the column path
        y = col_bottom - dbu(BLOCK_GAP)
        for ref in ("data_latch", "out_latch"):
            ch = self.build(ref)
            bb = ch.bbox()
            dx = 0 - bb.left
            dy = y - bb.top
            assert dx % GRID == 0 and dy % GRID == 0
            self.place(top, ch, dx, dy)
            regions.append(bb.moved(dx, dy))
            self.place_of[TOP][ref] = (dx, dy)
            self.place_of[TOP][inst_by_ref[ref]] = (dx, dy)
            y -= bb.height() + dbu(BLOCK_GAP)
        regions.append(kdb.Box(0, bs.bbox().bottom, arr_w, self.colpath_top))  # the 32 column paths

        # column labels (unique per column) and the supplies, at macro level
        for c in range(COLS):
            fx = (lambda x, c=c: (c + 1) * bc.W_CELL - x if c % 2 else c * bc.W_CELL + x)
            self.text(top, bc.L_METAL1_LBL, f"BL{c}", fx(bc.xc("pad_bl")), 0.5 * bc.H_CELL)
            self.text(top, bc.L_METAL1_LBL, f"BLB{c}", fx(bc.xc("pad_blb")), 0.5 * bc.H_CELL)
        self.text(top, bc.L_METAL1_LBL, "VSS", bc.xc("pad_c"), 0.5 * (bc.Y_PTIE[1] + bc.Y_N[0]))
        self.text(top, bc.L_METAL1_LBL, "VDD", bc.xc("pad_c"), 0.5 * (bc.Y_P[1] + bc.Y_NTIE[0]))

        self.route_wordlines(top)

        # pins on the content bounding box
        bb = top.bbox()
        pins = self.pins(top, bb, ports, arr_w)
        self.pin_list = pins
        before = top.bbox()
        self.pre_rail_bb = before
        self.rails(top, regions, arr_w)
        # The supply ports are the Metal5 trunks (issue #391): the Metal2 supply squares ``pins``
        # draws are not on the rails (#108), and a parent power grid cannot reach them from above.
        for p in pins:
            if p["name"] in self.trunks:
                t = self.trunks[p["name"]]
                p.update(x=t["x"], y=t["label_y"], layer=L_METAL5_LBL, metal_layer=L_METAL5,
                         width_um=TRUNK_W, height_um=t["height"])
        after = top.bbox()
        assert (after.left, after.bottom, after.top) == (before.left, before.bottom, before.top), \
            "rails may extend the macro to the right only (pins sit on the left and bottom edges)"
        top.shapes(self.li(bc.L_PRBOUNDARY)).insert(top.bbox())
        return top

    # ---- supply rails (issues #92, #231) ------------------------------------
    def ties(self, top: kdb.Cell) -> list[dict]:
        """Centre of every periphery tie (Metal1/Via1/Metal2 pad) under ``top``, by netlist bulk net."""
        found: list[dict] = []
        dev = {c.cell_index(): ("VDD" if "pmos" in c.name else "VSS", pts["B"]) for c, pts in self.devs.values()}
        skip = {self.cells[k].cell_index() for k in ("bitcell", "bl_pair") if k in self.cells}

        def walk(cell: kdb.Cell, t: kdb.Trans) -> None:
            for inst in cell.each_inst():
                ci = inst.cell_index
                if ci in skip:
                    continue
                tt = t * inst.trans
                if ci in dev:
                    net, (px, py) = dev[ci]
                    p = tt * kdb.Point(dbu(px), dbu(py))
                    found.append({"net": net, "x": round(p.x * DBU, 3), "y": round(p.y * DBU, 3)})
                else:
                    walk(self.layout.cell(ci), tt)

        walk(top, kdb.Trans())
        return found

    def supply_ds(self, top_name: str = TOP) -> list[dict]:
        """Placed periphery D/S terminals whose resolved flat net in ``self.nl`` is ``VDD`` or ``VSS`` (issue #231).

        Walks every placed instance path (including repeated subcircuits) and uses the resolved flat net at each D and S
        terminal rather than device polarity. Also records each device's body-tie coordinate and resolved bulk net so
        ``rails`` can join to that tie on Metal1 only when both share the same supply net.
        """
        flat = flat_nets(self.nl, top=top_name)
        term_supply: dict[tuple[str, str, str], str] = {}
        for entry in flat.values():
            supplies = {a.rsplit("/", 1)[-1] for a in entry["aliases"]} & set(SUPPLY_NETS)
            assert len(supplies) <= 1, f"netlist shorts supplies together: {entry['aliases'][:4]}"
            if supplies:
                snet = next(iter(supplies))
                for t in entry["terminals"]:
                    term_supply[t] = snet

        out: list[dict] = []

        def walk(sub: str, path: tuple[str, ...], ox: int, oy: int) -> None:
            for inst in self.nl[sub].insts:
                if inst.ref in ("bitcell", "bl_pair"):
                    continue
                if inst.ref in DEVICE_REFS:
                    pts = self.dev_pts[sub][inst.name]
                    p_str = "/".join(path)
                    b_net = term_supply.get((p_str, inst.name, "B"))
                    bx = round(pts["B"][0] + ox * DBU, 3)
                    by = round(pts["B"][1] + oy * DBU, 3)
                    for term in ("D", "S"):
                        snet = term_supply.get((p_str, inst.name, term))
                        if snet in SUPPLY_NETS:
                            out.append({
                                "net": snet,
                                "path": p_str,
                                "device": inst.name,
                                "term": term,
                                "x": round(pts[term][0] + ox * DBU, 3),
                                "y": round(pts[term][1] + oy * DBU, 3),
                                "bx": bx,
                                "by": by,
                                "b_net": b_net,
                            })
                else:
                    dx, dy = self.place_of[sub][inst.name]
                    walk(inst.ref, path + (inst.name,), ox + dx, oy + dy)

        walk(top_name, (), 0, 0)
        return out

    def signal_boxes(self, top: kdb.Cell, lp, skip: list[kdb.DBox]) -> list[kdb.DBox]:
        """Flat boxes of a routing layer already in ``top``, minus the supply pads in ``skip`` (centre match)."""
        out: list[kdb.DBox] = []
        it = top.begin_shapes_rec(self.layout.layer(*lp))
        skipc = {(round(b.center().x, 3), round(b.center().y, 3)) for b in skip}
        while not it.at_end():
            ib = it.shape().bbox().transformed(it.trans())
            b = kdb.DBox(ib.left * DBU, ib.bottom * DBU, ib.right * DBU, ib.top * DBU)
            if (round(b.center().x, 3), round(b.center().y, 3)) not in skipc:
                out.append(b)
            it.next()
        return out

    def rails(self, top: kdb.Cell, regions: list[kdb.Box], arr_w: int, top_name: str = TOP) -> None:
        """Supply rails. Metal4 lanes run in free tracks, Metal5 trunks sit right of the array; nothing but
        Metal4 crosses the wordline fan-out gap, whose Metal2/Metal3 lanes and tracks belong to the signals."""
        rc = self.layout.create_cell("rails")
        top.insert(kdb.CellInstArray(rc.cell_index(), kdb.Trans()))
        self.rails_top = top
        hp = PAD / 2  # a stack pad; a strap of width VIA_PAD ends hp above its via's centre (endcap)
        arr_um = arr_w * DBU
        trunk_x = {"VSS": round(arr_um + TRUNK_OFFSET, 3), "VDD": round(arr_um + TRUNK_OFFSET + TRUNK_PITCH, 3)}
        self.trunk_x = trunk_x
        self.trunks: dict[str, dict] = {}

        def via(lp_lo, lp_via, lp_hi, x: float, y: float) -> None:
            """A via with a PAD on each of its metals (M2.d .. M5.d: the pad may be the layer's only shape)."""
            self.box(rc, lp_via, x - VIA / 2, y - VIA / 2, x + VIA / 2, y + VIA / 2)
            for lp in (lp_lo, lp_hi):
                if lp is not None:
                    self.box(rc, lp, x - hp, y - hp, x + hp, y + hp)

        # array straps: the Metal2 strap of each row seam continues right of the array to its trunk
        # (even seams VSS, odd seams VDD)
        seam_pads: dict[str, list[float]] = {"VDD": [], "VSS": []}
        if "bitcell" in self.cells:
            for k in range(ROWS + 1):
                net = "VSS" if k % 2 == 0 else "VDD"
                y = round(k * bc.H_CELL, 3)
                tx = trunk_x[net]
                if k == 0:  # Via2/Metal3/Via3 on each column's pad, a Metal4 strap along the seam to the trunk
                    xs0 = [(c + 1) * bc.W_CELL - bc.xc("pad_c") if c % 2 else c * bc.W_CELL + bc.xc("pad_c")
                           for c in range(COLS)]
                    for xc0 in xs0:
                        via(None, L_VIA2, L_METAL3, xc0, y)
                        via(None, L_VIA3, L_METAL4, xc0, y)
                    self.box(rc, L_METAL4, min(xs0) - LANE_W / 2, y - LANE_W / 2, tx + hp, y + LANE_W / 2)
                else:
                    self.box(rc, L_METAL2, arr_um, y - VIA_PAD / 2, tx + VIA_PAD / 2, y + VIA_PAD / 2)
                    via(None, L_VIA2, L_METAL3, tx, y)
                    via(None, L_VIA3, L_METAL4, tx, y)
                self.box(rc, L_VIA4, tx - VIA / 2, y - VIA / 2, tx + VIA / 2, y + VIA / 2)
                seam_pads[net].append(y)

        ties = self.ties(top)
        tie_pads = [kdb.DBox(t["x"] - hp, t["y"] - hp, t["x"] + hp, t["y"] + hp) for t in ties]
        # Metal2 / Metal3 obstacles in a spatial hash: [(net-or-None, DBox)]. Signals are net None.
        obs = Obstacles()

        for ob in self.signal_boxes(top, L_METAL2, tie_pads):
            obs.add(None, ob)
        for ob in self.signal_boxes(top, L_METAL3, []):
            obs.add_m3(ob)
        for t, tp in zip(ties, tie_pads):
            obs.add(t["net"], tp)

        # Metal4 lanes: per region, per net (see lane_positions)
        lanes = lane_positions(regions, trunk_x, seam_pads)
        self.tie_wiring: list[dict] = []
        self.ds_wiring: list[dict] = []
        state = RailState(rc)

        def tie_candidates(net: str, ri: int, x: float, y: float):
            """(ly, xs, dx) candidates for a tie's stub: its net's lanes nearest-first (eight), the sideways offset
            nearest-first on a 0.2 um grid within +-6 um; the guards shared by the Metal2 and Metal3 paths (the lane
            pad stays inside the macro; the Via2 keeps V2.b / M3.b to the other Via2s on the same lane) applied once."""
            for ly in sorted(lanes[(ri, net)], key=lambda ly: abs(ly - y))[:8]:
                for dx in sorted([round(0.2 * i, 3) for i in range(-30, 31)], key=abs):
                    xs = round(x + dx, 3)
                    if xs - hp < self.pre_rail_bb.left * DBU:  # the lane's PAD stays inside the macro
                        continue  # the lane pad stays inside the macro (rails extend it to the right only)
                    # Via2 (and its Metal3 pad) keep V2.b / M3.b to the other Via2 on the same lane
                    if any(0 < abs(xs - ox) < PAD + M3_SPACE for ox in state.via2_at.get((ri, net, ly), ())):
                        continue
                    yield ly, xs, dx

        def connect_pad_to_lane(net: str, x: float, y: float, ri: int, wiring_out: list[dict]) -> bool:
            """Connect a Metal2 supply pad at ``(x, y)`` in region ``ri`` to a Metal4 lane of ``net``."""
            chosen = None
            hw = STUB_W / 2
            he = VIA_PAD / 2  # a stub end reaches this far past its via's centre
            for ly, xs, dx in tie_candidates(net, ri, x, y):
                lo, hi = min(y, ly), max(y, ly)
                # a stub beside its own pad must clear it by M2.b (otherwise the joint is a notch or a sliver)
                if dx and abs(dx) < hp + M2_SPACE + STUB_W / 2 + 0.01:
                    continue
                if not obs.clear3(kdb.DBox(xs - hp, ly - hp, xs + hp, ly + hp)):
                    continue
                # vertical first (up/down from the pad, then along the lane's height), else sideways first
                for variant in (0, 1):
                    if variant == 0:  # horizontal at the tie's height, vertical at xs
                        parts = [kdb.DBox(xs - hw, lo - he, xs + hw, hi + he)]
                        if dx:
                            parts.append(kdb.DBox(min(x, xs) - he, y - hw, max(x, xs) + he, y + hw))
                    else:  # vertical at the tie's x, horizontal at the lane height
                        if not dx or abs(ly - y) < hp + M2_SPACE + STUB_W / 2 + 0.01:
                            continue
                        parts = [kdb.DBox(x - hw, lo - he, x + hw, hi + he),
                                 kdb.DBox(min(x, xs) - he, ly - hw, max(x, xs) + he, ly + hw)]
                    if any(in_wl_gap(pt.left, pt.right) for pt in parts + [kdb.DBox(xs - hp, ly - hp, xs + hp, ly + hp)]):
                        continue  # nothing below Metal4 in the wordline gap
                    if all(obs.clear(net, pt) for pt in parts):
                        chosen = (ly, xs, parts)
                        break
                if chosen:
                    break
            if chosen is None:
                # the Metal2 around the pad is taken by cell routing (issue #104): leave on Metal3 instead, from a
                # Via2 on the Metal2 pad to a Via3 on the lane
                chosen3 = None
                for ly, xs, dx in tie_candidates(net, ri, x, y):
                    lo, hi = min(y, ly), max(y, ly)
                    if dx and (abs(dx) < hp + M3_SPACE + STUB_W / 2 + 0.01 or abs(ly - y) < hp + M3_SPACE + STUB_W / 2 + 0.01):
                        continue  # a sideways run keeps M3.b to its own pads (otherwise a sliver between them)
                    parts = [kdb.DBox(x - hp, y - hp, x + hp, y + hp), kdb.DBox(xs - hw, lo - hw, xs + hw, hi + hw),
                             kdb.DBox(xs - hp, ly - hp, xs + hp, ly + hp)]
                    if dx:
                        parts.append(kdb.DBox(min(x, xs) - hw, y - hw, max(x, xs) + hw, y + hw))
                    if any(in_wl_gap(pt.left, pt.right) for pt in parts):
                        continue  # nothing below Metal4 in the wordline gap
                    if all(obs.clear3(pt) for pt in parts):
                        chosen3 = (ly, xs, parts)
                        break
                if chosen3:
                    ly, xs, parts = chosen3
                    for pt in parts:
                        self.box(rc, L_METAL3, pt.left, pt.bottom, pt.right, pt.top)
                        obs.add_m3(pt)
                    via(None, L_VIA2, L_METAL3, x, y)
                    via(None, L_VIA3, L_METAL4, xs, ly)
                    state.via2_at.setdefault((ri, net, ly), []).append(xs)
                    state.used.setdefault((ri, net), set()).add(ly)
                    wiring_out.append({"net": net, "x": x, "y": y, "lane_y": ly, "lane_x": xs, "region": ri,
                                       "stub": "Metal3"})
                    return True
                return self.tie_maze(net, x, y, ri, rb_x=(regions[ri].left * DBU, regions[ri].right * DBU),
                                     lanes=lanes[(ri, net)], obs=obs, state=state, wiring_out=wiring_out)
            ly, xs, parts = chosen
            for pt in parts:
                self.box(rc, L_METAL2, pt.left, pt.bottom, pt.right, pt.top)
                obs.add(net, pt)
            via(None, L_VIA2, L_METAL3, xs, ly)
            via(None, L_VIA3, L_METAL4, xs, ly)
            pad3 = kdb.DBox(xs - hp, ly - hp, xs + hp, ly + hp)
            obs.add_m3(pad3)  # the stub's checks above were against the signal Metal3; keep the PAD for what follows
            obs.add_m3(pad3)
            state.via2_at.setdefault((ri, net, ly), []).append(xs)
            state.used.setdefault((ri, net), set()).add(ly)
            wiring_out.append({"net": net, "x": x, "y": y, "lane_y": ly, "lane_x": xs, "region": ri,
                               "stub": "Metal2"})
            return True

        for t in ties:
            net, x, y = t["net"], t["x"], t["y"]
            ri = next((i for i, rb in enumerate(regions) if rb.contains(kdb.Point(dbu(x), dbu(y)))), None)
            assert ri is not None, (net, x, y, [str(r) for r in regions])
            if not connect_pad_to_lane(net, x, y, ri, self.tie_wiring):
                raise AssertionError(
                    f"no clear Metal2 stub for {net} tie at ({x}, {y}); "
                    f"lanes {sorted(lanes[(ri, net)], key=lambda ly: abs(ly - y))[:8]}, region {ri}"
                )

        # Periphery supply D/S pads (issue #231): join to the device's own routed tie on Metal1 when both share the
        # same resolved supply net and Metal1 is clear; otherwise land on Via1/Metal2 and connect to a lane of the
        # assigned supply.
        lm1 = self.li(bc.L_METAL1)
        lv1 = self.li(L_VIA1)
        hw1 = dbu(bc.M1_W / 2)
        m1_margin = dbu(M1_SPACE) + 10
        v1_margin = dbu(VIA / 2 + V1_SPACE) + 5
        pb = self.pre_rail_bb
        same_m1_drawn: dict[str, list[kdb.Box]] = {"VDD": [], "VSS": []}

        def m1_at(cx: float, cy: float) -> set[kdb.Box]:
            px, py = dbu(cx), dbu(cy)
            q = kdb.Box(px - 5, py - 5, px + 5, py + 5)
            found_boxes: set[kdb.Box] = set()
            it = top.begin_shapes_rec_overlapping(lm1, q)
            while not it.at_end():
                found_boxes.add(it.shape().bbox().transformed(it.trans()))
                it.next()
            return found_boxes

        def m1_parts_clear(net: str, parts: list[kdb.Box], allow: set[kdb.Box]) -> bool:
            if any(in_wl_gap(pt.left * DBU, pt.right * DBU) for pt in parts):
                return False
            if any(pt.left < pb.left or pt.bottom < pb.bottom or pt.top > pb.top for pt in parts):
                return False
            ub = parts[0]
            for pt in parts[1:]:
                ub += pt
            it = top.begin_shapes_rec_touching(lm1, ub.enlarged(m1_margin, m1_margin))
            same_touching: list[kdb.Box] = []
            while not it.at_end():
                ob = it.shape().bbox().transformed(it.trans())
                if ob in allow:
                    it.next()
                    continue
                if ob in same_m1_drawn[net] and any(pt.touches(ob) for pt in parts):
                    same_touching.append(ob)
                    it.next()
                    continue
                if any(pt.enlarged(m1_margin, m1_margin).overlaps(ob) for pt in parts):
                    return False
                it.next()
            loc = kdb.Region()
            for bx in list(parts) + list(allow) + same_touching:
                loc.insert(bx)
            loc.merge()
            if loc.count() != 1:
                return False
            return loc.width_check(dbu(M1_MIN_W)).is_empty() and loc.notch_check(dbu(M1_SPACE)).is_empty()

        for d in self.supply_ds(top_name):
            net, x, y = d["net"], d["x"], d["y"]
            ri = next((i for i, rb in enumerate(regions) if rb.contains(kdb.Point(dbu(x), dbu(y)))), None)
            assert ri is not None, (net, x, y, d)
            src_boxes = m1_at(x, y)
            assert src_boxes, ("missing Metal1 D/S pad", d)

            routed_m1 = False
            if d["b_net"] == net:
                bx, by = d["bx"], d["by"]
                dst_boxes = m1_at(bx, by)
                allow = src_boxes | dst_boxes
                candidates_m1: list[list[kdb.Box]] = []
                if abs(y - by) < 1e-6:
                    candidates_m1.append([kdb.Box(min(dbu(x), dbu(bx)), dbu(y) - hw1, max(dbu(x), dbu(bx)), dbu(y) + hw1)])
                for dy in (-0.55, 0.55, -0.65, 0.65, -0.75, 0.75, -0.85, 0.85):
                    yj = snap(y + dy)
                    candidates_m1.append([
                        kdb.Box(dbu(x) - hw1, min(dbu(y), dbu(yj)) - hw1, dbu(x) + hw1, max(dbu(y), dbu(yj)) + hw1),
                        kdb.Box(min(dbu(x), dbu(bx)) - hw1, dbu(yj) - hw1, max(dbu(x), dbu(bx)) + hw1, dbu(yj) + hw1),
                        kdb.Box(dbu(bx) - hw1, min(dbu(by), dbu(yj)) - hw1, dbu(bx) + hw1, max(dbu(by), dbu(yj)) + hw1),
                    ])
                for m1_parts in candidates_m1:
                    if m1_parts_clear(net, m1_parts, allow):
                        for pt in m1_parts:
                            rc.shapes(lm1).insert(pt)
                            same_m1_drawn[net].append(pt)
                        self.ds_wiring.append({
                            "net": net,
                            "path": d["path"],
                            "device": d["device"],
                            "term": d["term"],
                            "x": x,
                            "y": y,
                            "tie_x": bx,
                            "tie_y": by,
                            "region": ri,
                            "stub": "Metal1_tie",
                        })
                        routed_m1 = True
                        break
            if routed_m1:
                continue

            # Fallback when the device's bulk tie is on the opposite rail or Metal1 to it is obstructed:
            # place a clear Metal1/Via1/Metal2 landing from (x, y) and connect it to a Metal4 lane of ``net``.
            offsets = [(0.0, 0.0)] + [
                (round(0.25 * ix, 3), round(0.25 * iy, 3))
                for dist in range(1, 9)
                for ix in range(-dist, dist + 1)
                for iy in range(-dist, dist + 1)
                if max(abs(ix), abs(iy)) == dist
            ]
            landed = False
            for dx1, dy1 in offsets:
                lx, ly1 = snap(x + dx1), snap(y + dy1)
                pad2 = kdb.DBox(lx - hp, ly1 - hp, lx + hp, ly1 + hp)
                if in_wl_gap(pad2.left, pad2.right) or pad2.left < pb.left * DBU or not obs.clear(net, pad2):
                    continue
                v1_q = kdb.Box(dbu(lx) - v1_margin, dbu(ly1) - v1_margin, dbu(lx) + v1_margin, dbu(ly1) + v1_margin)
                if not top.begin_shapes_rec_overlapping(lv1, v1_q).at_end():
                    continue
                hm = dbu(M1_PAD / 2)
                pad1 = kdb.Box(dbu(lx) - hm, dbu(ly1) - hm, dbu(lx) + hm, dbu(ly1) + hm)
                m1_parts = [pad1]
                if dx1:
                    m1_parts.append(kdb.Box(min(dbu(x), dbu(lx)) - hw1, dbu(y) - hw1, max(dbu(x), dbu(lx)) + hw1, dbu(y) + hw1))
                if dy1:
                    m1_parts.append(kdb.Box(dbu(lx) - hw1, min(dbu(y), dbu(ly1)) - hw1, dbu(lx) + hw1, max(dbu(y), dbu(ly1)) + hw1))
                if not m1_parts_clear(net, m1_parts, src_boxes):
                    continue
                obs.add(net, pad2)
                lane_rec: list[dict] = []
                if not connect_pad_to_lane(net, lx, ly1, ri, lane_rec):
                    # remove tentative pad2 from obs if no lane route existed from this landing
                    for cell_key in Obstacles.cells_of(pad2):
                        obs.m2[cell_key].remove((net, pad2))
                    continue
                for pt in m1_parts:
                    rc.shapes(lm1).insert(pt)
                    same_m1_drawn[net].append(pt)
                self.box(rc, L_VIA1, lx - VIA / 2, ly1 - VIA / 2, lx + VIA / 2, ly1 + VIA / 2)
                self.box(rc, L_METAL2, lx - PAD / 2, ly1 - PAD / 2, lx + PAD / 2, ly1 + PAD / 2)
                self.ds_wiring.append({
                    "net": net,
                    "path": d["path"],
                    "device": d["device"],
                    "term": d["term"],
                    "x": x,
                    "y": y,
                    "land_x": lx,
                    "land_y": ly1,
                    "lane_y": lane_rec[0]["lane_y"],
                    "lane_x": lane_rec[0]["lane_x"],
                    "region": ri,
                    "stub": f"Via1+{lane_rec[0]['stub']}",
                })
                landed = True
                break
            if not landed:
                raise AssertionError(f"no clear supply landing/route for {net} D/S pad at ({x}, {y}): {d}")

        # lanes that serve at least one tie or fallback D/S pad run on Metal4 out to the trunk of their net
        for (ri, net), ys in sorted(state.used.items()):
            rb = regions[ri]
            tx = trunk_x[net]
            x0 = rb.left * DBU
            for ly in sorted(ys):
                self.box(rc, L_METAL4, x0, ly - LANE_W / 2, tx + hp, ly + LANE_W / 2)
                via(None, L_VIA4, L_METAL4, tx, ly)
        # Metal5 trunks span every lane and strap of their net
        for net in ("VDD", "VSS"):
            ys = list(seam_pads[net]) + [ly for (_, n), v in state.used.items() if n == net for ly in v]
            tx = trunk_x[net]
            self.box(rc, L_METAL5, tx - TRUNK_W / 2, min(ys) - hp, tx + TRUNK_W / 2, max(ys) + hp)
            self.text(rc, L_METAL5_LBL, net, tx, min(ys))
            self.trunks[net] = {"x": tx, "label_y": min(ys), "height": round(max(ys) - min(ys) + 2 * hp, 3)}

    def tie_maze(self, net: str, x: float, y: float, ri: int, rb_x: tuple[float, float], lanes: list[float],
                 obs: Obstacles, state: RailState, reach: int = 0, wiring_out: list[dict] | None = None) -> bool:
        """Last resort for a tie whose straight stubs are blocked (issue #104): maze-route it on Metal2/Metal3 from its
        Metal2 pad to a Via3 on one of its net's Metal4 lanes, around everything already drawn. The search window grows
        (``TIE_MAZE_REACH``) where the decoder's cell nets leave no way out of the first one (issue #105)."""
        rx, ry = TIE_MAZE_REACH[reach]
        target = self.tie_wiring if wiring_out is None else wiring_out

        def retry() -> bool:
            if reach + 1 == len(TIE_MAZE_REACH):
                return False
            return self.tie_maze(net, x, y, ri, rb_x, lanes, obs, state, reach + 1, wiring_out=target)

        pb = self.pre_rail_bb  # the rails may extend the macro to the right only
        win = kdb.DBox(max(x - rx, pb.left * DBU + 0.5), max(y - ry, pb.bottom * DBU + 0.5), x + rx, min(y + ry, pb.top * DBU - 0.5))
        mz = MazeRouter(dbu(win.left), dbu(win.bottom), dbu(win.right), dbu(win.top))
        seen: set[int] = set()
        for c in obs.cells_of(win):
            for it in obs.m2.get(c, ()):
                n, b = it
                if id(it) in seen or (n == net and abs(b.center().x - x) < 1e-3 and abs(b.center().y - y) < 1e-3):
                    continue
                seen.add(id(it))
                mz.block(0, b.left, b.bottom, b.right, b.top)
            for b in obs.m3.get(c, ()):
                if id(b) not in seen:
                    seen.add(id(b))
                    mz.block(1, b.left, b.bottom, b.right, b.top)
        for layer in (0, 1):  # nothing below Metal4 in the wordline gap: a wire edge may reach its boundary, not enter
            mz.block(layer, -WL_FANOUT_GAP + KEEP * DBU - M2_W / 2, win.bottom, 0.0, win.top)
        near = VIA_REACH  # a Via2 PAD of the path keeps M2.b / M3.b from every via already drawn in the window
        halo = dbu(PAD + M2_SPACE)
        it = kdb.RecursiveShapeIterator(self.layout, self.rails_top, self.li(L_VIA2),
                                        kdb.Box(dbu(win.left) - halo, dbu(win.bottom) - halo, dbu(win.right) + halo, dbu(win.top) + halo))
        while not it.at_end():
            c = it.shape().bbox().transformed(it.trans()).center()
            vi, vj = c.x // STEP, c.y // STEP
            mz.via_near.update((vi + a, vj + b) for a in range(-near, near + 2) for b in range(-near, near + 2))
            it.next()
        start = mz.node(x, y)
        mz.pad(0, start, 1)
        hp = PAD / 2
        goals = set()
        for ly in lanes:
            for i in range(mz.i0, mz.i1 + 1):
                gx, gy = i * STEP * DBU, round(ly / (STEP * DBU)) * STEP * DBU
                if abs(gy - ly) > 0.055 or gx < rb_x[0] + 0.3 or in_wl_gap(gx - hp, gx + hp):
                    continue
                if any(abs(gx - ox) < PAD + M3_SPACE for ox in state.via2_at.get((ri, net, ly), ())):
                    continue
                if mz.inside(i, round(ly / (STEP * DBU))) and obs.clear3(kdb.DBox(gx - hp, gy - hp, gx + hp, gy + hp)):
                    goals.add((1, i, round(ly / (STEP * DBU))))
        if not goals:
            return retry()
        path = mz.connect(1, {(0, *start)}, goals)
        if path is None:
            return retry()
        mz.commit(1, path)
        ly = min(lanes, key=lambda v: abs(v - path[-1][2] * STEP * DBU))
        # the Metal2 pad of the tie to the path start (lattice nodes are 0.05 apart, the pad is on the 0.005 grid)
        self.seg(state.rc, L_METAL2, M2_W, x, y, start[0] * STEP * DBU, start[1] * STEP * DBU)
        for sh in mz.shapes.get(1, []):
            if sh[0] == "wire":
                _, l, a, b = sh
                lp = L_METAL2 if l == 0 else L_METAL3
                self.seg(state.rc, lp, M2_W, a[0] * STEP * DBU, a[1] * STEP * DBU, b[0] * STEP * DBU, b[1] * STEP * DBU)
                bx = kdb.DBox(min(a[0], b[0]) * STEP * DBU - M2_W / 2, min(a[1], b[1]) * STEP * DBU - M2_W / 2,
                              max(a[0], b[0]) * STEP * DBU + M2_W / 2, max(a[1], b[1]) * STEP * DBU + M2_W / 2)
                if l == 0:
                    obs.add(net, bx)
                else:
                    obs.add_m3(bx)
            else:
                vx, vy = sh[1][0] * STEP * DBU, sh[1][1] * STEP * DBU
                self.via_pad(state.rc, L_VIA2, vx, vy)
                for lp in (L_METAL2, L_METAL3):
                    self.rect(state.rc, lp, vx, vy, PAD, PAD)
        gx, gy = path[-1][1] * STEP * DBU, path[-1][2] * STEP * DBU
        self.via_pad(state.rc, L_VIA3, gx, gy)
        self.rect(state.rc, L_METAL3, gx, gy, PAD, PAD)
        pad3 = kdb.DBox(gx - hp, gy - hp, gx + hp, gy + hp)
        obs.add_m3(pad3)
        state.via2_at.setdefault((ri, net, ly), []).append(round(gx, 3))
        state.used.setdefault((ri, net), set()).add(ly)
        target.append({"net": net, "x": x, "y": y, "lane_y": ly, "lane_x": round(gx, 3), "region": ri, "stub": "maze"})
        return True

    def pins(self, top: kdb.Cell, bb: kdb.Box, ports: list[str], arr_w: int) -> list[dict]:
        out: list[dict] = []
        sl_w = 2 * bc.W_CELL

        def add(name: str, x0: float, y0: float, direction: str, use: str) -> None:
            self.box(top, L_METAL2, x0, y0, x0 + PIN, y0 + PIN)
            self.text(top, L_METAL2_LBL, name, x0 + PIN / 2, y0 + PIN / 2)
            out.append({"name": name, "x": round(x0 + PIN / 2, 3), "y": round(y0 + PIN / 2, 3),
                        "direction": direction, "use": use})

        left, bottom = bb.left * DBU, bb.bottom * DBU
        # bottom edge: D[i], Q[i] either side of slice i's centre, M2.b outside the content so the
        # periphery's Metal2 (issues #92, #104) keeps its spacing to them
        for i in range(SLICES):
            xc = (i + 0.5) * sl_w
            add(f"D[{i}]", round(xc - 1.5, 3), round(bottom - PIN - M2_SPACE, 3), "INPUT", "SIGNAL")
            add(f"Q[{i}]", round(xc + 1.0, 3), round(bottom - PIN - M2_SPACE, 3), "OUTPUT", "SIGNAL")
        # left edge: control, address, supplies
        left_pins = [(f"A[{i}]", "INPUT", "SIGNAL") for i in range(7, -1, -1)]
        left_pins += [("CEN", "INPUT", "SIGNAL"), ("CLK", "INPUT", "CLOCK"), ("GWEN", "INPUT", "SIGNAL"),
                      ("WEN", "INPUT", "SIGNAL"), ("VDD", "INOUT", "POWER"), ("VSS", "INOUT", "GROUND")]
        for k, (name, d, u) in enumerate(left_pins):
            add(name, left, round(bottom + PIN_PITCH * (k + 1), 3), d, u)
        assert sorted(p["name"] for p in out) == sorted(ports), "pin set differs from .subckt macro"
        return out


def socket(gen: Gen, top: kdb.Cell) -> dict:
    """Socket descriptor in the LEF frame (see ``write_gds``); ``top`` and ``gen`` are in the build frame."""
    bb = top.bbox()
    x0, y0 = bb.left * DBU, bb.bottom * DBU
    return {
        "schema": "klt.socket/1",
        "name": "sg13g2-sram macro",
        "outline": {"x0": 0.0, "y0": 0.0, "x1": round(bb.width() * DBU, 3), "y1": round(bb.height() * DBU, 3)},
        "pins": [
            {"name": p["name"], "layer": list(p.get("layer", L_METAL2_LBL)),
             "metal_layer": list(p.get("metal_layer", L_METAL2)),
             "x": round(p["x"] - x0, 3), "y": round(p["y"] - y0, 3), "tolerance_um": 0.01,
             "width_um": p.get("width_um", PIN), "height_um": p.get("height_um", PIN),
             "direction": p["direction"], "use": p["use"]}
            for p in gen.pin_list
        ],
    }


def build() -> tuple[kdb.Layout, Gen, kdb.Cell]:
    gen = Gen()
    top = gen.macro()
    return gen.layout, gen, top


def save_options() -> kdb.SaveLayoutOptions:
    opts = kdb.SaveLayoutOptions()
    opts.gds2_write_timestamps = False
    return opts


def write_gds(layout: kdb.Layout, path: str) -> None:
    """Write ``layout`` in the LEF frame: the macro bbox lower-left corner at (0, 0) (issue #391).

    A place-and-route flow places the GDS cell by its own origin, so the stream and the LEF
    (``ORIGIN 0 0``, ``FOREIGN 0 0``) must share it. The generator builds with the array at
    the origin; only this copy is moved."""
    out = layout.dup()
    top = out.cell(TOP)
    bb = top.bbox()
    top.transform(kdb.Trans(-bb.left, -bb.bottom))
    out.write(path, save_options())


def main() -> None:
    out = sys.argv[1] if len(sys.argv) > 1 else GDS_PATH
    layout, gen, top = build()
    write_gds(layout, out)
    if out == GDS_PATH:
        with open(SOCKET_PATH, "w") as f:
            json.dump(socket(gen, top), f, indent=2)
            f.write("\n")
    bb = top.dbbox()
    print(f"wrote {out}")
    print(f"macro bbox: {bb.width():.3f} x {bb.height():.3f} um  ({bb.width() * bb.height():.1f} um^2)")


if __name__ == "__main__":
    main()
