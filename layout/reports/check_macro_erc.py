"""Bind a routed macro's ERC report to its selected GDS and connectivity record."""

import hashlib
import json
from pathlib import Path
import sys


def erc_summary(report):
    supplies = {
        net["name"]: {key: net[key] for key in ("matched_islands", "unlabelled_islands")}
        for net in report["nets"]
    }
    if len(supplies) != len(report["nets"]):
        raise ValueError("duplicate supply in ERC report")
    return {
        "status": report["erc_status"],
        "supplies": supplies,
        "findings": [{"rule": f["rule"], "net": f["net"]} for f in report["erc_findings"]],
    }


def check_erc(gds, report, summary):
    # klt erc --check follows the report's own path. Use the GDS selected by verify.sh.
    digest = hashlib.sha256(gds.read_bytes()).hexdigest()
    if report["provenance"]["input"]["content_hash"] != "sha256:" + digest:
        raise ValueError(f"ERC input hash differs from {gds}")
    if report["file"]["path"] != str(gds):
        raise ValueError(f"ERC input path differs from {gds}")
    actual = erc_summary(report)
    if "status" not in summary:  # the fan-out and joins records predate the status field
        del actual["status"]
    if actual != summary:
        raise ValueError("ERC status, findings or supply islands differ from the macro record")


if __name__ == "__main__":
    gds, report_path, record_path = map(Path, sys.argv[1:])
    report = json.loads(report_path.read_text())
    record = json.loads(record_path.read_text())
    try:
        check_erc(gds, report, record["erc"])
    except ValueError as error:
        sys.exit(f"FAIL: {report_path}: {error}")
