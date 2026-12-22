"""Exercise the same CSV generator used from a clean checkout."""

import csv
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import table  # noqa: E402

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
        grid_crossings = [r for r in rows if r["source"] == WRITE and r["metric"] == "flip_after_wl"]
        expected_crossings = {
            (corner["corner_id"], str(case["written"]), f"cases.{key}.flip_time_ns"): case["flip_time_ns"]
            for corner in archived["corners"]
            for key, case in corner["cases"].items()
        }
        self.assertEqual(len(grid_crossings), 90)
        self.assertTrue(
            all(
                (r["hierarchy"], r["dimensions"], r["mode"], r["unit"], r["status"])
                == ("column", "256x1", "write", "ns", "measured")
                for r in grid_crossings
            )
        )
        self.assertEqual(
            {(r["corner"], r["polarity"], r["field"]): float(r["value"]) for r in grid_crossings},
            expected_crossings,
        )
        control_crossings = [r for r in rows if r["source"] == CONTROL and r["metric"] == "flip_after_wl"]
        self.assertCountEqual(
            [(r["polarity"], r["field"], r["status"], r["value"]) for r in control_crossings],
            [("0", "cases.c.flip_time_ns", "failed", ""), ("1", "cases.d.flip_time_ns", "failed", "")],
        )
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
            corners = {r["corner"] for r in direct}
            self.assertEqual(len(corners), 45)
            self.assertTrue(all(r["status"] == "missing" and not r["value"] for r in direct))
            readback_metrics = ("addressed_word_readback", "preloaded_neighbor_readback")
            readbacks = [r for r in direct if r["metric"] in readback_metrics]
            self.assertCountEqual(
                [(r["corner"], r["mode"], r["polarity"], r["metric"]) for r in readbacks],
                [
                    (corner, "write", pattern, metric)
                    for corner in corners
                    for pattern in ("pattern A", "complement of A")
                    for metric in readback_metrics
                ],
            )
            self.assertTrue(
                all(not r["source"] and not r["field"] and not r["design_revision"] for r in readbacks)
            )


WORD = "sim/array/records/20261222T000000Z/word_readback.json"
WORD_CONTROL = WORD.replace("word_readback", "negctl_word")


def readback_record(flip=None, absent=None, unobserved=(), preload_flip=None, preload_absent=None, omitted=None):
    """A word_readback.json as sim/array/word_readback.py reduce writes it: every corner reads its
    words back at full rail, scaled to its supply, except the corners `flip`, `absent` and
    `unobserved` name."""
    import word_readback as wr

    report = {"status": "pass", "corners": []}
    for cid in table.GRID:
        if cid == omitted:
            continue
        vdd = float(cid.split("/")[1][:-1])
        values = {"vdd_check": vdd}
        for _, _, word, slug in wr.READS:
            values.update({f"{slug}_q{k:02d}": vdd * wr._bit(word, k) for k in range(32)})
        if cid == flip:
            values["wa_t_q06"] = 0.0  # lane 6 of pattern A reads 0 instead of 1
        if cid == absent:
            del values["wb_n0_q03"]
        if cid == preload_flip:
            values["vfy0_q07"] = vdd - values["vfy0_q07"]
        if cid == preload_absent:
            del values["vfy1_q03"]
        if cid in unobserved:
            values = {}
        report["corners"].append({"corner_id": cid, "supply_v": {"vdd": vdd}, "status": "pass",
                                  "measurements": [{"name": n, "value": v} for n, v in values.items()]})
    return wr.ws.reconcile_grid(wr.reduce_report(report, "grid"), report, set(table.GRID))


