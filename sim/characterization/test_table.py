"""Exercise the same CSV generator used from a clean checkout."""

import csv
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CELL = "sim/bitcell/records/20261029T225412Z/grid_snm.json"
SLICE = "sim/array/records/20261213T023102Z/access_shared_preb.json"
WRITE = "sim/array/records/20261213T040704Z/write_grid.json"
CONTROL = WRITE.replace("write_grid", "negctl_write")


def generate(root):
    return subprocess.run(
        [sys.executable, "-I", str(HERE / "table.py"), "--root", str(root)],
        check=False,
        text=True,
        capture_output=True,
    )


class CharacterizationTest(unittest.TestCase):
    def test_trace_and_regenerate(self):
        result = generate(ROOT)
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = list(csv.DictReader(io.StringIO(result.stdout)))
        corner = "mos_sf/1.080V/-40C"
        worst = next(
            r
            for r in rows
            if r["source"] == WRITE
            and r["corner"] == corner
            and r["metric"] == "write_margin"
            and r["polarity"] == "worst"
        )
        archived = json.loads((ROOT / WRITE).read_text())
        record = next(r for r in archived["corners"] if r["corner_id"] == corner)
        self.assertEqual(worst["hierarchy"], "column")
        self.assertEqual(worst["dimensions"], "256x1")
        self.assertEqual(float(worst["value"]), record["write_margin_v"])
        self.assertEqual(float(worst["trip_v"]), record["trip_level_v"])
        self.assertEqual(worst["unit"], "V")
        self.assertEqual(worst["status"], "measured")
        self.assertTrue(worst["design_revision"].startswith("6c154a2"))
        failed = next(r for r in rows if r["source"] == CONTROL and r["polarity"] == "worst")
        self.assertEqual((failed["status"], failed["value"]), ("failed", "-0.064208"))
        keys = [
            tuple(
                r[k]
                for k in ("hierarchy", "dimensions", "configuration", "corner", "mode", "polarity", "metric")
            )
            for r in rows
        ]
        self.assertEqual(len(keys), len(set(keys)))
        unreached = [r for r in rows if r["source"].endswith("/negctl_access.json")]
        self.assertEqual(len(unreached), 4)
        self.assertTrue(all(r["status"] == "failed" and not r["value"] for r in unreached))
        line_hold = [r for r in rows if r["source"] == SLICE and r["metric"] == "half_selected_bl_min"]
        self.assertEqual(len(line_hold), 90)
        self.assertTrue(all(r["status"] == "failed" and float(r["value"]) < 0.6 for r in line_hold))
        self.assertEqual(result.stdout.encode(), (HERE / "table.csv").read_bytes())

    def test_absent_and_substituted_input(self):
        # Work on copies of every selected input so a single removal explains the failure.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with (HERE / "sources.csv").open() as catalog:
                for source in csv.DictReader(catalog):
                    path = source["source"]
                    (root / path).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(ROOT / path, root / path)
            baseline = generate(root)
            self.assertEqual(baseline.returncode, 0, baseline.stderr)
            (root / SLICE).unlink()
            missing = generate(root)
            rows = list(csv.DictReader(io.StringIO(missing.stdout)))
            self.assertNotEqual(missing.returncode, 0)
            self.assertEqual({r["status"] for r in rows if r["source"] == SLICE}, {"missing"})
            baseline_rows = list(csv.DictReader(io.StringIO(baseline.stdout)))
            self.assertEqual(
                [r for r in baseline_rows if r["source"] != SLICE], [r for r in rows if r["source"] != SLICE]
            )
            shutil.copyfile(root / CELL, root / SLICE)
            substituted = generate(root)
            rows = list(csv.DictReader(io.StringIO(substituted.stdout)))
            self.assertNotEqual(substituted.returncode, 0)
            self.assertEqual({r["status"] for r in rows if r["source"] == CELL}, {"measured"})
            self.assertEqual({r["status"] for r in rows if r["source"] == SLICE}, {"invalid"})
            direct = [r for r in rows if r["hierarchy"] == "macro" and r["dimensions"] == "256x32"]
            self.assertEqual(len({r["corner"] for r in direct}), 45)
            self.assertTrue(all(r["status"] == "missing" and not r["value"] for r in direct))


if __name__ == "__main__":
    unittest.main()
