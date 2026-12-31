"""Exercise the campaign's batch path offline with its pinned KLT client."""

from contextlib import redirect_stderr, redirect_stdout
from concurrent.futures import as_completed
from importlib.metadata import version
import os
from pathlib import Path
from subprocess import CompletedProcess
import sys
import tempfile
import unittest
from unittest.mock import patch

from klayout_tools import cli, sim_batch, sim_batch_features, sim_remote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_campaign import PILOT, TT, c, word


def run_client(command, **kwargs):
    """Invoke the installed client in-process so its fleet transport can be substituted."""
    with tempfile.TemporaryFile("w+") as stdout, tempfile.TemporaryFile("w+") as stderr:
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = cli.main(command[command.index("sim"):])
        stdout.seek(0)
        stderr.seek(0)
        return CompletedProcess(command, code, stdout.read(), stderr.read())


def worker_response(models, *, corner_points, expected_inputs, job_id, **kwargs):
    """Return a settled read for each assigned unit, using the circuit KLT staged."""
    deck, includes = expected_inputs()
    corners = []
    for point in corner_points:
        clk = word.EDGES_NS[c.access.ROWS["read0_clk_to_q_ns"][0]] * 1e-9
        vdd = point.supply_v["vdd"]
        raw = {"vdd_check": vdd, "read0_clk_to_q_ns_clk": clk + 0.05e-9,
               "read0_clk_to_q_ns_event": clk + 1e-9, "read0_clk_to_q_ns_before": vdd,
               "read0_clk_to_q_ns_after": 0.0}
        measurements = [{"name": n, "value": v, "status": "pass", "margin": None} for n, v in raw.items()]
        corners.append({"corner_id": point.corner_id, "supply_v": point.supply_v, "temperature_c": point.temperature_c,
                        "process": point.process, "status": "pass", "engine_exit_code": 0, "runtime_s": 1,
                        "diagnostics": [], "artifacts": {}, "measurements": measurements})
    library = models["staged_model_sha256"]["cornerMOSlv.lib"]
    files = [{"name": "cornerMOSlv.lib", "sha256": library}]
    preload = [{"name": n, "sha256": h} for n, h in models["submitter_osdi_sha256"].items()]
    block = {"job_id": job_id, "corner_ids": [p.corner_id for p in corner_points], "state": "done",
             "runner_netlist_closure": [{"sha256": h} for h in [deck, *includes]],
             "runner_models_lib_sha256": library, "runner_model_inputs": files,
             "worker_environment": {"model_inputs": files}, "runner_osdi_preload": preload}
    return corners, "47", block


