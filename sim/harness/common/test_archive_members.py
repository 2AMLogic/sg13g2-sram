#!/usr/bin/env python3
"""Tests for sim/harness/common/archive_members.py (pure Python, no simulator).

Run: python3 -I sim/harness/common/test_archive_members.py
"""
from __future__ import annotations

import gzip
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import archive_members as am  # noqa: E402

ARRAY = HERE.parent.parent / "array/records"
# Every array campaign envelope checked in with its member reports: the Monte Carlo
# pilot and the deterministic signoff campaign, whose control failed electrically
# with a usable report (status error, exit 4).
ENVELOPES = {
    ARRAY / "20261208T102955Z/reports/write_mc.json": {
        ".req_wmc_main.json": "main", "request.json": "negctl", ".req_wmc_repeat.json": "repeat"},
    ARRAY / "20261213T011450Z/reports/campaign.json": {
        "request_paired_trip_tt.json": "paired_trip_tt", "request_paired_trip_fs.json": "paired_trip_fs",
        "request_paired_fine_tt.json": "paired_fine_tt", "request_paired_fine_fs.json": "paired_fine_fs",
        "request_negctl_write.json": "negctl_write", "request_write_grid.json": "write_grid",
        "request_access_grid.json": "access_grid"},
}
MAPPING = {"request_a.json": "grid", "request_b.json": "negctl"}


def _refused(fn, *args) -> str:
    try:
        fn(*args)
    except SystemExit as e:
        return str(e)
    raise AssertionError("not refused")


def _member(request: str, report, **fields) -> dict:
    return {"request": request, "status": "pass", "exit_code": 0, "report": str(report) if report else None,
            "error": None, **fields}


def _redirected(envelope: Path, scratch: Path, mapping: dict[str, str]) -> Path:
    """The archived envelope with each scratch report pointer aimed at the archived payload."""
    env = json.loads(envelope.read_text())
    for m in env["requests"]:
        m["report"] = str(scratch / f"{mapping[Path(m['request']).name]}.json")
    path = scratch / f"{envelope.stem}.json"
    path.write_text(json.dumps(env))
    return path


def _settlement(tmp: Path) -> tuple[Path, Path, list[dict]]:
    """Scratch reports a.json and b.json for request_a.json and request_b.json; an empty output dir."""
    scratch, out = tmp / "scratch", tmp / "out"
    scratch.mkdir()
    out.mkdir()
    for name in ("a", "b"):
        (scratch / f"{name}.json").write_text(json.dumps({"member": name}))
    members = [_member("/x/requests/request_a.json", scratch / "a.json"),
               _member("/x/requests/request_b.json", scratch / "b.json")]
    return scratch, out, members


def test_archived_envelopes_replay_byte_for_byte():
    with tempfile.TemporaryDirectory() as d:
        scratch = Path(d)
        for envelope, mapping in ENVELOPES.items():
            for name in mapping.values():
                (scratch / f"{name}.json").write_bytes(gzip.open(envelope.parent / f"{name}.json.gz", "rb").read())
            out = scratch / envelope.stem
            out.mkdir()
            written = am.archive_members(_redirected(envelope, scratch, mapping), out, mapping)
            assert sorted(p.name for p in written) == sorted(f"{n}.json.gz" for n in mapping.values())
            for name in mapping.values():
                archived = gzip.open(envelope.parent / f"{name}.json.gz", "rb").read()
                assert gzip.open(out / f"{name}.json.gz", "rb").read() == archived, name
    campaign = json.loads((ARRAY / "20261213T011450Z/reports/campaign.json").read_text())["requests"]
    [control] = [m for m in campaign if Path(m["request"]).name == "request_negctl_write.json"]
    assert control["status"] == "error" and control["exit_code"] == 4 and not control["error"] and control["report"]


def test_archives_each_member_under_its_name_including_an_electrical_failure():
    with tempfile.TemporaryDirectory() as d:
        scratch, out, members = _settlement(Path(d))
        members[1].update(status="error", exit_code=4)
        envelope = scratch / "set.json"
        envelope.write_text(json.dumps({"schema_version": 1, "status": "error", "requests": members}))
        written = am.archive_members(envelope, out, MAPPING)
        assert [p.name for p in written] == ["grid.json.gz", "negctl.json.gz"]
        for name, member in zip(("grid", "negctl"), members):
            assert gzip.open(out / f"{name}.json.gz", "rt").read() == Path(member["report"]).read_text()


