"""Verify macro receipt reuse across checkouts with the CI-pinned KLayout Tools."""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from klayout_tools import sim_batch_receipt

REPO = Path(__file__).resolve().parents[2]


def capture_request(checkout: Path, env: dict[str, str]) -> dict:
    for tree in ("sim", "design"):
        shutil.copytree(REPO / tree, checkout / tree,
                        ignore=shutil.ignore_patterns("records", "sizing", "build", "__pycache__"))
    run = subprocess.run(
        ["sim/macro/run_macro.sh", "--typical"], cwd=checkout, env=env,
        capture_output=True, text=True, check=False,
    )
    assert run.returncode == 6, run.stderr
    captured = checkout / "sim/build/replay/.req_pulse_high.json"
    request = json.loads(captured.read_bytes())
    assert (captured.parent / request["netlist"]).samefile(checkout / "sim/macro/bench_pulse_high.cir")
    return request


def test_resume_across_checkouts():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # Capture the first request at dispatch, then interrupt the runner.
        klt = root / "klt"
        klt.write_text("""#!/bin/sh
set -eu
case "$1" in
  netlist) exit 0 ;;
  sim)
    mkdir sim/build/replay
    cp "$2" sim/build/replay/
    exit 5 ;;
  *) exit 2 ;;
esac
""")
        klt.chmod(0o755)
        env = {**os.environ, "PATH": f"{root}:{os.environ['PATH']}", "PDK_ROOT": str(root)}
        original = capture_request(root / "original", env)
        job_id = "klt-sim-original"
        # The typical request dispatches one corner.
        receipt = sim_batch_receipt.new_receipt(None, job_id, original, ["mos_tt/1.200V/25C"])
        (root / "batch-receipt.json").write_text(json.dumps(receipt))
        regenerated = capture_request(root / "another checkout", env)
        assert sim_batch_receipt.resumable_job_id(str(root), regenerated, 1, resume=True) == job_id


if __name__ == "__main__":
    test_resume_across_checkouts()
