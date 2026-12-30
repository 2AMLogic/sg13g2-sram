"""Fast controls for the macro LVS reduction and its signoff evidence binding."""

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import lvs_macro as lvs


class InPlaceBitcell(unittest.TestCase):
    def setUp(self):
        # The two extractions assign different names to the same physical decoder output.
        ports = ("BL0", "BLB0", "decoder_output", "VDD", "VSS")
        self.stubs = [ports]
        self.periphery = {
            "driver-n": lvs.Mos(("decoder_output", "enable", "VSS", "VSS"), "NFET", 0.13, 2),
            "driver-p": lvs.Mos(("decoder_output", "enable", "VDD", "VDD"), "PFET", 0.13, 4),
            "precharge": lvs.Mos(("BL0", "pre", "BLB0", "VDD"), "PFET", 0.13, 0.5),
        }
        self.flat_periphery = {
            site: replace(d, nets=tuple("17" if n == "decoder_output" else n for n in d.nets))
            for site, d in self.periphery.items()
        }
        self.cell = {
            "access": lvs.Mos(("BL0", "17", "q", "VSS"), "NFET", 0.13, 0.3),
            "access-b": lvs.Mos(("qb", "17", "BLB0", "VSS"), "NFET", 0.13, 0.3),
            "pull-up": lvs.Mos(("q", "qb", "VDD", "VDD"), "PFET", 0.13, 0.15),
            "pull-up-b": lvs.Mos(("qb", "q", "VDD", "VDD"), "PFET", 0.13, 0.15),
            "pull-down": lvs.Mos(("q", "qb", "VSS", "VSS"), "NFET", 0.13, 0.3),
            "pull-down-b": lvs.Mos(("qb", "q", "VSS", "VSS"), "NFET", 0.13, 0.3),
        }

    def verify(self):
        boundary = lvs.peripheral_nets(self.flat_periphery, self.periphery)
        lvs.verify_cells(self.cell, boundary, self.stubs, lvs.bitcell_signature(lvs.SCHEMATIC))

    def test_intact_cell_on_renamed_decoder_net(self):
        self.verify()

    def test_access_gates_on_ground(self):
        for key in ("access", "access-b"):
            d, _, s, b = self.cell[key].nets
            self.cell[key] = replace(self.cell[key], nets=(d, "VSS", s, b))
        with self.assertRaisesRegex(SystemExit, "peripheral connections"):
            self.verify()

    def test_driver_output_shorted_to_supply(self):
        self.flat_periphery["driver-n"] = replace(
            self.flat_periphery["driver-n"], nets=("VSS", "enable", "VSS", "VSS"))
        with self.assertRaisesRegex(SystemExit, "peripheral terminal connectivity"):
            self.verify()

    def test_second_cell_reaches_the_wrong_decoder_output(self):
        self.stubs.append(("BL0", "BLB0", "other_output", "VDD", "VSS"))
        other = lvs.Mos(("other_output", "select", "VSS", "VSS"), "NFET", 0.13, 2)
        self.periphery["other-driver"] = self.flat_periphery["other-driver"] = other
        # Both sets of six devices are individually correct, but both access gates use row 17.
        for site, device in self.cell.copy().items():
            nets = tuple({"q": "q1", "qb": "qb1"}.get(n, n) for n in device.nets)
            self.cell[site + "-row1"] = replace(device, nets=nets)
        with self.assertRaisesRegex(SystemExit, "duplicate or unexpected.*crossing"):
            self.verify()

    def test_in_place_length_width_and_class(self):
        for key, change in (("access", {"length": 0.16}), ("pull-down", {"width": 0.15}),
                            ("pull-up", {"model": "NFET"})):
            with self.subTest(key=key):
                original = self.cell[key]
                self.cell[key] = replace(original, **change)
                with self.assertRaisesRegex(SystemExit, "topology or W/L"):
                    self.verify()
                self.cell[key] = original


