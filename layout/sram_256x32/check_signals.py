"""Step 9 checks for the pin-routed macro, relative to the repository root."""

import hashlib
import json
from pathlib import Path

CANDIDATE = Path("layout/sram_256x32/pin-routed-native")
ARCHIVE = Path("layout/sram_256x32/pin-routed")
INPUTS = ("design/macro/macro.spice", "layout/bitcell/generate.py", "layout/sram_256x32/generate.py",
          "layout/sram_256x32/rails_check.py", "layout/sram_256x32/macro.supply.json")

# SHA-256 of the five #108 inputs at 8a329550, the revision used for the archived views.
ARCHIVED_INPUTS = {
    "design/macro/macro.spice": "5637521969c90e9dfffbf8fa731f69ec3c2e322f23c4296d739518ff71c221a1",
    "layout/bitcell/generate.py": "39ac9cc61230b26c0fbd7e0a1547a0acd8d0541a93c22a9e55aa1214d6c8df47",
    "layout/sram_256x32/generate.py": "e2f62cd1359309d87c98b3efa624056a83155390985818a9f3e35462f501c65a",
    "layout/sram_256x32/rails_check.py": "af30afac75024fd2e0ed6ed23a7a76b4639b0f269d2d0435cc39cdf8be382d0d",
    "layout/sram_256x32/macro.supply.json": "267a32f1990d349297bcb70cb943fe628e0015578d39181da021275843ec197c",
}


def check_signals(rec, candidate=CANDIDATE):
    """Cross-check the extraction summary against its inputs and the candidate socket."""
    for key, filename in (("gds", "macro.gds"), ("socket", "macro.socket.json"), ("lef", "macro.lef")):
        if set(rec[key]) != {str(candidate / filename)}:
            raise ValueError(f"unexpected {key} artifact")
    expected = ARCHIVED_INPUTS if candidate == ARCHIVE else {
        path: hashlib.sha256(Path(path).read_bytes()).hexdigest() for path in INPUTS
    }
    if rec["inputs"].keys() != expected.keys():
        raise ValueError("unexpected generator inputs")
    for path, digest in expected.items():
        if rec["inputs"][path] != digest:
            raise ValueError(f"stale input hash for {path}")

    socket = json.loads((candidate / "macro.socket.json").read_text())
    points = {p["name"]: [p["x"], p["y"]] for p in socket["pins"]}
    supplies = rec["supply_pins"]
    if set(supplies) != {"VDD", "VSS"}:
        raise ValueError("unexpected supply ports")
    pins = rec["signal_pins"]
    ports = pins["ports"]
    if set(ports) != points.keys() - supplies.keys():
        raise ValueError("signal ports differ from the socket")
    if pins["expected"] != len(ports) or pins["connected"] != len(ports) or len(ports) != 76 or pins["open_or_shorted"]:
        raise ValueError("inconsistent signal pin counts")

    owners = {}
    for name, port in ports.items():
        if port["pin_um"] != points[name]:
            raise ValueError(f"{name} pin differs from the socket")
        cluster = port["pin_cluster"]
        if not port["connected"] or not port["terminals"] or port["terminal_clusters"] != [cluster]:
            raise ValueError(f"{name} does not share one cluster with its terminals")
        owners[name] = cluster
    for name, supply in supplies.items():
        if supply["trunk_probe_um"] != points[name]:
            raise ValueError(f"{name} trunk differs from the socket")
        if not supply["reaches_trunk"] or len(supply["clusters"]) != 1:
            raise ValueError(f"{name} square does not reach its trunk")
        owners[name] = supply["clusters"][0]
    if None in owners.values() or len(set(owners.values())) != len(owners):
        raise ValueError("missing or shared pin cluster")
