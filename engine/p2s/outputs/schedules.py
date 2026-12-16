"""Member schedules (columns and footings grouped into types) and CSV writers."""
from __future__ import annotations

import csv
import re


def natural(s: str):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", str(s))]


def _order(job):
    return [lv.name for lv in job.project.levels]


def column_size_text(d: dict) -> str:
    """'300 x 450' for a rectangular column, 'D 450' for a circular one (b = d = the diameter)."""
    return f"D {d['b']:.0f}" if d.get("circle") else f"{d['b']:.0f} x {d['d']:.0f}"


def columns(job) -> dict:
    order = _order(job)
    z = {lv.name: lv.z for lv in job.project.levels}
    per = {}
    for cd in job.columns.values():
        per.setdefault(cd["id"], []).append(cd)
    types, sig_to_type, col_type = [], {}, {}
    for cid in sorted(per, key=natural):
        rows = sorted(per[cid], key=lambda d: order.index(d["level"]))
        sig = tuple((d["level"], d["b"], d["d"], d["text"]["main"], d["text"]["ties"]) for d in rows)
        if sig not in sig_to_type:
            name = f"CT{len(types) + 1}"
            sig_to_type[sig] = name
            types.append({
                "type": name, "columns": [], "b": rows[0]["b"], "d": rows[0]["d"],
                "storeys": [{"level": d["level"], "storey": d["storey"],
                             "from": z[d["level"]], "to": z[order[order.index(d["level"]) + 1]],
                             "size": column_size_text(d), "main": d["text"]["main"],
                             "p": round(float(d["p"]), 2), "ties": d["text"]["ties"],
                             "util": round(float(d["util"]), 2), "status": d["status"]} for d in rows],
            })
        t = next(t for t in types if t["type"] == sig_to_type[sig])
        t["columns"].append(cid)
        col_type[cid] = sig_to_type[sig]
    flat = []
    for t in types:
        for s in t["storeys"]:
            flat.append({"type": t["type"], "columns": " ".join(t["columns"]), **{k: s[k] for k in
                         ("storey", "size", "main", "p", "ties", "util", "status")}})
    return {"types": types, "column_type": col_type, "rows": flat}


def beams(job) -> list[dict]:
    order = _order(job)
    rows = []
    for bd in job.beams.values():
        rows.append({"level": bd["level"], "beam": bd["id"], "line": bd["line"],
                     "size": f"{bd['b']:.0f} x {bd['D']:.0f}", "clear_span": round(float(bd["Lc"])),
                     "bottom": bd["text"]["bottom"], "top_cont": bd["text"]["top_cont"],
                     "top_left": bd["text"]["top_L"], "top_right": bd["text"]["top_R"],
                     "stirrups_end": bd["text"]["stir_end"], "stirrups_mid": bd["text"]["stir_mid"],
                     "end_zone": round(float(bd["end_zone"])), "util": round(float(bd["util"]), 2),
                     "status": bd["status"]})
    rows.sort(key=lambda r: (order.index(r["level"]), natural(r["beam"])))
    return rows


def slabs(job) -> list[dict]:
    order = _order(job)
    plabel = {p.id: p.label for p in job.scheme.panels}
    rows = []
    for s in job.slabs:
        st = s["steel"]
        if s["kind"] == "cantilever":
            bx = by = "-"
            tx = st.get("top_main", "-") if s.get("edge") in ("W", "E") else st.get("dist", "-")
            ty = st.get("top_main", "-") if s.get("edge") in ("N", "S") else st.get("dist", "-")
        elif s.get("flat"):                                 # flat slab: column strip / middle strip, by direction
            fx, fy = s["flat"]["x"], s["flat"]["y"]
            def top(ax):
                cs = max(ax["cs"]["neg"], key=lambda t: t["area"])["spec"]
                ms = max(ax["ms"]["neg"], key=lambda t: t["area"])["spec"]
                return f"CS {cs}; MS {ms}"
            bx, by = (f"CS {fx['cs']['pos']['spec']}; MS {fx['ms']['pos']['spec']}",
                      f"CS {fy['cs']['pos']['spec']}; MS {fy['ms']['pos']['spec']}")
            tx, ty = top(fx), top(fy)
        else:
            bx, by = st.get("x_mid", "-"), st.get("y_mid", "-")
            tx, ty = st.get("x_sup", "-"), st.get("y_sup", "-")
            extra = [f"{k[5:]}: {v}" for k, v in st.items() if k.startswith("cant_")]
            if extra:
                ty = f"{ty}; balcony edge {', '.join(extra)}"
        rows.append({"level": s["level"], "panel": s["id"], "label": s.get("label") or plabel.get(s["id"], ""), "kind": s["kind"],
                     "lx": round(float(s["lx"])), "ly": round(float(s["ly"])), "thickness": round(float(s["D"])),
                     "case": s["case"], "bottom_x": bx, "bottom_y": by, "top_x": tx, "top_y": ty,
                     "status": s["status"]})
    rows.sort(key=lambda r: (order.index(r["level"]), natural(r["panel"])))
    return rows


