#!/usr/bin/env python3
"""Run the Verilog bench, the pin check and their negative controls.

Needs Icarus Verilog. A missing ``iverilog`` is a failure, not a skip.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I drops the script directory

import check_verilog_pins as pins  # noqa: E402

BENCH = os.path.join(HERE, "macro_tb.v")


def read(path):
    with open(path) as f:
        return f.read()


class Base(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(shutil.which("iverilog"), "iverilog is not on PATH")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def mutate(self, path, old, new, count=1):
        """Copy of ``path`` with ``old`` replaced; ``old`` must occur ``count`` times."""
        text = read(path)
        self.assertEqual(text.count(old), count, f"mutation anchor {old!r}")
        out = os.path.join(self.tmp, os.path.basename(path))
        with open(out, "w") as f:
            f.write(text.replace(old, new))
        return out


class BenchTest(Base):
    def simulate(self, model, width=1):
        out = os.path.join(self.tmp, "tb.vvp")
        built = subprocess.run(
            ["iverilog", "-g2012", "-Wall", f"-Pmacro_tb.WMASK_W={width}",
             "-s", "macro_tb", "-o", out, model, BENCH],
            capture_output=True, text=True)
        self.assertEqual((built.returncode, built.stdout, built.stderr), (0, "", ""))
        return subprocess.run(["vvp", "-n", out], capture_output=True, text=True, timeout=300)

    def assert_passes(self, width):
        run = self.simulate(pins.MODEL, width)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("PASS:", run.stdout)

    def assert_bench_rejects(self, old, new):
        run = self.simulate(self.mutate(pins.MODEL, old, new))
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertIn("FAIL:", run.stdout)

    def test_model_passes(self):
        self.assert_passes(1)

    def test_per_bit_mask_passes(self):
        self.assert_passes(32)

    def test_rejects_model_that_ignores_wen(self):
        self.assert_bench_rejects("(GWEN | WEN[0]) : GWEN", "GWEN : GWEN")

    def test_rejects_model_that_updates_q_while_disabled(self):
        self.assert_bench_rejects(
            "always @(posedge CLK) if (CLK === 1'b1 && CEN !== 1'b1) begin",
            "always @(posedge CLK) if (CLK === 1'b1 && CEN === 1'b1) Q <= mem[A];\n"
            "    else if (CLK === 1'b1) begin")

    def test_rejects_model_that_updates_q_on_write(self):
        self.assert_bench_rejects("if (rsel !== 1'b0) begin", "if (1) begin")


class PinTest(Base):
    def test_pins_match(self):
        self.assertEqual(pins.check(), [])

    def assert_rejects(self, **mutated):
        self.assertNotEqual(pins.check(**mutated), [])

    def test_rejects_renamed_model_pin(self):
        self.assert_rejects(model=self.mutate(
            pins.MODEL, "input  wire               CEN,",
            "input  wire               CENB,\n    wire                      CEN,"))

    def test_rejects_changed_model_width(self):
        self.assert_rejects(model=self.mutate(pins.MODEL, "[7:0]         A,", "[8:0]         A,"))

    def test_rejects_changed_mask_default(self):
        default = re.search(r"parameter WMASK_W = (\d+)", read(pins.MODEL))[1]
        other = "32" if default == "1" else "1"
        self.assert_rejects(model=self.mutate(
            pins.MODEL, f"parameter WMASK_W = {default}", f"parameter WMASK_W = {other}"))

    def test_rejects_renamed_netlist_pin(self):
        self.assert_rejects(spice=self.mutate(
            pins.SPICE, "GWEN WEN VDD VSS\n*.ipin", "GWEN WENB VDD VSS\n*.ipin"))

    def test_rejects_renamed_lef_pin(self):
        self.assert_rejects(lef=self.mutate(pins.LEF, " CEN\n", " CENB\n", count=2))

    def test_rejects_narrowed_lef_bus(self):
        text = read(pins.LEF)
        start = text.index("  PIN Q[31]\n")
        end = text.index("  END Q[31]\n") + len("  END Q[31]\n")
        out = os.path.join(self.tmp, "narrow.lef")
        with open(out, "w") as f:
            f.write(text[:start] + text[end:])
        self.assert_rejects(lef=out)


if __name__ == "__main__":
    unittest.main()
