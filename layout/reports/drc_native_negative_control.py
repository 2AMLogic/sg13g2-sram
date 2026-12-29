#!/usr/bin/env python3
"""Negative control for the PDK-native DRC (issue #388).

Writes a scratch copy of the bitcell with one diffusion contact moved 0.10 um
toward a gate, so the Cont-to-GatPoly space drops below Cnt.f (0.11 um). The
committed GDS is only read.

    python3 drc_native_negative_control.py IN.gds OUT.gds
"""

import sys

import klayout.db as kdb

ACTIV, GATPOLY, CONT = (1, 0), (5, 0), (6, 0)
SHIFT_UM = 0.10


def main(src: str, dst: str) -> None:
    layout = kdb.Layout()
    layout.read(src)
    top = layout.top_cell()
    shift = round(SHIFT_UM / layout.dbu)

    def region(layer):
        return kdb.Region(top.begin_shapes_rec(layout.layer(*layer))).merged()

    activ, poly = region(ACTIV), region(GATPOLY)
    cont_layer = layout.layer(*CONT)
    for shape in list(top.shapes(cont_layer).each()):
        box = shape.bbox()
        if not (kdb.Region(box) - activ).is_empty():
            continue  # not a diffusion contact
        for dx, dy in ((shift, 0), (-shift, 0), (0, shift), (0, -shift)):
            moved = box.moved(dx, dy)
            on_activ = (kdb.Region(moved) - activ).is_empty()
            off_poly = (kdb.Region(moved) & poly).is_empty()
            # Probe 0.11 um around the moved contact: it must now reach a gate,
            # and the original position must not.
            gates = poly & activ
            reach = round(0.11 / layout.dbu) - 1
            near = not (kdb.Region(moved.enlarged(reach, reach)) & gates).is_empty()
            was_near = not (kdb.Region(box.enlarged(reach, reach)) & gates).is_empty()
            if on_activ and off_poly and near and not was_near:
                shape.box = moved
                options = kdb.SaveLayoutOptions()
                options.gds2_write_timestamps = False
                layout.write(dst, options)
                print(f"moved Cont {box} by ({dx}, {dy}) dbu -> {moved}")
                return
    sys.exit("FAIL: no diffusion contact could be moved toward a gate")


if __name__ == "__main__":
    main(*sys.argv[1:3])