def _footing_size(f) -> str:
    """The size column of the footing schedule: pads and rectangles L x B x D; others say what they are."""
    t, d = f.get("type", "fdn.isolated.pad"), f.get("detail") or {}
    if t == "fdn.strap" and f.get("strap"):
        (a1, b1), (a2, b2), s = d["pad1"], d["pad2"], f["strap"]
        return (f"pads {a1 * 1000:.0f} x {b1 * 1000:.0f} and {a2 * 1000:.0f} x {b2 * 1000:.0f} x {f['D']:.0f}; "
                f"strap {s['b'] * 1000:.0f} x {s['D']:.0f}")
    if t == "fdn.combined.trapezoidal" and d:
        return f"trapezoid {d['length'] * 1000:.0f} long, {d['B0'] * 1000:.0f} to {d['B1'] * 1000:.0f} wide x {f['D']:.0f}"
    if t == "fdn.pile.cap" and d.get("piles"):
        pg = d["piles"]
        return f"cap {f['Bx'] * 1000:.0f} x {f['By'] * 1000:.0f} x {f['D']:.0f}; {pg['n']} bored piles {pg['D']:.0f} mm x {pg['L']:.1f} m"
    return f"{f['Bx'] * 1000:.0f} x {f['By'] * 1000:.0f} x {f['D']:.0f}"


def footings(job) -> dict:
    types, sig_to_type = [], {}
    for f in sorted(job.footings, key=lambda f: natural(f["id"])):
        kind = f.get("type", "fdn.isolated.pad")
        # pads of one size and steel share a type; a combined or strap footing is its own type
        sig = (f["Bx"], f["By"], f["D"], f["bars_x"], f["bars_y"]) if kind == "fdn.isolated.pad" else ("footing", f["id"])
        if sig not in sig_to_type:
            sig_to_type[sig] = f"FT{len(types) + 1}"
            types.append({"type": sig_to_type[sig], "kind": kind, "footings": [], "columns": [],
                          "size": _footing_size(f),
                          "Bx": f["Bx"], "By": f["By"], "D": f["D"],
                          "bars_x": f["bars_x"], "bars_y": f["bars_y"], "status": "ok"})
        t = next(t for t in types if t["type"] == sig_to_type[sig])
        t["footings"].append(f["id"])
        t["columns"] += f.get("columns") or [f["column"]]
        if f["status"] != "ok":
            t["status"] = f["status"]
    rows = [{"type": t["type"], "footings": " ".join(t["footings"]), "columns": " ".join(t["columns"]),
             "size": t["size"], "bars_x": t["bars_x"], "bars_y": t["bars_y"], "status": t["status"]} for t in types]
    return {"types": types, "footing_type": {fid: t["type"] for t in types for fid in t["footings"]}, "rows": rows}


def punching(job) -> list[dict]:
    """Punching shear at the columns of flat slabs, one row per column and level (empty when the building has none)."""
    order = _order(job)
    rows = []
    for level, cols in (getattr(job.model, "flat", {}) or {}).get("punch", {}).items():
        for cid, r in cols.items():
            lk = r["links"]
            rows.append({"level": level, "column": cid, "position": r["position"], "support": f"{r['support'][0]:.0f} x {r['support'][1]:.0f}",
                         "drop": round(float(r["drop"])), "d": round(float(r["d"])), "V_kN": round(float(r["V"])),
                         "stress": round(float(r["tau"]), 2), "allowed": round(float(r["ks_tc"]), 2),
                         "shear_reinforcement": (f"{lk['Asv']:.0f} mm2 on {lk['lines']} perimeters to {lk['reach']:.0f} mm"
                                                 if lk else "none"),
                         "status": "ok" if r["ok"] else "fail"})
    rows.sort(key=lambda r: (order.index(r["level"]), natural(r["column"])))
    return rows


def build(job) -> dict:
    out = {"columns": columns(job), "beams": beams(job), "slabs": slabs(job), "footings": footings(job)}
    pun = punching(job)
    if pun:
        out["punching"] = pun
    return out


def write_csv(path, rows: list[dict]):
    if not rows:
        open(path, "w").close()
        return
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
