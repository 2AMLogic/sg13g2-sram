#!/usr/bin/env python3
"""Tests for sim/lib/common/post_common.py's negative-control rewrites (pure Python, no simulator).

`weaken` is the one copy of the device-width rewrite behind every negative control and the
write-driver sizing sweep (issue #334); its count is what the run scripts' "matched nothing"
guard is made of, so these tests pin the count, not just the text. `flip_within` is likewise
the one copy of the write verdict's pulse-window rule (issue #337) behind the column and array
reducers: its table pins the helper's own edges, the two benches' tables cover their callers.

Run: python3 -I sim/lib/common/test_post_common.py
"""
from __future__ import annotations

import contextlib
import io
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import post_common  # noqa: E402

REPO = HERE.parent.parent.parent
BITCELL = REPO / "design/bitcell/bitcell.spice"
COLUMN = REPO / "design/column/column.spice"
MACRO = REPO / "design/macro/macro.spice"
SIZING_WIDTHS = ("0.15", "0.3", "0.5", "1.0", "2.0", "3.0")   # run_sizing.sh's default list


def changed(before: str, after: str) -> list[tuple[str, str]]:
    """(before, after) of every line that differs; the rewrites are line-for-line."""
    b, a = before.splitlines(), after.splitlines()
    assert len(a) == len(b), "a rewrite changed the line count"
    return [(x, y) for x, y in zip(b, a) if x != y]


def test_weaken_snm_is_the_beta_cell():
    for path in (BITCELL, COLUMN):
        text = path.read_text()
        beta, n = post_common.weaken(text, "snm")
        assert n == 4, (path, n)
        devs = [(y.split()[0], y.split(" w=")[1].split()[0]) for _, y in changed(text, beta)]
        assert devs == [("XMN0", "0.15u"), ("XMN1", "0.15u"), ("XMN2", "0.60u"), ("XMN3", "0.60u")], path
        assert all(x == y.replace("w=0.15u", "w=0.30u").replace("w=0.60u", "w=0.30u") for x, y in changed(text, beta))


def test_weaken_driver_rewrites_the_four_stack_devices():
    for path in (COLUMN, MACRO):
        text = path.read_text()
        for what in ("write", "access"):
            weak, n = post_common.weaken(text, what)
            assert n == 4, (path, what, n)
            assert [y.split()[0] for _, y in changed(text, weak)] == ["XMNA0", "XMNA1", "XMNB0", "XMNB1"], (path, what)
            assert all(y == x.replace("w=3.0u", "w=0.15u") for x, y in changed(text, weak)), (path, what)


def test_weaken_width_is_used_verbatim_and_the_as_drawn_width_still_counts():
    text = COLUMN.read_text()
    for w in SIZING_WIDTHS:
        sized, n = post_common.weaken(text, "write", w)
        assert n == 4, (w, n)
        assert all(y == x.replace("w=3.0u", f"w={w}u") for x, y in changed(text, sized)), w
    sized, n = post_common.weaken(text, "write", "3.0")
    assert n == 4 and sized == text, "the as-drawn width rewrites four devices to themselves"
    assert " w=0.3u " in post_common.weaken(text, "write", "0.3")[0]


def test_weaken_count_is_zero_unless_every_rewrite_of_the_control_matched():
    cell = BITCELL.read_text()
    pull_downs = r"(?m)^(XMN[01] .*?w=)0\.30u"
    access = r"(?m)^(XMN[23] .*?w=)0\.30u"
    for stale in (re.sub(pull_downs, r"\g<1>0.35u", cell), re.sub(access, r"\g<1>0.35u", cell)):
        out, n = post_common.weaken(stale, "snm")
        assert n == 0 and out != stale, "half a beta cell is not the beta cell"
    for path in (COLUMN, MACRO):
        stale = re.sub(r"(?m)^(XMN[AB][01] .*?w=)3\.0u", r"\g<1>2.0u", path.read_text())
        for what in ("write", "access"):
            out, n = post_common.weaken(stale, what)
            assert n == 0 and out == stale, (path, what)


def test_weaken_rejects_an_unknown_kind():
    try:
        post_common.weaken("XMNA0 a b c d n w=3.0u\n", "driver")
    except ValueError as e:
        assert "driver" in str(e)
    else:
        raise AssertionError("weaken accepted an unknown kind")


def test_cmd_weaken_writes_or_refuses():
    with tempfile.TemporaryDirectory() as d, contextlib.redirect_stderr(io.StringIO()):
        out = Path(d) / "weak.spice"
        assert post_common.cmd_weaken(["weaken", str(COLUMN), str(out), "write"]) == 0
        assert out.read_text() == post_common.weaken(COLUMN.read_text(), "write")[0]
        out.unlink()
        assert post_common.cmd_weaken(["weaken", str(COLUMN), str(out), "write", "--width", "2.0"]) == 0
        assert out.read_text() == post_common.weaken(COLUMN.read_text(), "write", "2.0")[0]
        out.unlink()
        assert post_common.cmd_weaken(["weaken", str(BITCELL), str(out), "write"]) == 3   # no write driver in the cell
        assert not out.exists(), "a rewrite that matched nothing must not be written"
        assert post_common.cmd_weaken(["weaken", str(COLUMN), str(out), "sn"]) == 2
        assert not out.exists()


def test_every_post_processor_exposes_weaken():
    for post in ("array/array_post.py", "column/column_post.py", "bitcell/bitcell_post.py"):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "weak.spice"
            r = subprocess.run([sys.executable, "-I", str(REPO / "sim" / post), "weaken", str(MACRO), str(out), "access"],
                               capture_output=True, text=True)
            assert r.returncode == 0, (post, r.stderr)
            assert out.read_text() == post_common.weaken(MACRO.read_text(), "access")[0], post
            r = subprocess.run([sys.executable, "-I", str(REPO / "sim" / post), "weaken", str(BITCELL), str(out), "write"],
                               capture_output=True, text=True)
            assert r.returncode == 3 and "matched nothing" in r.stderr, (post, r.stderr)


def test_flip_within_is_the_half_open_pulse_from_the_wordline_rise():
    rise, pulse = 1.01, 1.0
    before_rise, at_rise, just_inside, far_edge = 0.95e-9, 1.01e-9, 2.00996e-9, 2.01e-9
    for crossing_s, delay_ns, inside in ((before_rise, -0.06, False), (at_rise, 0.0, True),
                                          (just_inside, 1.0, True), (far_edge, 1.0, False),
                                          (None, None, False)):
        within, delay = post_common.flip_within(crossing_s, rise, pulse)
        assert within is inside and delay == delay_ns, (crossing_s, within, delay)
    edge = far_edge * 1e9
    assert round(just_inside * 1e9 - rise, 4) == round(edge - rise, 4) == pulse, \
        "the record cannot tell the two edges apart: only the unrounded crossing can"
    assert edge - rise < pulse, "the far edge undercuts the pulse: a window checked on the difference would pass it"


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
