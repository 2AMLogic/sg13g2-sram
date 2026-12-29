#!/usr/bin/env python3
"""Compare the pins of macro.v with macro.spice and the LEF.

The Verilog ports are read from the elaborated design (iverilog's ``.port_info``
records), so parameters and port syntax are resolved by the compiler. Pin names,
bus bits and directions must all agree.
"""

import argparse
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
MODEL = os.path.join(HERE, "macro.v")
SPICE = os.path.join(HERE, "macro.spice")
LEF = os.path.join(ROOT, "layout", "sram_256x32", "macro.lef")


def verilog_pins(path):
    """{pin bit: direction} of module ``macro`` in ``path``."""
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "macro.vvp")
        subprocess.run(["iverilog", "-g2012", "-s", "macro", "-o", out, path], check=True)
        with open(out) as f:
            text = f.read()
    pins = {}
    for direction, width, name in re.findall(r'\.port_info \d+ /(\w+) (\d+) "(\w+)"', text):
        bits = [name] if int(width) == 1 else [f"{name}[{i}]" for i in range(int(width))]
        pins.update(dict.fromkeys(bits, direction))
    return pins


def spice_pins(path):
    """{pin: direction} of ``.subckt macro``; directions from the xschem pin comments."""
    with open(path) as f:
        text = f.read()
    text = re.sub(r"\n\+", " ", text)
    header = re.search(r"^\.subckt macro (.*)$", text, re.M)
    if header is None:
        raise ValueError(f"{path}: no '.subckt macro'")
    kinds = {"ipin": "INPUT", "opin": "OUTPUT", "iopin": "INOUT"}
    directions = {name: kinds[kind]
                  for kind, name in re.findall(r"^\*\.(ipin|opin|iopin) (\S+)", text, re.M)}
    return {name: directions.get(name) for name in header[1].split()}


def lef_pins(path):
    """{pin: direction} of the LEF macro ``macro``."""
    with open(path) as f:
        text = f.read()
    if not re.search(r"^MACRO macro\s*$", text, re.M):
        raise ValueError(f"{path}: no 'MACRO macro'")
    pins = {}
    for name, body in re.findall(r"^\s*PIN (\S+)$(.*?)^\s*END \1$", text, re.M | re.S):
        direction = re.search(r"DIRECTION (\w+)", body)
        pins[name] = direction[1] if direction else None
    return pins


def differences(model, other, label):
    errors = [f"{p}: in the model, not in {label}" for p in sorted(model.keys() - other.keys())]
    errors += [f"{p}: in {label}, not in the model" for p in sorted(other.keys() - model.keys())]
    errors += [f"{p}: {model[p]} in the model, {other[p]} in {label}"
               for p in sorted(model.keys() & other.keys()) if model[p] != other[p]]
    return errors


def check(model=MODEL, spice=SPICE, lef=LEF):
    pins = verilog_pins(model)
    return (differences(pins, spice_pins(spice), "macro.spice")
            + differences(pins, lef_pins(lef), "the LEF"))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--spice", default=SPICE)
    parser.add_argument("--lef", default=LEF)
    args = parser.parse_args()
    errors = check(args.model, args.spice, args.lef)
    for error in errors:
        print(f"FAIL: {error}")
    if not errors:
        print("PASS: macro.v pins match macro.spice and the LEF")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
