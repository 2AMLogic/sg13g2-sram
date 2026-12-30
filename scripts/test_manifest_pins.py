#!/usr/bin/env python3
"""Each attestation envelope the signoff manifest cites is pinned at that envelope's input hash.

A re-mint (attest/mint.sh) does not re-point the pin, and a stale pin grades the item
`stale_evidence` in the signoff job. Run: python3 -I scripts/test_manifest_pins.py
"""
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
