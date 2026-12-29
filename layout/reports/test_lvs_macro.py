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
            cases["device terminal"] = source.replace(row, row + "\nMbad Q[0] VDD VSS VSS nfet W=1u L=0.13u")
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
    def test_hv_access_transistor_in_schematic(self):
        source = lvs.SCHEMATIC.read_text()
        lines = source.split("\n")
        start = next(i for i, line in enumerate(lines) if line.lower().startswith(".subckt bitcell "))
        row = next(i for i in range(start, len(lines)) if lines[i].startswith("XMN2 "))
        lines[row] = lines[row].replace("sg13_lv_nmos", "sg13_hv_nmos")
        self.assertIn("sg13_hv_nmos", lines[row])
        with tempfile.TemporaryDirectory() as tmp:
            schematic, reduced = Path(tmp) / "macro.spice", Path(tmp) / "reduced.spice"
            schematic.write_text("\n".join(lines))
            for check in (lambda: lvs.bitcell_signature(schematic),
                          lambda: lvs.write_reference(schematic, reduced)):
                with self.assertRaisesRegex(SystemExit, "not a low-voltage"):
                    check()
            self.assertFalse(reduced.exists())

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
