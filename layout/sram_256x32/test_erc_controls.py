"""Negative controls: the ``klt erc`` supply spec must have teeth (issue #229).

Runs the two single-defect variants of the committed ``macro.gds`` built by
``erc_controls.py`` through ``klt erc`` and asserts each produces exactly its
injected finding, against the as-built baseline read from the committed report
``layout/reports/erc-macro.json`` (append-only evidence -- a layout change
mints a new report and the baseline follows it):

* **severed** (VSS Metal5 trunk cut once): ``erc.unconnected_net`` island count
  for VSS rises by exactly one (the rail network splits in two; both halves
  stay labelled, so nothing goes unlabelled), VDD is untouched and no tie goes
  missing -- the control differs from as-built by the cut and nothing else.
* **no_tie** (bitcell n-well tie removed): ``erc.missing_tie`` fires on
  ``nwell_vdd`` (the array's merged n-well bands have no tap left), while the
  VDD/VSS island counts stay at the as-built values.

The unmodified macro's own expectations (two ``erc.unconnected_net`` findings,
no short, no missing tie, nothing unlabelled) are asserted from the committed
report first, so a regenerating drift cannot silently defang the controls.

    cd layout/sram_256x32 && uv run --with pytest --with klayout pytest -q test_erc_controls.py

Uses ``klt`` on PATH only when its ``--version`` equals the pin (CI installs the
pinned ``klayout-tools``); otherwise falls back to ``uvx --from
klayout-tools==<pin>``; fails with a message naming the pin if neither exists.
"""

import json
import os
import re
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)

import erc_controls  # noqa: E402
import generate as g  # noqa: E402
import supply_spec  # noqa: E402

def _pinned_klt_version() -> str:
    """The klt version the committed report was minted with (its provenance)."""
    with open(os.path.join(ROOT, ".github", "workflows", "signoff.yml")) as f:
        m = re.search(r'^\s*KLT_VERSION:\s*"([^"]+)"', f.read(), re.M)
    assert m, "KLT_VERSION not found in signoff.yml"
    return m.group(1)


def _resolve_klt() -> list:
    """Launcher for exactly the pinned klt, never an arbitrary PATH klt.

    Uses ``klt`` on PATH only when its ``--version`` reports the pin; otherwise
    ``uvx --from klayout-tools==<pin> klt``. Fails with one legible line naming
    the pin and what was searched when neither is available.
    """
    pin = _pinned_klt_version()
    searched = []
    klt = shutil.which("klt")
    if klt:
        try:
            out = subprocess.run([klt, "--version"], capture_output=True, text=True, timeout=60)
            reported = out.stdout + out.stderr
        except (OSError, subprocess.SubprocessError) as e:
            reported = ""
            searched.append(f"{klt} (--version failed: {e})")
        else:
            if re.search(rf"(?<![\w.]){re.escape(pin)}(?![\w.])", reported):
                return [klt]
            searched.append(f"{klt} (reports {reported.strip()!r})")
    else:
        searched.append("klt on PATH (not found)")
    uvx = shutil.which("uvx")
    if uvx:
        return [uvx, "--from", f"klayout-tools=={pin}", "klt"]
    searched.append("uvx on PATH (not found)")
    pytest.fail(
        f"need klayout-tools=={pin} (KLT_VERSION in signoff.yml) but no launcher found; "
        f"searched: {'; '.join(searched)}. Install that pin or uv.",
        pytrace=False,
    )


KLT = None  # resolved lazily by _klt() so import/collect never needs a launcher


def _klt() -> list:
    global KLT
    if KLT is None:
        KLT = _resolve_klt()
    return KLT

SPEC = os.path.join(HERE, "macro.supply.json")
AS_BUILT_REPORT = os.path.join(ROOT, "layout", "reports", "erc-macro.json")


def _run_erc(gds: str) -> dict:
    proc = subprocess.run(
        _klt() + [
            "erc", gds, SPEC,
            "--top", "macro", "--deck", "sg13g2",
            "--findings-only", "--compact", "--omit-antenna-tables",
            "--format", "json",
        ],
        capture_output=True,
        text=True,
    )
    # 3 = erc findings present (the expected verdict for every run here);
    # 0 = clean. Anything else (or no JSON) is a tool failure, not a verdict.
    assert proc.returncode in (0, 3), f"klt erc exited {proc.returncode}: {proc.stderr}"
    return json.loads(proc.stdout)


def _islands(report: dict, net: str) -> int:
    return next(n["matched_islands"] for n in report["nets"] if n["name"] == net)


def _unlabelled(report: dict, net: str) -> int:
    return next(n["unlabelled_islands"] for n in report["nets"] if n["name"] == net)


@pytest.fixture(scope="module")
def variant_dir(tmp_path_factory) -> str:
    outdir = str(tmp_path_factory.mktemp("erc-variants"))
    erc_controls.build_variants(g.GDS_PATH, outdir)
    return outdir


@pytest.fixture(scope="module")
def as_built() -> dict:
    with open(AS_BUILT_REPORT) as f:
        return json.load(f)


