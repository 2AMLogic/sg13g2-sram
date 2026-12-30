#!/usr/bin/env python3
"""Each attestation envelope the signoff manifest cites is pinned at that envelope's input hash.

A re-mint (attest/mint.sh) does not re-point the pin, and a stale pin grades the item
`stale_evidence` in the signoff job.

Item 11's ERC and LVS citations must also describe one layout: the grader pins each
report on its own, so it accepts an ERC of one GDS next to an LVS of another.
`lvs_macro.py check` (also in the signoff job) checks the record read here against the
files on disk. Run: python3 -I scripts/test_manifest_pins.py
"""
import hashlib
import json
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

manifest = json.loads((REPO / "manifests/sg13g2-sram.json").read_text())
stale = []
# Item 11 is compound: its entry is a list of citations.
citations = [
    (item, cited)
    for item, entry in manifest["evidence"].items()
    for cited in (entry if isinstance(entry, list) else [entry])
]
for item, cited in citations:
    if not cited["file"].startswith("attest/"):
        continue
    envelope = json.loads((REPO / cited["file"]).read_text())
    actual = envelope["provenance"]["input"]["content_hash"]
    if cited["content_hash"] != actual:
        stale.append(f'item {item}: manifest pins {cited["content_hash"]}, {cited["file"]} has {actual}')
assert not stale, "bump manifests/sg13g2-sram.json and regenerate the signoff record:\n" + "\n".join(stale)
print("ok manifest pins match their envelopes")

LVS_RECORD = "layout/reports/lvs-macro-record.json"


def item11_problems(evidence, record):
    """Why items 4 and 11 do not cite one extraction's GDS and netlist ([] if they do)."""
    lvs, cited = evidence["4"], evidence["11"]
    if not isinstance(cited, list) or len(cited) != 2 or cited.count(lvs) != 1:
        return ["item 11 must cite item 4's LVS citation and one ERC report"]
    erc = next(c for c in cited if c != lvs)
    problems = []
    lvs_sha = hashlib.sha256((REPO / lvs["file"]).read_bytes()).hexdigest()
    if record["inputs_and_outputs"].get(lvs["file"]) != lvs_sha:
        problems.append(f'{lvs["file"]} is not the LVS report recorded in {LVS_RECORD}')
    for name, citation, side in (("ERC", erc, "layout_sha256"), ("LVS", lvs, "netlist_sha256")):
        expected = "sha256:" + record["extraction"][side]
        actual = json.loads((REPO / citation["file"]).read_text())["provenance"]["input"]["content_hash"]
        if actual != expected:
            problems.append(f'{name} {citation["file"]} read {actual}, extraction {side} is {expected}')
        if citation["content_hash"] != expected:
            problems.append(f'{name} pin {citation["content_hash"]}, extraction {side} is {expected}')
    return problems


record = json.loads((REPO / LVS_RECORD).read_text())
problems = item11_problems(manifest["evidence"], record)
assert not problems, "item 11 evidence is not one layout:\n" + "\n".join(problems)

# Negative control: a clean ERC of another committed stream, correctly pinned, must fail.
other = "layout/reports/erc-macro-signals-native.json"
mixed_erc = {
    "file": other,
    "content_hash": json.loads((REPO / other).read_text())["provenance"]["input"]["content_hash"],
}
mixed = dict(manifest["evidence"], **{"11": [mixed_erc, manifest["evidence"]["4"]]})
assert item11_problems(mixed, record), "item 11 check accepted a mixed-layout ERC/LVS pair"
print("ok item 11 cites one layout; a mixed-layout pair is rejected")