class ReferenceReduction(unittest.TestCase):
    def test_check_parsed_storage_node_before_writing(self):
        source = lvs.SCHEMATIC.read_text()
        row = "XB[0] BL BLB WL[0] VDD VSS Q[0] QB[0] bitcell"
        self.assertIn(row, source)
        with tempfile.TemporaryDirectory() as tmp:
            schematic, reduced = Path(tmp) / "macro.spice", Path(tmp) / "reduced.spice"
            cases = {alias: source.replace(row, row.replace("Q[0]", alias))
                     for alias in ("vss", "bl", "q[1]", "qb[0]", "0")}
            cases["global"] = ".global STORE\n" + source.replace(row, row.replace("Q[0]", "store"))
            cases["device terminal"] = source.replace(row, row + "\nMbad Q[0] VDD VSS VSS sg13_lv_nmos W=1u L=0.13u")
            for label, changed in cases.items():
                with self.subTest(connection=label):
                    schematic.write_text(changed)
                    with self.assertRaisesRegex(SystemExit, "private storage node"):
                        lvs.write_reference(schematic, reduced)
                    self.assertFalse(reduced.exists())
            schematic.write_text(source.replace(row, row.replace("Q[0]", "private0")))
            lvs.write_reference(schematic, reduced)
            self.assertEqual(reduced.read_bytes(), lvs.REFERENCE.read_bytes())


class VoltageClass(unittest.TestCase):
    def test_forward_hierarchy_and_models_in_spice_syntax(self):
        with tempfile.TemporaryDirectory() as tmp:
            schematic = Path(tmp) / "allowed.spice"
            schematic.write_text(".subckt top D G S B\nX1 D G S B InVerTer\n.ends\n"
                                 ".subckt inverter D G S B\n"
                                 "Xn D G S B\n+ SG13_LV_NMOS w=1u l=0.13u\n"
                                 "Mp D G S B sg13_lv_pmos w=1u l=0.13u\n.ends\n")
            lvs.read_lv_schematic(schematic)

    def test_wrong_models_rejected_before_reduction_and_census(self):
        source = lvs.SCHEMATIC.read_text()
        access = "XMN2 BL WL Q VSS sg13_lv_nmos"
        driver = "XMNA WLB X N1 VSS sg13_lv_nmos"
        cases = (
            (access, "XMN2 BL WL Q VSS sg13_hv_nmos", "sg13_hv_nmos"),
            (access, "XMN2 BL WL Q VSS nfet_06v0", "nfet_06v0"),
            (driver, "XMNA WLB X N1 VSS nfet_06v0", "nfet_06v0"),
            # A net named like an allowed model cannot vouch for an M card's actual model.
            (access, "MN2 sg13_lv_nmos WL Q VSS nfet_06v0", "nfet_06v0"),
        )
        with tempfile.TemporaryDirectory() as tmp:
            schematic, reduced = Path(tmp) / "macro.spice", Path(tmp) / "reduced.spice"
            for original, changed, model in cases:
                with self.subTest(card=changed):
                    self.assertEqual(source.count(original), 1)
                    schematic.write_text(source.replace(original, changed))
                    with self.assertRaisesRegex(SystemExit, model):
                        lvs.write_reference(schematic, reduced)
                    self.assertFalse(reduced.exists())
                    with self.assertRaisesRegex(SystemExit, model):
                        lvs.bitcell_signature(schematic)

    def test_local_definition_cannot_shadow_a_primitive_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            schematic = Path(tmp) / "shadow.spice"
            schematic.write_text(".subckt top D G S B\nXm D G S B nfet_06v0\n.ends\n"
                                 ".subckt NFET_06V0 D G S B\n.ends\n")
            with self.assertRaisesRegex(SystemExit, "shadow.*nfet_06v0"):
                lvs.read_lv_schematic(schematic)

    def test_thick_oxide_marker_on_parent_layer(self):
        import klayout.db as kdb

        lvs.require_lv_layout(lvs.GDS)
        layout = kdb.Layout()
        layout.read(str(lvs.GDS))
        # The box sits in the parent cell, over devices of the bitcells placed in it.
        layout.cell("bl_pair").shapes(layout.layer(*lvs.HV_MARKER)).insert(kdb.Box(100, 1000, 2770, 1340))
        with tempfile.TemporaryDirectory() as tmp:
            marked = Path(tmp) / "macro.gds"
            layout.write(str(marked))
            with self.assertRaisesRegex(SystemExit, "thick-oxide.*bl_pair"):
                lvs.require_lv_layout(marked)