def test_as_built_report_is_the_expected_honest_result(as_built):
    """Two unconnected-net findings (rail network + un-joined boundary pin square per
    supply; periphery supply S/D pads joined in #231), no short, no missing tie,
    nothing unlabelled."""
    assert as_built["erc_status"] == "violations"
    rules = [f["rule"] for f in as_built["erc_findings"]]
    assert rules == ["erc.unconnected_net", "erc.unconnected_net"]
    assert {f["net"] for f in as_built["erc_findings"]} == {"VDD", "VSS"}
    # exactly two islands per supply: the connected internal rail network and the
    # detached Metal2 boundary pin square (#108); zero isolated Metal1 D/S islands
    for net in ("VDD", "VSS"):
        assert _islands(as_built, net) == 2
        assert _unlabelled(as_built, net) == 0
    for f in as_built["erc_findings"]:
        assert [isl["layer"] for isl in f["islands"]] == ["metal4", "metal2"]
    for cov in ("skipped", "inapplicable"):
        assert as_built["erc_coverage"][cov] == []


def test_supply_spec_is_current():
    """macro.supply.json is byte-for-byte the output of supply_spec.py (derived
    from the generator constants), never hand-edited: the same read-only check
    verify.sh step 12 and generate-erc-macro.sh run."""
    reason = supply_spec.stale_reason()
    assert reason is None, reason


def test_supply_spec_regeneration_emits_the_committed_bytes(tmp_path, monkeypatch):
    """The no-argument command still emits exactly the committed bytes, final
    newline included, and the read-only check accepts what it wrote."""
    out = tmp_path / "macro.supply.json"
    monkeypatch.setattr(supply_spec, "SPEC_PATH", str(out))
    monkeypatch.setattr(sys, "argv", ["supply_spec.py"])
    supply_spec.main()
    with open(SPEC, "rb") as f:
        assert out.read_bytes() == f.read()
    assert supply_spec.stale_reason(str(out)) is None


def _rename_a_net(path):
    path.write_bytes(path.read_bytes().replace(b'"net": "VDD"', b'"net": "VDD_EDIT"'))


def _append_a_newline(path):
    path.write_bytes(path.read_bytes() + b"\n")


def _remove(path):
    path.unlink()


@pytest.mark.parametrize(
    "mutate", [_rename_a_net, _append_a_newline, _remove], ids=["net_name", "whitespace", "missing"]
)
def test_stale_spec_fails_the_check_and_is_left_as_found(tmp_path, monkeypatch, capsys, mutate):
    """A changed net, an extra newline and a missing file each make ``--check``
    exit 1 naming the regeneration command, and none is rewritten or recreated."""
    stale = tmp_path / "macro.supply.json"
    shutil.copyfile(SPEC, stale)
    mutate(stale)
    as_found = stale.read_bytes() if stale.exists() else None

    monkeypatch.setattr(supply_spec, "SPEC_PATH", str(stale))
    monkeypatch.setattr(sys, "argv", ["supply_spec.py", "--check"])
    with pytest.raises(SystemExit) as e:
        supply_spec.main()

    assert e.value.code == 1
    assert "uv run --with klayout python3 layout/sram_256x32/supply_spec.py" in capsys.readouterr().err
    assert (stale.read_bytes() if stale.exists() else None) == as_found


def test_supply_spec_rejects_an_unknown_argument_without_writing(tmp_path, monkeypatch):
    """A mistyped flag must not fall through to the regenerate mode."""
    out = tmp_path / "macro.supply.json"
    monkeypatch.setattr(supply_spec, "SPEC_PATH", str(out))
    monkeypatch.setattr(sys, "argv", ["supply_spec.py", "--chek"])
    with pytest.raises(SystemExit) as e:
        supply_spec.main()
    assert e.value.code == 2
    assert not out.exists()


def test_severed_trunk_is_one_more_vss_island(variant_dir, as_built):
    report = _run_erc(os.path.join(variant_dir, "macro-severed.gds"))
    assert _islands(report, "VSS") == _islands(as_built, "VSS") + 1
    assert _islands(report, "VDD") == _islands(as_built, "VDD")
    # the severed rail must produce the VSS finding itself, not only a count delta
    vss = [
        f for f in report["erc_findings"]
        if f["rule"] == "erc.unconnected_net" and f.get("net") == "VSS"
    ]
    assert vss, "the severed VSS trunk must produce an erc.unconnected_net finding on VSS"
    assert not [f for f in report["erc_findings"] if f["rule"] == "erc.missing_tie"]
    for net in ("VDD", "VSS"):
        assert _unlabelled(report, net) == 0


def test_removed_bitcell_tie_is_a_missing_tie(variant_dir, as_built):
    report = _run_erc(os.path.join(variant_dir, "macro-no-tie.gds"))
    missing = [f for f in report["erc_findings"] if f["rule"] == "erc.missing_tie"]
    assert missing, "the removed bitcell n-well tie must produce erc.missing_tie"
    assert {f["layer"] for f in missing} == {"nwell_vdd"}
    assert {f["net"] for f in missing} == {"VDD"}
    # the defect is isolated: the supply island picture is the as-built one
    assert _islands(report, "VDD") == _islands(as_built, "VDD")
    assert _islands(report, "VSS") == _islands(as_built, "VSS")


def test_tie_contact_without_diffusion_is_a_missing_tie(variant_dir, as_built):
    """A Cont (with its metal) over no Activ is not a body tie."""
    report = _run_erc(os.path.join(variant_dir, "macro-no-activ.gds"))
    missing = [f for f in report["erc_findings"] if f["rule"] == "erc.missing_tie"]
    assert missing, "a tie Cont without Activ must produce erc.missing_tie"
    assert {f["layer"] for f in missing} == {"nwell_vdd"}
    assert {f["net"] for f in missing} == {"VDD"}
    assert _islands(report, "VDD") == _islands(as_built, "VDD")
    assert _islands(report, "VSS") == _islands(as_built, "VSS")
