"""PDK-free regressions for the paired macro fixtures and reducer."""

import gzip
import hashlib
import json
import shutil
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


RECORDS = Path(__file__).resolve().parent / "records"
PILOT = RECORDS / "20261231T033438Z"
PREPARE = RECORDS / "20261231T033444Z"


def expected_models():
    plan = c.lvs.load(PREPARE / "schematic/access/submission.json")
    return {"staged_model_sha256": c.evidence.staged_model_hashes(plan["staged_model_inputs"]),
            "submitter_osdi_sha256": c.lvs.load(PILOT / "record.json")["submitter_osdi_sha256"]}


TT = "mos_tt/1.200V/25C"


def launch_receipt(directory, job, ids=(TT,), *, sharded=False, **changes):
    """The launch receipt KLT writes for a job that runs exactly the submitted request."""
    receipt = c.lvs.load(directory / "submission.json")
    launch = {"job_id": job, "unit_count": len(ids), "units_sha256": hashlib.sha256(json.dumps(ids).encode()).hexdigest(),
              "request_sha256": word.receipt_request_sha256(c.lvs.load(directory / "request.json"))}
    if not sharded:
        launch.update(netlist_sha256=receipt["bench_sha256"],
                      netlist_closure=[{"sha256": h} for h in receipt["includes"].values()])
    (directory / "receipts").mkdir(exist_ok=True)
    c.save(directory / "receipts" / f"batch-receipt-{job}.json", {**launch, **changes})


def synthetic_access(directory, crossing_ns):
    """Use a real worker metadata schema with synthetic crossings in a temporary pilot."""
    template = c.ROOT / "sim/array/records/20261222T041951Z/reports/pilot_d500.json.gz"
    report = word.load_report(str(template))
    receipt = c.lvs.load(directory / "submission.json")
    receipt["exit_code"] = 0
    # A real run stages a deck whose digest differs from the local bench.
    receipt["staged_bench_sha256"] = "d" * 64
    c.save(directory / "submission.json", receipt)
    env = report["environment"]
    env["netlist_closure"] = [{"sha256": h} for h in [receipt["bench_sha256"], *receipt["includes"].values()]]
    worker = env["remote"]
    worker["corner_ids"] = [TT]
    worker["runner_netlist_closure"] = [{"sha256": h}
                                        for h in ["d" * 64, *receipt["includes"].values()]]
    worker["runner_models_lib_sha256"], = [f["sha256"] for f in env["staged_model_inputs"]
                                           if f["kind"] == "library"]
    launch_receipt(directory, worker["job_id"])
    raw = {"vdd_check": 1.2}
    # The read settles. The write crosses but returns to its initial state.
    for name, before, after in (("read0_clk_to_q_ns", 1.2, 0.0), ("write1_completion_ns", -1.2, -1.2)):
        start = word.EDGES_NS[a.ROWS[name][0]] * 1e-9
        raw.update({name + "_clk": start + 50e-12, name + "_event": start + crossing_ns * 1e-9,
                    name + "_before": before, name + "_after": after})
    report["corners"] = [{"corner_id": TT, "status": "pass", "engine_exit_code": 0,
                          "supply_v": {"vdd": 1.2}, "measurements": samples(raw)}]
    return report