def test_refuses_an_ambiguous_envelope_before_replacing_any_archive():
    a, b = "request_a.json", "request_b.json"
    with tempfile.TemporaryDirectory() as d:
        scratch, out, [m_a, m_b] = _settlement(Path(d))
        extra = _member("/x/requests/request_b.json", scratch / "a.json")
        prefixed = "/x/requests/bad-prefix-request_b.json"
        cases = [
            (f"missing batch report for {b}", [m_a]),
            (f"missing batch report for {a}", [m_b]),
            (f"duplicate batch members for {b}", [m_a, m_b, extra]),
            (f"unexpected batch member(s): bad-prefix-{b}", [m_a, m_b, {**extra, "request": prefixed}]),
            (f"unexpected batch member(s): bad-prefix-{b}", [m_a, {**m_b, "request": prefixed}]),
            (f"batch report for {b} is unavailable", [m_a, {**m_b, "report": str(scratch / "absent.json")}]),
            (f"/x/requests/{b}: batch_no_capacity", [m_a, {**m_b, "report": None, "error": "batch_no_capacity"}]),
            (f"/x/requests/{b}: no report in the envelope", [m_a, {**m_b, "report": None}]),
        ]
        envelope = scratch / "set.json"
        for message, members in cases:
            shutil.rmtree(out)
            out.mkdir()
            with gzip.open(out / "grid.json.gz", "wt") as f:
                f.write('{"member": "a previous run"}')
            before = {p.name: p.read_bytes() for p in out.iterdir()}
            envelope.write_text(json.dumps({"requests": members}))
            assert message in _refused(am.archive_members, envelope, out, MAPPING), (message, members)
            assert {p.name: p.read_bytes() for p in out.iterdir()} == before, message
        shutil.rmtree(out)
        out.mkdir()
        envelope.write_text(json.dumps({"requests": {"index": 0}}))
        assert "no request list" in _refused(am.archive_members, envelope, out, MAPPING)
        assert not list(out.iterdir())


def test_unreadable_second_report_preserves_archives():
    with tempfile.TemporaryDirectory() as d:
        scratch, out, members = _settlement(Path(d))
        envelope = scratch / "set.json"
        envelope.write_text(json.dumps({"requests": members}))
        (out / "grid.json.gz").write_bytes(gzip.compress(b"previous grid"))
        before = {p.name: p.read_bytes() for p in out.iterdir()}

        # chmod(0) would still allow a privileged test runner to read the report.
        def open_report(path, mode):
            if Path(path) == scratch / "b.json":
                raise PermissionError(path)
            return open(path, mode)

        with patch.object(am, "open", open_report, create=True):
            try:
                am.archive_members(envelope, out, MAPPING)
            except PermissionError as exc:
                assert exc.args == (members[1]["report"],)
            else:
                raise AssertionError("archived an unreadable report")
        assert {p.name: p.read_bytes() for p in out.iterdir()} == before, "recorded archives changed"


def test_mapping_arguments_are_checked():
    with tempfile.TemporaryDirectory() as d:
        scratch, out, members = _settlement(Path(d))
        envelope = scratch / "set.json"
        envelope.write_text(json.dumps({"requests": members}))
        for argv in ([str(envelope)], [str(envelope), str(out)],
                     [str(envelope), str(out), "request_a.json"], [str(envelope), str(out), "=grid"]):
            assert "usage:" in _refused(am.main, argv), argv
        for pairs in (("request_a.json=grid", "request_b.json=grid"),
                      ("request_a.json=grid", "request_a.json=other"),
                      ("request_a.json=sub/grid",), ("dir/request_a.json=grid",)):
            message = _refused(am.main, [str(envelope), str(out), *pairs])
            assert f"malformed or repeated mapping '{pairs[-1]}'" in message, message
        assert not list(out.iterdir())
        envelope.write_text(json.dumps({"requests": [_member("/x/requests/.req_a.json", scratch / "a.json")]}))
        am.main([str(envelope), str(out), ".req_a.json=grid"])
        assert [p.name for p in out.iterdir()] == ["grid.json.gz"]


def test_command_line_exits_zero_and_names_the_refusal_on_stderr():
    with tempfile.TemporaryDirectory() as d:
        scratch, out, members = _settlement(Path(d))
        envelope = scratch / "set.json"
        envelope.write_text(json.dumps({"requests": members}))
        command = [sys.executable, "-I", str(HERE / "archive_members.py"), str(envelope), str(out),
                   "request_a.json=grid", "request_b.json=negctl"]
        done = subprocess.run(command, capture_output=True, text=True)
        assert done.returncode == 0 and not done.stderr, done.stderr
        assert sorted(p.name for p in out.iterdir()) == ["grid.json.gz", "negctl.json.gz"]
        envelope.write_text(json.dumps({"requests": members + [members[1]]}))
        fresh = scratch / "fresh"
        failed = subprocess.run([*command[:4], str(fresh), *command[5:]], capture_output=True, text=True)
        assert failed.returncode == 1 and "duplicate batch members for request_b.json" in failed.stderr
        assert not failed.stdout and not fresh.exists()


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok   {name}")
            except Exception as e:  # noqa: BLE001
                fails += 1
                print(f"FAIL {name}: {e!r}")
    raise SystemExit(1 if fails else 0)
