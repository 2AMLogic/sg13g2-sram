"""Step 9 checks for the pin-routed macro, relative to the repository root."""

import hashlib
import json
from pathlib import Path

CANDIDATE = Path("layout/sram_256x32/pin-routed")
INPUTS = ("design/macro/macro.spice", "layout/bitcell/generate.py", "layout/sram_256x32/generate.py",
          "layout/sram_256x32/rails_check.py", "layout/sram_256x32/macro.supply.json")


def check_signals(rec):
    """Cross-check the extraction summary against its inputs and the candidate socket."""
    for key, filename in (("gds", "macro.gds"), ("socket", "macro.socket.json"), ("lef", "macro.lef")):
        if set(rec[key]) != {str(CANDIDATE / filename)}:
            raise ValueError(f"unexpected {key} artifact")
    if set(rec["inputs"]) != set(INPUTS):
        raise ValueError("unexpected generator inputs")
    for path, digest in rec["inputs"].items():
        if hashlib.sha256(Path(path).read_bytes()).hexdigest() != digest:
            raise ValueError(f"stale input hash for {path}")

    socket = json.loads((CANDIDATE / "macro.socket.json").read_text())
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