class GeometryParameters(unittest.TestCase):
    def test_fingers_multiplier_and_unknown_parameters_rejected(self):
        source = lvs.SCHEMATIC.read_text()
        access = "XMN2 BL WL Q VSS sg13_lv_nmos w=0.30u l=0.13u ng=1 m=1"
        self.assertEqual(source.count(access), 1)
        with tempfile.TemporaryDirectory() as tmp:
            schematic, reduced = Path(tmp) / "macro.spice", Path(tmp) / "reduced.spice"
            for old, new in (("ng=1", "ng=2"), ("ng=1", "NG = '1+1'"), ("m=1", "m=2"), ("m=1", "m=1 nf=2"),
                             (access, access.replace("XMN2", "MN2").replace("ng=1", "ng=2"))):
                with self.subTest(change=new):
                    schematic.write_text(source.replace(access, access.replace(old, new)))
                    with self.assertRaisesRegex(SystemExit, "unsupported MOS parameters"):
                        lvs.write_reference(schematic, reduced)
                    self.assertFalse(reduced.exists())
                    with self.assertRaisesRegex(SystemExit, "unsupported MOS parameters"):
                        lvs.bitcell_signature(schematic)

    def test_parameters_on_hierarchical_calls_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            schematic = Path(tmp) / "multiplied.spice"
            schematic.write_text(".subckt top D G S B\nX1 D G S B leaf m=2\n.ends\n"
                                 ".subckt leaf D G S B\n.ends\n")
            with self.assertRaisesRegex(SystemExit, "hierarchical call"):
                lvs.read_lv_schematic(schematic)


class MacroInterface(unittest.TestCase):
    def test_extra_or_missing_schematic_port_rejected(self):
        source = lvs.SCHEMATIC.read_text()
        tail = "GWEN WEN VDD VSS"
        header = source.index(".subckt macro ")
        end = source.index(tail, header) + len(tail)
        with tempfile.TemporaryDirectory() as tmp:
            schematic, reduced = Path(tmp) / "macro.spice", Path(tmp) / "reduced.spice"
            for label, changed, message in (
                    ("extra", source[:end] + " AL[0]" + source[end:], r"extra \['AL\[0\]'\]"),
                    ("missing", source[:end - len(tail)] + "WEN VDD VSS" + source[end:], r"missing \['GWEN'\]")):
                with self.subTest(port=label):
                    schematic.write_text(changed)
                    with self.assertRaisesRegex(SystemExit, message):
                        lvs.write_reference(schematic, reduced)
                    self.assertFalse(reduced.exists())

    def test_one_sided_pin_in_report_rejected(self):
        report = lvs.load(lvs.REPORTS / "lvs-macro.json")
        ports = lvs.socket_ports()
        lvs.require_boundary_pairing(report, ports)
        for reference, layout in (("AL[0]", None), (None, "AL[0]")):
            extra = {"reference": reference, "layout": layout, "reference_circuit": "MACRO", "pin": True}
            with self.subTest(reference=reference, layout=layout):
                changed = {"net_correspondence": [*report["net_correspondence"], extra]}
                with self.assertRaisesRegex(SystemExit, "boundary pins differ"):
                    lvs.require_boundary_pairing(changed, ports)


class FlatWarnings(unittest.TestCase):
    def test_count_by_category_and_reject_unknown(self):
        messages = ["net 'A|B' merges 2 distinct labels (A, B) onto one net",
                    "label 'N1' is drawn on 3 separate nets (net_id 1, 2, 3)"]
        summary = lvs.summarize_warnings(messages)
        self.assertEqual(summary["total"], 2)
        self.assertEqual(summary["categories"]["split_net_labels"]["count"], 1)
        with self.assertRaisesRegex(SystemExit, "unclassified"):
            lvs.summarize_warnings([*messages, "a new diagnostic"])


class EvidenceBinding(unittest.TestCase):
    def test_changed_gds_and_missing_gds_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for path in lvs.EVIDENCE:
                copy = root / path.relative_to(lvs.ROOT)
                copy.parent.mkdir(parents=True, exist_ok=True)
                copy.write_bytes(b"fixture")
            hashes = lvs.evidence_hashes(root)
            key = str(lvs.GDS.relative_to(lvs.ROOT))
            record = {"inputs_and_outputs": hashes, "extraction": {"layout_sha256": hashes[key]},
                      "census_extraction": {"layout_sha256": hashes[key]}}
            saved = root / lvs.RECORD.relative_to(lvs.ROOT)
            saved.write_text(json.dumps(record))
            lvs.check(root)
            (root / key).write_bytes(b"CLK-open")
            with self.assertRaisesRegex(SystemExit, key):
                lvs.check(root)
            del hashes[key]
            saved.write_text(json.dumps(record))
            with self.assertRaisesRegex(SystemExit, key):
                lvs.check(root)


if __name__ == "__main__":
    unittest.main()
