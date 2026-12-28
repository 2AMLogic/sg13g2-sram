#!/usr/bin/env python3
"""Archive the member reports of a `klt sim --batch-set` envelope into a record.

Usage: python3 -I sim/harness/common/archive_members.py <envelope.json> <report-dir>
           <request-basename>=<archive-name> [<request-basename>=<archive-name> ...]

<envelope.json> is what `klt sim --batch-set` printed (run_klt_set leaves it at
${REC}/reports/<name>.json). Each member names the request it ran and, when the
submit produced one, the report left in the scratch output directory. A member
is matched to its archive name by request basename, exactly
(`request_negctl.json` is not `bad-prefix-request_negctl.json`), and its report
is gzipped to <report-dir>/<archive-name>.json.gz.

The envelope is checked as a whole and all reports are compressed in a staging
directory before any recorded archive is replaced. A member whose submit failed
(`error` set, or no report) is reported with klt's own message. Otherwise the
envelope must hold exactly one member per mapping entry and no other, each with
a report that exists. A member whose run failed electrically but left a report
(`status: error`, a negative control's exit 4) is archived like any other; the
reducers grade it.
"""
from __future__ import annotations

import gzip
import json
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

NAME = Path(__file__).name
USAGE = f"usage: {NAME} <envelope.json> <report-dir> <request-basename>=<archive-name> ..."


def member_reports(members: list[dict], mapping: dict[str, str]) -> dict[str, str]:
    """Archive name -> report path, or SystemExit naming why the envelope cannot be archived."""
    for m in members:
        if m.get("error") or not m.get("report"):
            raise SystemExit(f"{NAME}: {m.get('request')}: {m.get('error') or 'no report in the envelope'}")
    by_basename: dict[str, list[dict]] = {}
    for m in members:
        by_basename.setdefault(Path(m.get("request") or "").name, []).append(m)
    unexpected = sorted(set(by_basename) - set(mapping))
    if unexpected:
        raise SystemExit(f"{NAME}: unexpected batch member(s): {', '.join(unexpected)}")
    reports = {}
    for basename, name in mapping.items():
        matched = by_basename.get(basename, [])
        if not matched:
            raise SystemExit(f"{NAME}: missing batch report for {basename}")
        if len(matched) > 1:
            raise SystemExit(f"{NAME}: duplicate batch members for {basename}: "
                             + ", ".join(str(m.get("request")) for m in matched))
        if not Path(matched[0]["report"]).is_file():
            raise SystemExit(f"{NAME}: batch report for {basename} is unavailable: {matched[0]['report']}")
        reports[name] = matched[0]["report"]
    return reports


def archive_members(envelope: Path, report_dir: Path, mapping: dict[str, str]) -> list[Path]:
    """Replace the recorded archives after every member report has been compressed."""
    members = json.loads(Path(envelope).read_text()).get("requests")
    if not isinstance(members, list):
        raise SystemExit(f"{NAME}: {envelope}: no request list in the batch-set envelope")
    reports = member_reports(members, mapping)
    destinations = []
    with TemporaryDirectory(dir=report_dir, prefix=".archive-") as tmp:
        stage = Path(tmp)
        for name, report in reports.items():
            dest = Path(report_dir) / f"{name}.json.gz"
            with open(report, "rb") as src, gzip.open(stage / dest.name, "wb") as dst:
                shutil.copyfileobj(src, dst)
            destinations.append(dest)
        for dest in destinations:
            (stage / dest.name).replace(dest)
    return destinations


def main(argv: list[str]) -> None:
    if len(argv) < 3:
        raise SystemExit(USAGE)
    envelope, report_dir, pairs = argv[0], Path(argv[1]), argv[2:]
    mapping = {}
    for pair in pairs:
        basename, sep, name = pair.partition("=")
        if (not sep or not basename or not name or Path(basename).name != basename or Path(name).name != name
                or basename in mapping or name in mapping.values()):
            raise SystemExit(f"{NAME}: malformed or repeated mapping '{pair}' ({USAGE})")
        mapping[basename] = name
    archive_members(Path(envelope), report_dir, mapping)


if __name__ == "__main__":
    main(sys.argv[1:])
