"""Export deterministic SRAM characterization evidence from append-only records."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
from dataclasses import dataclass
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "array"))
from array_post import PROCESS, SUPPLY_V, TEMP_C

GRID = sorted(f"{p}/{v:.3f}V/{t}C" for p, v, t in product(PROCESS, SUPPLY_V, TEMP_C))
TT27 = "mos_tt/1.200V/27C"
CORNER_SETS = {
    "grid": GRID,
    "typical": [TT27],
    "tt25": ["mos_tt/1.200V/25C"],
    "pex": ["mos_ff/1.080V/125C", "mos_fs/1.080V/125C", "mos_sf/1.080V/-40C", TT27],
}
# Logical words x bits of active storage. Only XS[0] is real in the access bench.
ORGANIZATION = {
    "bitcell": ("bitcell", "1x1"),
    "column": ("column", "256x1"),
    "slice": ("macro", "256x1"),
    "full": ("macro", "256x32"),
}
HEADER = (
    "hierarchy",
    "dimensions",
    "configuration",
    "corner",
    "mode",
    "polarity",
    "metric",
    "unit",
    "value",
    "status",
    "detail",
    "trip_v",
    "driver_low_v",
    "source",
    "field",
    "design_revision",
)


@dataclass(frozen=True)
class Metric:
    mode: str
    polarity: str
    name: str
    unit: str
    field: str = ""
    check: str = ""
    # Paths whose truthy value means the observation was never taken (an absent neighbor sample,
    # an unrun unit): the row is `missing`, whatever else the corner carries (#373).
    missing: tuple[str, ...] = ()


CELL_SNM = [Metric(mode, "both eyes", "snm", "V", f"{mode}_snm_v") for mode in ("hold", "read")]
CELL_WRITE = [Metric("write", "0", "trip_level", "V", "write_margin_v")]
CELL_PEX = [
    Metric(mode, polarity, metric, "V", f"measurements.{name}.value", f"measurements.{name}.status")
    for mode, polarity, metric, name in [
        ("hold", "both eyes", "snm", "hold_snm"),
        ("read", "both eyes", "snm", "read_snm"),
        ("write", "0", "trip_level", "write_margin"),
    ]
]
MARGINS = [Metric("write", "worst", "write_margin", "V", "write_margin_v", "pass")]
MARGIN_CROSSINGS = []
ACCESS = []
HALF_SELECT = []
COLUMN_READ = []
COLUMN_WRITE = []
for bit, read_case, write_case in [("0", "b", "c"), ("1", "a", "d")]:
    w = f"cases.{write_case}"
    r = f"cases.{read_case}"
    MARGINS.append(Metric("write", bit, "write_margin", "V", f"{w}.margin_v", f"{w}.pass"))
    MARGIN_CROSSINGS.append(
        Metric("write", bit, "flip_after_wl", "ns", f"{w}.flip_time_ns", f"{w}.flipped_within_pulse")
    )
    ACCESS.extend(
        [
            Metric("read", bit, "clock_to_q", "ns", f"read{bit}_access_ns", f"checks.read{bit}_valid"),
            Metric(
                "write",
                bit,
                "write_completion",
                "ns",
                f"write{bit}_flip_after_clk_ns",
                f"checks.write{bit}_completed",
            ),
        ]
    )
    HALF_SELECT.append(
        Metric(
            "write",
            bit,
            "half_selected_bl_min",
            "V",
            f"hs_unselected_bl_min_write{bit}_v",
            f"hs_unselected_bl_holds_0p6v_write{bit}",
        )
    )
    HALF_SELECT.append(
        Metric(
            "write",
            bit,
            "half_selected_q_minus_qb_after",
            "V",
            f"hs_q_minus_qb_after_write{bit}_v",
            f"checks.hs_retained_write{bit}",
        )
    )
    COLUMN_READ.append(
        Metric(
            "read",
            bit,
            "half_selected_bl_min",
            "V",
            f"{r}.half_selected_bl_min_v",
            f"{r}.checks.unselected_column_bit_lines_hold",
        )
    )
    COLUMN_WRITE.append(
        Metric(
            "write",
            bit,
            "half_selected_bl_min",
            "V",
            f"{w}.half_selected_bl_min_v",
            f"{w}.checks.unselected_column_bit_lines_hold",
        )
    )
    COLUMN_WRITE.append(
        Metric(
            "write", bit, "flip_after_wl", "ns", f"{w}.flip_time_ns", f"{w}.checks.flipped_within_1ns_pulse"
        )
    )

# Full-word readback through the macro port (sim/array/word_readback.py reduce): the observed word
# of the addressed read, and how many of the two preloaded neighbors read back, after each write.
# A neighbor count is not a word: the per-neighbor words are in the record's reads, by cycle.
WORD_READBACK = [
    metric
    for tag, pattern, slug in (("a", "pattern A", "wa_t"), ("b", "complement of A", "wb_t"))
    for metric in (
        Metric("write", pattern, "addressed_word_readback", "word", f"reads.{slug}.observed_word",
               f"stages.{tag}.target_ok", missing=(f"stages.{tag}.target_absent", "unobserved")),
        Metric("write", pattern, "preloaded_neighbor_readback", "words", f"stages.{tag}.neighbors_matched",
               f"stages.{tag}.neighbors_ok", missing=(f"stages.{tag}.neighbors_absent", "unobserved")),
    )
]

# Bind the DUT to the bench. A matching unit, corner or field name conveys no hierarchy.
BENCHES = {
    "cell_snm": ("bitcell", CELL_SNM),
    "cell_write": ("bitcell", CELL_WRITE),
    "cell_pex": ("bitcell", CELL_PEX),
    "column_read": ("column", COLUMN_READ),
    "column_write": ("column", COLUMN_WRITE),
    "column_snm": ("column", [Metric("read", "both eyes", "snm", "V", "read_snm_v", "pass")]),
    "margin": ("column", MARGINS + MARGIN_CROSSINGS),
    "access": ("slice", ACCESS),
    "shared_access": ("slice", ACCESS + HALF_SELECT),
    "word_readback": ("full", WORD_READBACK),
}
# Requirements without a direct measurement have no source or design revision.
MACRO_REQUIREMENTS = (
    CELL_SNM
    + MARGINS
    + ACCESS
    + WORD_READBACK
    + [Metric(f"clock-{phase}", "n/a", "min_pulse_width", "ns") for phase in ("high", "low")]
    + [Metric(mode, "pattern unspecified", "energy_per_access", "J") for mode in ("read", "write")]
    + [Metric("standby", "pattern unspecified", "leakage_power", "W")]
)


def lookup(obj, path):
    for key in path.split("."):
        if not isinstance(obj, dict):
            return None
        obj = obj.get(key)
    return obj


def load_corners(root, source):
    """The old reductions carry no DUT identifier. Bind their bytes to the catalog."""
    path = root / source["source"]
    if not path.is_file():
        return {}, "missing", "record absent"
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != source["sha256"]:
        return {}, "invalid", "record digest differs"
    report = json.loads(data)
    # Nominal column files contain a single corner directly at the top level.
    corners = {}
    for corner in report.get("corners", [report]):
        if source["bench"] == "cell_pex":
            corner["measurements"] = {m["name"]: m for m in corner["measurements"]}
        cid = corner["corner_id"]
        if cid in corners:
            raise ValueError(f"duplicate corner {cid} in {path}")
        corners[cid] = corner
    return corners, "", ""


def measurement(corner, metric):
    value = lookup(corner, metric.field)
    if metric.name == "preloaded_neighbor_readback" and not corner.get("unobserved"):
        # The value counts the post-write reads. Retention also requires both initial reads.
        preload = lookup(corner, "checks.preload_verified")
        if preload is False:
            return value, "failed", "checks.preload_verified"
        if preload is None and lookup(corner, metric.check) is not False and not corner.get("error"):
            return value, "missing", "preload verification absent"
    if any(lookup(corner, path) for path in metric.missing):
        return value, "missing", "sample absent"
    # An error can still have a measured voltage (e.g. the weak-driver control).
    if corner.get("klt_status", "pass") != "pass" or corner.get("error"):
        return value, "failed", corner.get("error") or f"klt_status={corner['klt_status']}"
    if "klt_status" not in corner and "measurements" not in corner:
        return value, "missing", "simulation status absent"
    check = lookup(corner, metric.check) if metric.check else True
    if check in (False, "fail", "error"):
        return value, "failed", metric.check
    if not isinstance(value, (int, float)) or not math.isfinite(value) or check not in (True, "pass"):
        return value, "missing", "measurement or verdict absent"
    if metric.name in ("snm", "trip_level") and value <= 0:
        return value, "failed", "nonpositive margin"
    return value, "measured", ""


def write_table(root, out):
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(HEADER)
    complete = True
    requirements = {"column": CELL_SNM + MARGINS, "slice": ACCESS, "full": MACRO_REQUIREMENTS}
    # Match by actual DUT as well as quantity. A failed or missing catalog row
    # already describes that slot and must survive the join with its own status.
    gaps = {
        (scope, cid, m.mode, m.polarity, m.name): m
        for scope, metrics in requirements.items()
        for cid, m in product(GRID, metrics)
    }
    with (HERE / "sources.csv").open() as catalog:
        for source in csv.DictReader(catalog):
            corners, record_status, reason = load_corners(root, source)
            if record_status:
                print(f"{source['source']}: {reason}", file=sys.stderr)
                complete = False
            scope, metrics = BENCHES[source["bench"]]
            org = ORGANIZATION[scope]
            expected = CORNER_SETS[source["corner_set"]]
            for cid in sorted(corners.keys() | set(expected)):
                corner = corners.get(cid, {})
                for metric in metrics:
                    if source["configuration"] != "weak-driver control":
                        gaps.pop((scope, cid, metric.mode, metric.polarity, metric.name), None)
                    if record_status:
                        value, status, detail = None, record_status, reason
                    elif cid not in expected or not corner:
                        value, status = None, "invalid" if corner else "missing"
                        detail = "unexpected corner" if corner else "requested corner absent"
                        complete = False
                    else:
                        value, status, detail = measurement(corner, metric)
                        if status == "missing":
                            complete = False
                    trip = low = None
                    if metric.name == "write_margin":
                        trip = corner.get("trip_level_v")
                        if metric.polarity != "worst":
                            case = corner.get("cases", {}).get(metric.field.split(".")[1], {})
                            low = case.get("driver_bit_line_low_v")
                    writer.writerow(
                        (
                            *org,
                            source["configuration"],
                            cid,
                            metric.mode,
                            metric.polarity,
                            metric.name,
                            metric.unit,
                            value,
                            status,
                            detail,
                            trip,
                            low,
                            source["source"],
                            metric.field,
                            source["design_revision"],
                        )
                    )

    for (scope, cid, mode, polarity, name), metric in gaps.items():
        writer.writerow(
            (
                *ORGANIZATION[scope],
                "direct",
                cid,
                mode,
                polarity,
                name,
                metric.unit,
                None,
                "missing",
                "no direct measurement",
                None,
                None,
                None,
                None,
                None,
            )
        )
    return complete


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path, default=HERE.parents[1], help="repository root containing the archived records"
    )
    sys.exit(0 if write_table(parser.parse_args().root, sys.stdout) else 1)