class WordReadbackBindingTest(unittest.TestCase):
    def test_observed_words_mismatches_absent_and_unrun(self):
        # A flipped lane is a failed observation that keeps the wrong word; an absent neighbor
        # sample and an unrun corner are missing, never failures.
        import word_readback as wr

        flip, absent, unrun = table.GRID[0], table.GRID[7], table.GRID[13]
        preload_flip, preload_absent, omitted = table.GRID[1:4]
        nominal = readback_record(flip, absent, (unrun,), preload_flip, preload_absent, omitted)
        control = readback_record(flip="mos_tt/1.200V/25C")
        control["corners"] = [c for c in control["corners"] if c["corner_id"] == "mos_tt/1.200V/25C"]
        self.assertTrue(nominal["corners"][0]["pass"] is False and nominal["corners"][13]["unobserved"])
        self.assertTrue(nominal["corners"][7]["stages"]["b"]["neighbors_absent"] == ["wb_n0"])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with (HERE / "sources.csv").open() as catalog:
                rows = list(csv.DictReader(catalog))
                for source in rows:
                    path = source["source"]
                    (root / path).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(ROOT / path, root / path)
            fields = rows[0].keys()
            for source, data in ((WORD, nominal), (WORD_CONTROL, control)):
                path = root / source
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(data))
                rows.append({"configuration": "weak-driver control" if source == WORD_CONTROL else "schematic",
                             "bench": "word_readback", "corner_set": "grid" if source == WORD else "tt25",
                             "design_revision": "0" * 40, "source": source,
                             "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
            catalog_dir = Path(tmp) / "catalog"
            catalog_dir.mkdir()
            with (catalog_dir / "sources.csv").open("w", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
                writer.writeheader()
                writer.writerows(rows)
            saved, table.HERE = table.HERE, catalog_dir
            try:
                out = io.StringIO()
                complete = table.write_table(root, out)
            finally:
                table.HERE = saved
            # Missing observations keep the generator's exit non-zero, as the gaps they replace did.
            self.assertFalse(complete)
            result = list(csv.DictReader(io.StringIO(out.getvalue())))
            full = [r for r in result if r["hierarchy"] == "macro" and r["dimensions"] == "256x32"]
            # The 180 readback gaps are gone: every corner now carries the four observations.
            readbacks = [r for r in full if r["metric"] in ("addressed_word_readback", "preloaded_neighbor_readback")]
            self.assertEqual(len(readbacks), 45 * 4 + 4)
            self.assertFalse(any(r["source"] == "" and r["metric"].endswith("readback") for r in readbacks))
            self.assertTrue(all(r["status"] == "missing" and r["source"] == "" for r in full if r["metric"] not in (
                "addressed_word_readback", "preloaded_neighbor_readback") and r["configuration"] == "direct"))
            measured = [r for r in readbacks if r["status"] == "measured" and r["source"] == WORD]
            # 39 clean corners, two post-write defects, two incomplete/failed preloads.
            self.assertEqual(len(measured), 39 * 4 + 3 + 3 + 2 + 2)
            self.assertTrue(all(r["source"] == WORD and r["design_revision"] == "0" * 40 for r in measured))
            by_key = {(r["source"], r["corner"], r["polarity"], r["metric"]): r for r in readbacks}
            good = by_key[WORD, "mos_tt/1.200V/25C", "pattern A", "addressed_word_readback"]
            self.assertEqual((int(good["value"]), good["unit"], good["field"]), (0xA5A55A5A, "word", "reads.wa_t.observed_word"))
            self.assertEqual(by_key[WORD, "mos_tt/1.200V/25C", "pattern A", "preloaded_neighbor_readback"]["value"], "2")
            bad = by_key[WORD, flip, "pattern A", "addressed_word_readback"]
            self.assertEqual((bad["status"], int(bad["value"]), bad["detail"]), ("failed", 0xA5A55A5A & ~(1 << 6), "stages.a.target_ok"))
            self.assertEqual(by_key[WORD, flip, "pattern A", "preloaded_neighbor_readback"]["status"], "measured")
            missing = by_key[WORD, absent, "complement of A", "preloaded_neighbor_readback"]
            self.assertEqual((missing["status"], missing["value"], missing["detail"]), ("missing", "1", "sample absent"))
            self.assertEqual(by_key[WORD, absent, "complement of A", "addressed_word_readback"]["status"], "measured")
            for pattern in ("pattern A", "complement of A"):
                row = by_key[WORD, unrun, pattern, "addressed_word_readback"]
                self.assertEqual((row["status"], row["value"], row["detail"]), ("missing", "", "sample absent"))
                self.assertEqual(by_key[WORD, unrun, pattern, "preloaded_neighbor_readback"]["status"], "missing")
                for metric in ("addressed_word_readback", "preloaded_neighbor_readback"):
                    self.assertEqual(by_key[WORD, omitted, pattern, metric]["status"], "missing")
                for cid, status in ((preload_flip, "failed"), (preload_absent, "missing")):
                    row = by_key[WORD, cid, pattern, "preloaded_neighbor_readback"]
                    self.assertEqual((row["value"], row["status"]), ("2", status))
                    self.assertEqual(by_key[WORD, cid, pattern, "addressed_word_readback"]["status"], "measured")
            control_row = by_key[WORD_CONTROL, "mos_tt/1.200V/25C", "pattern A", "addressed_word_readback"]
            self.assertEqual((control_row["configuration"], control_row["status"]), ("weak-driver control", "failed"))
            self.assertEqual(by_key[WORD_CONTROL, "mos_tt/1.200V/25C", "complement of A", "addressed_word_readback"]["status"], "measured")


if __name__ == "__main__":
    unittest.main()
