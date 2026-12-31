"""PDK-free regressions for the paired macro fixtures and reducer."""

import gzip
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import campaign as c

a = c.access
word = c.word


def samples(values):
    return [{"name": k, "value": v} for k, v in values.items()]


class MacroPexTest(unittest.TestCase):
    def test_reordered_extracted_ports_and_cell_preloads(self):
        pins = c.pins(c.lvs.SCHEMATIC)
        # Use a different metal node for every physical Q/QB. A missing or
        # swapped lookup must not fall back to the schematic hierarchy.
        binding = {f"xs[{lane}].xa{col}.{node}[{row}]": {"storage": f"n_{lane}_{col}_{row}_{node}"}
                   for lane in range(32) for col in range(2) for row in range(128) for node in ("q", "qb")}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dut = root / "extracted.spice"
            dut.write_text(".subckt macro " + " ".join(reversed(pins)) + "\n.ends\n")
            req = a.prepare(dut, root / "stage", "extracted", binding, typical=True)
            bench = (root / "stage" / req["netlist"]).read_text()
            instance, = [line.split()[1:-1] for line in word.ap._join_continuations(bench)
                         if line.startswith("XU ")]
            self.assertEqual(instance, pins[::-1])
            self.assertEqual(sum(line.startswith(".ic ") for line in bench.splitlines()), 8192)
            self.assertIn("v(xu.n_1_0_45_q)=0.3 v(xu.n_1_0_45_qb)=0.9", bench)
            self.assertIn("Ecq cq 0 xu.n_1_0_45_q 0 1", bench)
            dut.write_text(".subckt macro " + " ".join(pins[1:]) + "\n.ends\n")
            with self.assertRaisesRegex(ValueError, "pins differ"):
                a.prepare(dut, root / "other", "extracted", binding, typical=True)

    def test_snm_requires_both_lobes_and_the_requested_grid(self):
        x = [i * 1.2 / 200 for i in range(201)]
        inv = [1.2 if v < 0.6 else 0.0 for v in x]
        vectors = {"v(forced)": x, "v(sensea)": inv, "v(senseb)": inv, "v(vdd)": [1.2] * len(x)}
        def measure():
            rows, _ = c.margins.reduce("hold", {"vectors": vectors}, 1.2)
            return rows[0]
        self.assertGreater(measure()["value"], 0)
        vectors["v(senseb)"] = inv[:-1]
        self.assertIsNone(measure()["value"])
        vectors["v(senseb)"] = inv
        x[160] = x[159]
        self.assertEqual(measure()["status"], "error")

    def test_terminal_stars_and_continuations(self):
        with tempfile.TemporaryDirectory() as tmp:
            dut = Path(tmp) / "macro.spice"
            text = ("* device instance $1 r0 *1 3.4,5.6 nfet\n"
                    "X$1 bl_leg wl_leg q vss sg13_lv_nmos L=0.13U\n+ W=0.3U AD=0.1P\n"
                    "R1 bl_leg bl 10\nR2 wl_leg wl 20\nC1 bl vsubs 1e-15\nC2 wl bl 2e-15\n")
            dut.write_text(text)
            devs, terms = c.probes.extracted_devices(dut)
            self.assertEqual(terms["3.4,5.6"], ("bl_leg", "wl_leg", "q", "vss"))
            self.assertEqual(devs["3.4,5.6"].nets, ("bl", "wl", "q", "vss"))
            self.assertEqual(c.probes.parasitics(dut, {"bl"})["bl"],
                             dict(terminal_legs=1, largest_leg_ohm=10, ground_cap_f=1e-15, coupling_cap_f=2e-15))
            dut.write_text(text + "R3 bl wl 1\n")
            with self.assertRaisesRegex(ValueError, "single-level"):
                c.probes.extracted_devices(dut)

    def test_access_crossing_is_in_its_own_cycle(self):
        for name, (cycle, _, _, _, _, polarity) in a.ROWS.items():
            start = word.EDGES_NS[cycle] * 1e-9
            low = 0 if name.startswith("read") else -1.2
            before, after = (low, 1.2) if polarity else (1.2, low)
            raw = {"vdd_check": 1.2, name + "_event": start + 1e-9, name + "_clk": start + 0.05e-9,
                   name + "_before": before, name + "_after": after}
            def run():
                return a.timing({"measurements": samples(raw)}, name, 1.2)
            self.assertEqual(run()["status"], "pass")
            self.assertAlmostEqual(run()["value"], 0.95)
            raw[name + "_after"] = before
            self.assertEqual(run()["status"], "fail")
            raw[name + "_after"] = after
            raw[name + "_event"] += word.PERIOD_NS * 1e-9
            self.assertIsNone(run()["value"])
            raw[name + "_event"] = None
            self.assertEqual(run()["status"], "error")

    def test_write_polarities_keep_failure_and_fixed_low_sample(self):
        raw = {"vdd_check": 1.2}
        for k in range(word.ap.N_LEVELS):
            raw.update({n + str(k): -1 if k <= 10 else 1 for n in ("d_end_", "d_fin_")})
        for tag, sign, low in (("c", -1, 0.20), ("d", 1, 0.26)):
            raw.update({f"ldrv_{tag}": low, f"fl_{tag}": sign, f"ff_{tag}": sign,
                        f"tf_{tag}": 1.4e-9, f"hs_{tag}": sign})
        rows, detail = c.margins.reduce("write", {"measurements": samples(raw)}, 1.2)
        self.assertEqual(detail["trip_level_v"], 0.25)
        self.assertEqual([r["value"] for r in rows], [0.05, -0.01, -0.01])
        self.assertEqual([r["status"] for r in rows], ["pass", "fail", "fail"])
        del raw["d_fin_10"]
        rows, _ = c.margins.reduce("write", {"measurements": samples(raw)}, 1.2)
        self.assertTrue(all(r["value"] is None and r["status"] == "error" for r in rows))

    def test_replay_from_both_sources(self):
        # Exercise the same replay path used with Batch reports. This fixture is
        # deliberately synthetic and never leaves the temporary record directory.
        with tempfile.TemporaryDirectory() as tmp:
            rec = Path(tmp)
            axes = word.ap._corners(True)
            cid, = word.requested_supplies(axes)
            envelope = {"delta": []}
            for side in ("schematic", "extracted"):
                for kind, names in c.BENCHES.items():
                    directory = rec / side / kind
                    directory.mkdir(parents=True)
                    request = directory / "request.json"
                    c.save(request, {"corners": axes})
                    c.save(directory / "submission.json", {"request_sha256": c.lvs.sha(request)})
                    raw = {}
                    if kind == "access":
                        name = names[0]
                        t = word.EDGES_NS[a.ROWS[name][0]] * 1e-9
                        raw = {cid: {"status": "pass", "engine_exit_code": 0, "supply_v": {"vdd": 1.2},
                                     "measurements": samples({"vdd_check": 1.2, name + "_clk": t + 50e-12,
                                          name + "_event": t + (1 if side == "schematic" else 2) * 1e-9,
                                          name + "_before": 1.2, name + "_after": 0})}}
                    c.save(directory / "samples.json.gz", raw)
                    reduced = c.reduce_bench({"corners": axes}, kind, raw)[cid]["measurements"]
                    for row in reduced:
                        if side == "schematic":
                            envelope["delta"].append({"corner_id": cid, "spec_row": row["name"],
                                 "schematic_value": row["value"], "schematic_status": row["status"]})
                        else:
                            entry = next(d for d in envelope["delta"] if d["spec_row"] == row["name"])
                            s, e = entry["schematic_value"], row["value"]
                            entry.update(extracted_value=e, extracted_status=row["status"],
                                         delta_pct=round(100 * (e - s) / abs(s), 3) if s and e else None)
            deltas, worst = c.compare_sources(envelope, rec)
            self.assertEqual(len(deltas), 9)
            self.assertAlmostEqual(worst["read0_clk_to_q_ns"]["delta"], 1.0)
            archive = rec / "pex-envelope.json.gz"
            c.save(archive, envelope)
            digest = hashlib.sha256(gzip.decompress(archive.read_bytes())).hexdigest()
            c.save(rec / "record.json", {"mode": "pilot", "pex_envelope_sha256": digest,
                   "delta_rows": deltas, "largest_absolute_delta_by_row": worst})
            c.check_deltas(rec)
            envelope["delta"][0]["extracted_value"] = 100
            with self.assertRaisesRegex(ValueError, "source measurements"):
                c.compare_sources(envelope, rec)
            c.save(archive, envelope)
            with self.assertRaisesRegex(SystemExit, "digest mismatch"):
                c.check_deltas(rec)


if __name__ == "__main__":
    unittest.main()