def archive_access(directory, report):
    c.save(directory / "batch.json.gz", report)
    provenance = word.ws.extract_provenance(report, c.lvs.load(c.PDK_PIN))
    c.save(directory / "provenance.json", provenance)
    c.save(directory / "samples.json.gz", c.evidence.source_samples(report, "access", archive=directory))
    return provenance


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

    def test_write_monitors_reach_the_cell_end_of_each_terminal_leg(self):
        mapping = word.load_report(str(PILOT / "probes.json.gz"))
        drivers = c.lvs.load(PILOT / "margin-drivers.json")
        header = c.lvs.load(PILOT / "record.json")["pins"]["extracted"]
        bench = c.margins.make_bench("write", header, mapping, drivers).splitlines()
        for tag, node in zip(("c", "d"), a.CELL_NODES):
            target = mapping[node]
            self.assertNotEqual(target["access_bitline"], target["bitline"])
            monitors = [line for line in bench if line.startswith(f"E{tag}low ")]
            self.assertEqual(monitors, [f"E{tag}low low{tag} 0 x{tag}.{target['access_bitline']} 0 1"])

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
            failed = run()
            self.assertEqual(failed["status"], "fail")
            self.assertEqual(failed["crossing_s"], raw[name + "_event"])
            self.assertIsNone(failed["value"])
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

    def test_replay_hashes_archived_requests_in_both_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            for source in (PREPARE, PILOT):
                rec = Path(tmp) / source.name
                shutil.copytree(source, rec)
                request = rec / "extracted/write/request.json"
                request.write_bytes(request.read_bytes() + b"\n")
                receipt_path = request.with_name("submission.json")
                receipt = c.lvs.load(receipt_path)
                with self.subTest(source=source), self.assertRaisesRegex(ValueError, "request digest"):
                    c.replay(rec, source)
                receipt["request_sha256"] = c.lvs.sha(request)
                c.save(receipt_path, receipt)
                with self.subTest(source=source), self.assertRaisesRegex(SystemExit, "extracted write"):
                    c.replay(rec, source)

    def test_replay_checks_regenerated_staged_bench(self):
        with tempfile.TemporaryDirectory() as tmp:
            original, fresh = (Path(tmp) / n for n in ("original", "fresh"))
            for root in (original, fresh):
                shutil.copytree(PREPARE, root)
                path = root / "schematic/access/submission.json"
                submission = c.lvs.load(path)
                stage = Path(tmp) / "regenerated"
                req = a.prepare(c.lvs.SCHEMATIC, stage, "schematic", {}, typical=False)
                submission["staged_bench_sha256"] = c.evidence.staged_bench_sha256(stage / req["netlist"])
                c.save(path, submission)
            c.replay(original, fresh)
            path = original / "schematic/access/submission.json"
            c.save(path, {**c.lvs.load(path), "staged_bench_sha256": "d" * 64})
            with self.assertRaisesRegex(SystemExit, "schematic access"):
                c.replay(original, fresh)

    def test_replay_rejects_edits_to_archived_pilot(self):
        for filename, keys, replacement in (
            ("record.json", ("coverage_by_row", "write_margin_v"), {"paired": 45, "missing": []}),
            ("record.json", ("corners_with_a_paired_value",), 1),
            ("record.json", ("missing_corners",), []),
            ("record.json", ("extracted_sha256",), "0" * 64),
            ("record.json", ("worker_model_hashes_verified", "extracted/access"), True),
            ("extracted/access/submission.json", ("includes", "dut.spice"), "0" * 64),
            ("extracted/measurements.json", ("source_dut_sha256",), "0" * 64),
            ("schematic/measurements.json", ("corners", 0, "measurements", 0),
             {"name": "read0_clk_to_q_ns", "value": 9.99, "unit": "ns", "status": "pass"}),
        ):
            with self.subTest(file=filename, field=keys), tempfile.TemporaryDirectory() as tmp:
                rec = Path(tmp) / "pilot"
                shutil.copytree(PILOT, rec)
                path = rec / filename
                doc = c.lvs.load(path)
                parent = doc
                for key in keys[:-1]:
                    parent = parent[key]
                parent[keys[-1]] = replacement
                c.save(path, doc)
                with self.assertRaises(ValueError):
                    c.check_deltas(rec)
                with self.assertRaises((SystemExit, ValueError)):
                    c.replay(rec, PILOT)

    def test_unverified_workers_keep_raw_samples_and_cannot_grade(self):
        models = expected_models()
        with tempfile.TemporaryDirectory() as tmp:
            side = Path(tmp) / "extracted"
            shutil.copytree(PILOT / "extracted", side)
            dut_sha = c.lvs.load(PILOT / "record.json")["extracted_sha256"]
            bench = side / "access"
            for fault in ("missing", "lost shard", "source", "worker", "staged", "osdi", "library",
                          "other DUT", "other request", "no launch receipt", "another corner",
                          "wrong units", "wrong unit count", "wrong source deck", "wrong source closure"):
                with self.subTest(fault=fault):
                    report = synthetic_access(bench, 1)
                    env = report["environment"]
                    worker = env["remote"]
                    if fault == "missing":
                        del env["remote"], env["staged_model_inputs"], env["osdi_preload_runner_resolved"]
                    elif fault == "lost shard":
                        env["remote"] = {"fleet": [None]}
                    elif fault == "library":
                        worker["runner_models_lib_sha256"] = "e" * 64
                    elif fault == "other DUT":
                        worker["runner_netlist_closure"][1] = {"sha256": "e" * 64}
                    elif fault == "other request":
                        # For example, the same circuit launched with relaxed solver tolerances.
                        launch_receipt(bench, worker["job_id"], request_sha256="e" * 64)
                    elif fault == "no launch receipt":
                        (bench / "receipts" / f"batch-receipt-{worker['job_id']}.json").unlink()
                    elif fault == "another corner":
                        worker["corner_ids"] = ["mos_ff/1.200V/25C"]
                    elif fault == "wrong units":
                        launch_receipt(bench, worker["job_id"], ["mos_ff/1.200V/25C"], sharded=True)
                    elif fault == "wrong unit count":
                        launch_receipt(bench, worker["job_id"], unit_count=2)
                    elif fault == "wrong source deck":
                        launch_receipt(bench, worker["job_id"], netlist_sha256="f" * 64)
                    elif fault == "wrong source closure":
                        launch_receipt(bench, worker["job_id"], netlist_closure=[])
                    elif fault == "source":
                        env["staged_model_inputs"][0]["source_sha256"] = "a" * 64
                    elif fault == "worker":
                        worker["runner_model_inputs"].pop()
                    elif fault == "staged":
                        for files in (env["staged_model_inputs"], worker["runner_model_inputs"],
                                      worker["worker_environment"]["model_inputs"]):
                            files[0]["sha256"] = "b" * 64
                    else:
                        env["osdi_preload_runner_resolved"][0]["sha256"] = "c" * 64
                        worker["runner_osdi_preload"][0]["sha256"] = "c" * 64
                    provenance = archive_access(bench, report)
                    if fault in ("staged", "osdi"):
                        self.assertTrue(provenance["all_shards_staged_models_match"])
                        self.assertTrue(provenance["all_shards_osdi_preload_match"])
                    doc, checks = c.evidence.read_leg(side, dut_sha, typical=True, dry=False, models=models)
                    self.assertFalse(checks["extracted/access"])
                    for row in doc["corners"][0]["measurements"][:len(a.ROWS)]:
                        self.assertEqual(row["status"], "error")
                        self.assertEqual(row["message"], "unverified worker evidence")
                        self.assertIsNone(row["value"])
                    raw = word.load_report(str(bench / "samples.json.gz"))
                    self.assertEqual(raw[doc["corners"][0]["corner_id"]]["measurements"],
                                     report["corners"][0]["measurements"])

    def test_each_corner_is_verified_against_its_own_job(self):
        other = "mos_ff/1.200V/25C"
        with tempfile.TemporaryDirectory() as tmp:
            bench = Path(tmp) / "access"
            shutil.copytree(PILOT / "schematic/access", bench)
            shutil.copyfile(PREPARE / "schematic/access/request.json", bench / "request.json")
            submission = c.lvs.load(bench / "submission.json")
            c.save(bench / "submission.json", {**submission, "request_sha256": c.lvs.sha(bench / "request.json")})
            report = synthetic_access(bench, 1)
            report["corners"].append({**report["corners"][0], "corner_id": other})
            env = report["environment"]
            first = env["remote"]
            second = {**first, "job_id": "klt-sim-second", "corner_ids": [other]}
            launch_receipt(bench, first["job_id"], sharded=True)
            launch_receipt(bench, second["job_id"], [other], sharded=True)
            request = c.lvs.load(bench / "request.json")

            def verified(*blocks):
                env["remote"] = {"fleet": list(blocks)}
                archive_access(bench, report)
                raw = word.load_report(str(bench / "samples.json.gz"))
                return c.evidence.verify_worker(bench, "access", c.lvs.load(bench / "submission.json"), raw,
                                                expected_models(), request)

            self.assertEqual(verified(first, second), {TT, other})
            for entry in env["osdi_preload_runner_resolved"]:
                entry["sha256"] = None
            self.assertEqual(verified(first, None), {TT})
            self.assertEqual(verified(first, {**second, "runner_models_lib_sha256": "e" * 64}), {TT})
            self.assertEqual(verified(first, {**second, "runner_osdi_preload": []}), {TT})
            # One single-unit job cannot attest two corners, and two jobs cannot both claim one.
            self.assertEqual(verified({**first, "corner_ids": [TT, other]}), set())
            self.assertEqual(verified(first, {**second, "corner_ids": [TT]}), set())

    def test_engine_error_invalidates_retained_measurements(self):
        with tempfile.TemporaryDirectory() as tmp:
            bench = Path(tmp) / "access"
            shutil.copytree(PILOT / "schematic/access", bench)
            report = synthetic_access(bench, 1)
            corner = report["corners"][0]
            req = c.lvs.load(bench / "request.json")
            for status, diagnostics in (("error", []), ("error", [{"code": "nonconvergence", "severity": "error"}]),
                                        ("pass", [{"code": "nonconvergence", "severity": "error"}])):
                with self.subTest(status=status, diagnostics=diagnostics):
                    corner.update(status=status, diagnostics=diagnostics)
                    raw = c.evidence.source_samples(report, "access")
                    rows = c.evidence.reduce_bench(req, "access", raw, {TT})[TT]["measurements"]
                    self.assertEqual(raw[TT]["diagnostics"], diagnostics)
                    self.assertEqual(raw[TT]["measurements"], corner["measurements"])
                    self.assertTrue(all(r["status"] == "error" and r["value"] is None for r in rows))

    def test_snm_is_rederived_from_the_archived_waveform(self):
        x = [i * 1.2 / 200 for i in range(201)]
        inv = [1.2 if v < 0.6 else 0.0 for v in x]
        names = ("v(forced)", "v(sensea)", "v(senseb)", "v(vdd)")
        with tempfile.TemporaryDirectory() as tmp:
            bench = Path(tmp)
            wave = bench / "returned.json"
            c.save(wave, {"variables": [{"name": n} for n in names],
                          "points": [list(p) for p in zip(x, inv, inv, [1.2] * len(x))]})
            corner = {"corner_id": TT, "status": "pass", "engine_exit_code": 0, "supply_v": {"vdd": 1.2},
                      "artifacts": {"waveform": str(wave)}}
            request = {"corners": word.ap._corners(True)}
            samples = c.evidence.source_samples({"corners": [corner]}, "read", archive=bench)
            wave.unlink()

            def value(raw):
                return c.evidence.reduce_bench(request, "read", raw, {TT}, bench)[TT]["measurements"][0]["value"]

            self.assertGreater(value(samples), 0)
            # Cached vectors are never graded when no waveform was returned.
            cached = {TT: {**samples[TT], "vectors": dict(zip(names, (x, inv, inv, [1.2] * len(x))))}}
            del cached[TT]["waveform_sha256"]
            self.assertIsNone(value(cached))
            with self.assertRaisesRegex(ValueError, "waveform"):
                value({TT: {**samples[TT], "waveform_source": None}})
            (bench / c.evidence.waveform_name(TT)).unlink()
            with self.assertRaisesRegex(ValueError, "waveform"):
                value(samples)

    def test_replay_from_both_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            rec = Path(tmp) / "pilot"
            shutil.copytree(PILOT, rec)
            models = expected_models()
            summary = c.lvs.load(rec / "record.json")
            envelope = word.load_report(str(rec / "pex-envelope.json.gz"))
            for side, delay in (("schematic", 1), ("extracted", 2)):
                directory = rec / side
                bench = directory / "access"
                archive_access(bench, synthetic_access(bench, delay))
                dut = c.lvs.load(bench / "submission.json")["includes"]["dut.spice"]
                doc, checks = c.evidence.read_leg(directory, dut, typical=True, dry=False, models=models)
                self.assertTrue(checks[f"{side}/access"])
                c.save(directory / "measurements.json", doc)
                rows = {m["name"]: m for m in doc["corners"][0]["measurements"]}
                for d in envelope["delta"]:
                    m = rows[d["spec_row"]]
                    d[side + "_value"], d[side + "_status"] = m["value"], m["status"]
            for d in envelope["delta"]:
                s, e = d["schematic_value"], d["extracted_value"]
                d["delta_pct"] = round(100 * (e - s) / abs(s), 3) if s is not None and e is not None else None

            result = c.evidence.comparison(envelope, rec, "pilot", "pilot", models)
            worst = result["largest_absolute_delta_by_row"]
            self.assertEqual(set(worst), {"read0_clk_to_q_ns"})
            self.assertAlmostEqual(worst["read0_clk_to_q_ns"]["delta"], 1.0)
            self.assertEqual(result["corners_with_a_paired_value"], 1)
            self.assertEqual(len(result["coverage_by_row"]["read0_clk_to_q_ns"]["missing"]), 44)
            self.assertEqual(result["coverage_by_row"]["write1_completion_ns"]["paired"], 0)
            failed = next(r for r in result["delta_rows"] if r["name"] == "write1_completion_ns")
            self.assertIsNone(failed["delta"])
            self.assertEqual((failed["schematic_status"], failed["extracted_status"]), ("fail", "fail"))

            archive = rec / "pex-envelope.json.gz"
            c.save(archive, envelope)
            digest = hashlib.sha256(gzip.decompress(archive.read_bytes())).hexdigest()
            c.save(rec / "record.json", {**summary, **models, **result, "pex_envelope_sha256": digest})
            c.check_deltas(rec)
            envelope["delta"][0]["extracted_value"] = 100
            with self.assertRaisesRegex(ValueError, "source measurements"):
                c.evidence.comparison(envelope, rec, "pilot", "pilot", models)
            c.save(archive, envelope)
            with self.assertRaisesRegex(SystemExit, "digest mismatch"):
                c.check_deltas(rec)


if __name__ == "__main__":
    unittest.main()
