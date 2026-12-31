"""Full-array fixtures at the column bench's standby, read and 1 ns write biases."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from access import CELL_NODES, ROOT, word

ap = word.ap
ARRAY_WRITE = ROOT / "sim/array/bench_write.cir"
WL = "WL[45]"
CONTROLS = {"PRE_B": "pre", "WE": "we", WL: "wl"}


def margin_dut(dut, side, drivers):
    """Open the three final driver outputs. All array loads and their RC stay connected."""
    lines = ap._join_continuations(dut.read_text())
    count = 0
    if side == "schematic":
        for i, line in enumerate(lines):
            if line.startswith(("XCTL ", "XDEC ")):
                fields = line.split()
                for signal in (("PRE_B", "WE") if fields[0] == "XCTL" else (WL,)):
                    if fields.count(signal) != 1:
                        raise ValueError(f"ambiguous driver port {signal}")
                    fields[fields.index(signal)] = "pex_unloaded_" + CONTROLS[signal]
                    count += 1
                lines[i] = ap._wrap(" ".join(fields))
    else:
        cuts = {site: (terminal, "pex_unloaded_" + CONTROLS[signal])
                for signal, d in drivers.items() for site, terminal in d["devices"].items()}
        for i, line in enumerate(lines):
            if line.startswith("X"):
                site = lines[i - 1].split()[6]
                if site in cuts:
                    terminal, new = cuts[site]
                    fields = line.split()
                    fields[terminal + 1] = new
                    lines[i] = " ".join(fields)
                    count += 1
    if count != (3 if side == "schematic" else 6):
        raise ValueError(f"unexpected number of opened driver outputs: {count}")
    return "\n".join(lines) + "\n"


def make_bench(kind, header, probes, drivers):
    """Two complete macros for the butterfly lobes or the two loaded write polarities."""
    write = kind == "write"
    lines = [f"* Full macro {kind}, biased at the native driver outputs.", ".option klu",
             ".include margin-dut.spice", "Vdd vdd 0 1.2"]
    if write:
        lines.append(".include trip.spice")
        # Reuse the existing precharge, WL and WE waveforms and standalone trip ladder.
        source = ARRAY_WRITE.read_text().splitlines()
        lines += [s for s in source if s.startswith(("Vppre ", "Vpwl ", "Vpwe "))]
        lines += ["Bpre pre 0 V=v(ppre)*v(vdd)", "Bwl wl 0 V=v(pwl)*v(vdd)", "Bwe we 0 V=v(pwe)*v(vdd)"]
        start = next(i for i, s in enumerate(source) if s.startswith("Vbl0 "))
        lines.extend(s.replace(" bitcell", " trip_reference") for s in source[start:])
    else:
        lines += ["Vu u 0 0", "Bforced forced 0 V=v(u)*v(vdd)", "Vpre pre 0 0", "Vwe we 0 0",
                  "Bwl wl 0 V=" + ("v(vdd)" if kind == "read" else "0")]

    def node(path):
        return probes[path]["storage"] if probes else path

    for copy, tag in enumerate(("c", "d") if write else ("a", "b")):
        x = "x" + tag
        ports = []
        for pin in header:
            if pin in ("VDD", "CEN", "GWEN", "WEN"):
                high = True
            elif pin.startswith("A["):
                high = word.TARGET_ADDR & (1 << int(pin[2:-1]))
            else:
                high = pin.startswith("D[") and write and copy == 1
            ports.append(x + pin if pin.startswith("Q[") else "vdd" if high else "0")
        lines.append(ap._wrap(f"{x} {' '.join(ports)} macro"))
        for name, signal in CONTROLS.items():
            hub = drivers[name]["hub"] if drivers else name
            lines.append(f"E{tag}{signal} {x}.{hub} 0 {signal} 0 1")
        q, qb = [x + "." + node(n) for n in CELL_NODES]
        if write:
            half, half_b = [node(n.replace("xa0", "xa1")) for n in CELL_NODES]
            bit = CELL_NODES[copy]
            bl = probes[bit]["access_bitline"] if probes else f"xs[1].bl{'b' if copy else ''}0"
            lines += [f"E{tag}low low{tag} 0 {x}.{bl} 0 1", f"E{tag}diff diff{tag} 0 {q} {qb} 1",
                      f"E{tag}hs hs{tag} 0 {x}.{half} {x}.{half_b} 1"]
        else:
            driven, sensed = (q, qb) if copy == 0 else (qb, q)
            lines += [f"Eforce{tag} {driven} 0 forced 0 1", f"Esense{tag} sense{tag} 0 {sensed} 0 1"]
        for lane in range(word.N_BITS):
            for pair in range(2):
                base = f"xs[{lane}].xa{pair}."
                for row in range(word.N_ROWS):
                    qp, qbp = f"{base}q[{row}]", f"{base}qb[{row}]"
                    if not write and qp == CELL_NODES[0]:
                        continue
                    high = write and (1 - copy) ^ pair
                    levels = (0.9, 0.3) if high else (0.3, 0.9)
                    prefix = ".ic" if write else ".nodeset"
                    lines.append(f"{prefix} v({x}.{node(qp)})={levels[0]} v({x}.{node(qbp)})={levels[1]}")
                if write:
                    for qname, blname in (("q", "bl"), ("qb", "blb")):
                        path = f"{base}{qname}[45]"
                        bl = probes[path]["bitline"] if probes else f"xs[{lane}].{blname}{pair}"
                        lines.append(f".ic v({x}.{bl})=0.3")
    return "\n".join(lines) + "\n"


def prepare(kind, dut, stage, side, header, probes, drivers, typical):
    stage.mkdir(parents=True, exist_ok=True)
    (stage / "margin-dut.spice").write_text(margin_dut(dut, side, drivers))
    (stage / "bench.cir").write_text(make_bench(kind, header, probes, drivers))
    req = ap.make_request("write" if kind == "write" else "snm", typical, "bench.cir")
    req["options"].update(word.ws._stage_options(word.ws._pdk_pin(ROOT)["release_tag"]))
    req["options"]["timeout_s"] = word.SIMLONG_TIMEOUT_S
    req["batch"].update(image_profile=word.SIMLONG, max_units_per_job=1, max_concurrent_jobs=3)
    if kind == "write":
        trip = (ROOT / "design/bitcell/bitcell.spice").read_text()
        if trip.count(".subckt bitcell ") != 1:
            raise ValueError("expected one standalone trip cell")
        (stage / "trip.spice").write_text(trip.replace(".subckt bitcell ", ".subckt trip_reference "))
        # The original reducer consumes the same fixed samples and 33-point ladder.
        req["measurements"].append(ap._meas("vdd_check", "v(vdd)", "1.95n"))
        for m in req["measurements"]:
            s = m["spice"]
            for tag in ("c", "d"):
                for old, new in ((f"v(x{tag}.q0)-v(x{tag}.qb0)", f"v(diff{tag})"),
                                 (f"v(x{tag}.q1)-v(x{tag}.qb1)", f"v(hs{tag})"),
                                 (f"v(x{tag}.q0)=v(x{tag}.qb0)", f"v(diff{tag})=0")):
                    s = s.replace(old, new)
            m["spice"] = s.replace("v(xc.bl0)", "v(lowc)").replace("v(xd.blb0)", "v(lowd)")
            if m["name"].startswith("tf_"):
                m["on_unreached"] = "null"
    else:
        vectors = ["v(forced)", "v(sensea)", "v(senseb)", "v(vdd)"]
        req["options"].update(waveform_vectors=vectors, save_vectors=vectors + ["v(u)"])
    return req


def reduce(kind, c, vdd):
    if kind == "write":
        samples = ap._meas_dict(c)
        rail = samples.get("vdd_check")
        if ap._num(rail) and abs(rail - vdd) <= word.VDD_TOLERANCE_V:
            result = ap.verdict_write(samples)
        else:
            result = {"pass": False, "error": "missing or incorrect sampled supply"}
        rows = []
        for tag, polarity in (("c", 0), ("d", 1)):
            case = result.get("cases", {}).get(tag, {})
            value = case.get("margin_v")
            status = ("pass" if case.get("pass") else "fail") if "margin_v" in case else "error"
            rows.append({"name": f"write{polarity}_margin_v", "unit": "V", "value": value, "status": status})
        complete = all(r["status"] != "error" for r in rows)
        status = ("pass" if result["pass"] else "fail") if complete else "error"
        rows.append({"name": "write_margin_v", "unit": "V", "value": result.get("write_margin_v"), "status": status})
        return rows, result
    cols = c.get("vectors")
    value = None
    if cols:
        vectors = [cols.get(n, []) for n in ("v(forced)", "v(sensea)", "v(senseb)", "v(vdd)")]
        x, a, b, rail = vectors
        if (len(x) == len(a) == len(b) == len(rail) == 201 and all(ap._num(v) for col in vectors for v in col)
                and all(abs(v - vdd) <= 0.001 for v in rail)
                and all(abs(v - i * vdd / 200) <= 0.001 for i, v in enumerate(x))):
            value, _ = ap.post_common.signed_snm(list(zip(x, a)), list(zip(x, b)))
    status = "error" if not ap._num(value) else "pass" if value > 0 else "fail"
    return [{"name": kind + "_snm_v", "unit": "V", "value": value, "status": status}], {}
