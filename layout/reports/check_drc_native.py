"""Verify native DRC evidence against the current layouts and displaced bitcell."""

import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from drc_native_negative_control import main as displace_contact


def check_reports(out, historical, macro):
    designs = {
        "macro": macro,
        "bitcell": "layout/bitcell/sg13g2_sram_bitcell_6t.gds",
        "tile2x2": "layout/bitcell/sg13g2_sram_bitcell_tile2x2.gds",
    }
    digests = {name: hashlib.sha256(Path(gds).read_bytes()).hexdigest() for name, gds in designs.items()}
    with TemporaryDirectory() as scratch:
        control = Path(scratch) / "bitcell_cnt_f.gds"
        displace_contact(designs["bitcell"], str(control))
        digests["negctl"] = hashlib.sha256(control.read_bytes()).hexdigest()

    for deck in ("main", "maximal"):
        reference = json.loads(Path(f"{historical}-{deck}-macro.json").read_text())["provenance"]["deck"]
        categories = Path(f"{historical}-{deck}.categories.txt").read_text().splitlines()
        for name, digest in digests.items():
            if name == "negctl" and deck == "main":
                continue
            path = Path(f"{out}-{deck}-{name}.json")
            report = json.loads(path.read_text())
            coverage = report["coverage_assertion"]
            prov = report["provenance"]
            if (report["engine"] != "klayout" or prov["deck"]["content_hash"] != reference["content_hash"]
                    or prov["deck"].get("tree", {}).get("content_hash") != reference.get("tree", {}).get("content_hash")
                    or prov["deck"]["options"] != reference["options"] or not coverage["satisfied"]
                    or sorted(coverage["expected_names"]) != sorted(categories)
                    or sorted(coverage["observed_names"]) != sorted(categories)
                    or report["coverage"]["nothing_checked"] or report["coverage"]["rules_skipped"]):
                raise ValueError(f"incomplete coverage or unexpected deck in {path}")
            if prov["input"]["content_hash"] != "sha256:" + digest:
                raise ValueError(f"input hash differs from the expected {name} GDS in {path}")
            if name == "negctl":
                if report["status"] != "violations" or not report["rule_counts"].get("Cnt.f"):
                    raise ValueError(f"{path} did not detect the displaced contact")
            elif report["status"] != "clean" or report["violation_count"] or report["rule_counts"]:
                raise ValueError(f"{path} does not record a clean run on {designs[name]}")


if __name__ == "__main__":
    try:
        check_reports(*sys.argv[1:])
    except ValueError as error:
        sys.exit(f"FAIL: {error}")
    print("PASS: native reports match all three layouts, both category sets and the Cnt.f control")