class BatchClientTest(unittest.TestCase):
    def setUp(self):
        self.assertEqual(version("klayout-tools"), c.CLIENT_VERSION)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        # The client actually stages this library. The four compiled-model
        # digests and the numerical samples come from the simulated worker.
        pdks = self.root / "pdks"
        lib = pdks / "ihp-sg13g2/libs.tech/ngspice/models/cornerMOSlv.lib"
        lib.parent.mkdir(parents=True)
        lib.write_text("* offline staging fixture\n.lib mos_tt\n.model n nmos\n.endl mos_tt\n")
        staged = {lib.name: c.lvs.sha(lib)}
        self.models = {"staged_model_sha256": staged,
                       "submitter_osdi_sha256": c.lvs.load(PILOT / "record.json")["submitter_osdi_sha256"]}
        pin = self.root / "pdk.json"
        c.save(pin, {**c.lvs.load(c.PDK_PIN), "ngspice_model_sources": {"sha256": staged}})
        # Batch preflight queries the submitter's engine version even though
        # these tests only dispatch jobs. No local simulation is needed.
        engine = self.root / "ngspice"
        engine.write_text('#!/bin/sh\n[ "$1" = --version ] || exit 1\necho ngspice-47\n')
        engine.chmod(0o755)
        self.enterContext(patch.dict(os.environ, PDK_ROOT=str(pdks), KLT_NGSPICE_BINARY=str(engine)))
        self.enterContext(patch.object(c.evidence, "PDK_PIN", pin))
        self.enterContext(patch.object(c, "PDK_PIN", pin))
        self.enterContext(patch.object(c, "subprocess")).run.side_effect = run_client
        config = sim_batch.BatchConfig(provision_script="unused", bucket="offline", jobs_prefix="jobs",
                                       profile="offline", region=None, poll_interval_s=0, poll_timeout_s=60,
                                       max_units_per_job=1, max_concurrent_jobs=3, max_job_seconds=7200)
        self.enterContext(patch.object(sim_batch, "resolve_batch_config", return_value=config))
        self.enterContext(patch.object(sim_batch, "require_recorded_job"))
        self.enterContext(patch.object(sim_batch, "_submitted_job_config", return_value=config))
        self.enterContext(patch.object(sim_batch, "_read_status", return_value={"state": "done"}))
        self.upload = self.enterContext(patch.object(sim_batch, "submit_job"))
        self.launch = self.enterContext(patch.object(sim_batch, "launch_single_job"))
        self.collect = self.enterContext(patch.object(sim_batch, "_poll_and_collect"))
        self.collect.side_effect = lambda **kw: worker_response(self.models, **kw)
        self.enterContext(patch.object(sim_batch, "_run_subprocess", side_effect=AssertionError("unexpected fleet access")))
        self.bench = self.root / "record/schematic/access"

    def check_results(self, req, expected):
        receipt = c.evidence.checked_submission(self.bench)
        raw = word.load_report(str(self.bench / "samples.json.gz"))
        verified = c.evidence.verify_worker(self.bench, "access", receipt, raw, self.models, req)
        self.assertEqual(verified, expected)
        rows = c.evidence.reduce_bench(req, "access", raw, verified)
        self.assertAlmostEqual(rows[TT]["measurements"][0]["value"], 0.95)
        self.assertEqual({cid for cid, r in rows.items() if r["measurements"][0]["value"] is not None}, expected)

    def test_pilot_reattaches_after_losing_its_scratch_tree(self):
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            stage = Path(tmp)
            req = c.access.prepare(c.lvs.SCHEMATIC, stage, "schematic", {}, typical=True)
            with patch.object(sim_batch, "_poll_and_collect", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                c.batch(stage, self.bench, req, "access", dry=False)
        job, = c.evidence.launch_receipts(self.bench)
        self.assertNotIn("exit_code", c.evidence.checked_submission(self.bench))
        stage = self.root / "new-scratch"
        req = c.access.prepare(c.lvs.SCHEMATIC, stage, "schematic", {}, typical=True)
        with self.assertRaisesRegex(ValueError, "inputs differ"):
            c.batch(stage, self.bench, {**req, "analysis": {"kind": "tran", "args": "1n 1n"}}, "access", dry=False)
        c.batch(stage, self.bench, req, "access", dry=False)
        self.assertEqual(self.collect.call_args.kwargs["job_id"], job)
        # Revisiting an already collected bench performs no further dispatch.
        c.batch(stage, self.bench, req, "access", dry=False)
        self.upload.assert_called_once()
        self.launch.assert_called_once()
        self.collect.assert_called_once()
        self.check_results(req, {TT})

    def test_grid_accepts_each_shard_and_survives_a_lost_peer(self):
        stage = self.root / "scratch"
        req = c.access.prepare(c.lvs.SCHEMATIC, stage, "schematic", {}, typical=False)
        c.batch(stage, self.bench, req, "access", dry=False)
        ids = set(word.requested_supplies(req["corners"]))
        self.assertEqual(len(c.evidence.launch_receipts(self.bench)), 45)
        self.check_results(req, ids)
        report = word.load_report(str(self.bench / "batch.json.gz"))
        env = report["environment"]
        blocks = env["remote"]["fleet"]
        index = next(i for i, b in enumerate(blocks) if TT not in b["corner_ids"])
        missing = blocks[index]["corner_ids"]
        blocks[index] = None
        sim_batch_features.finalize_batch_remote(env, "batch")
        self.assertTrue(all(e["sha256"] is None for e in env["osdi_preload_runner_resolved"]))
        c.save(self.bench / "batch.json.gz", report)
        c.save(self.bench / "provenance.json", word.ws.extract_provenance(report, c.lvs.load(c.PDK_PIN)))
        self.check_results(req, ids - set(missing))

    def test_interrupted_grid_collects_existing_jobs_before_launching_missing_units(self):
        def interrupt_after_one(futures):
            yield next(as_completed(futures))
            raise KeyboardInterrupt

        jobs = set()
        for _ in range(2):
            with tempfile.TemporaryDirectory(dir=self.root) as tmp:
                stage = Path(tmp)
                req = c.access.prepare(c.lvs.SCHEMATIC, stage, "schematic", {}, typical=False)
                with (patch.object(sim_remote, "as_completed", interrupt_after_one),
                      self.assertRaisesRegex(RuntimeError, "collection unfinished")):
                    c.batch(stage, self.bench, req, "access", dry=False)
            jobs.update(c.evidence.launch_receipts(self.bench))
            self.assertGreater(len(jobs), 0)
            self.assertLess(len(jobs), 45)
            self.assertNotIn("exit_code", c.evidence.checked_submission(self.bench))
        stage = self.root / "regenerated"
        req = c.access.prepare(c.lvs.SCHEMATIC, stage, "schematic", {}, typical=False)
        c.batch(stage, self.bench, req, "access", dry=False)
        self.assertEqual(self.launch.call_count, 45)
        self.assertTrue(jobs <= c.evidence.launch_receipts(self.bench).keys())
        ids = set(word.requested_supplies(req["corners"]))
        self.check_results(req, ids)

        # A cached value changed after collection has no matching worker.
        report = word.load_report(str(self.bench / "batch.json.gz"))
        claimed = {cid for job in report["environment"]["remote"]["fleet"] if job for cid in job["corner_ids"]}
        reused = next(row for row in report["corners"] if row["corner_id"] not in claimed)
        reused["measurements"][0]["value"] = 99.0
        c.save(self.bench / "batch.json.gz", report)
        raw = c.evidence.source_samples(report, "access")
        receipt = c.evidence.checked_submission(self.bench)
        verified = c.evidence.verify_worker(self.bench, "access", receipt, raw, self.models, req)
        self.assertEqual(verified, ids - {reused["corner_id"]})
        prior = next((self.bench / "prior").glob("*.json.gz"))
        prior.write_bytes(prior.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "prior batch report digest"):
            c.evidence.verify_worker(self.bench, "access", receipt, raw, self.models, req)


if __name__ == "__main__":
    unittest.main()
