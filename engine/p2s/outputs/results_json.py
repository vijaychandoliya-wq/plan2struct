"""One JSON document with everything the viewer and the report need (schema plan2struct/results@2).

results@2 only adds fields to results@1, so a results@1 reader still works. Added on every column,
beam, slab and footing: `type`, `type_label`, `type_source` (user | default | auto) and `type_reason` from
the type registry; `params` (each {value, mode: auto | fixed}); `classification`; `shape` where the member has
one; and `geometry3d`, absolute coordinates in metres, so a viewer can draw any type without knowing it."""
from __future__ import annotations

import datetime as _dt
import json
import math
from dataclasses import asdict, is_dataclass

import numpy as np

from .. import __version__
from .. import types as _types
from ..codes import is456
from ..pipeline import FLAT_LIMITATION, LIMITATIONS, RIB_LIMITATION

SCHEMA = "plan2struct/results@2"


def clean(o, nd: int = 4):
    """numpy / dataclass / tuple -> plain JSON values, floats rounded."""
    if isinstance(o, dict):
        return {str(k): clean(v, nd) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v, nd) for v in o]
    if is_dataclass(o) and not isinstance(o, type):
        return clean(asdict(o), nd)
    if isinstance(o, (bool, np.bool_)):
        return bool(o)
    if isinstance(o, (int, np.integer)):
        return int(o)
    if isinstance(o, (float, np.floating)):
        v = float(o)
        return None if not math.isfinite(v) else round(v, nd)
    if isinstance(o, np.ndarray):
        return clean(o.tolist(), nd)
    return o


def _rect(r):
    return None if r is None else [r.x0, r.y0, r.x1, r.y1]


def _drawings(project):
    out = {}
    for name, p in project.plans.items():
        out[name] = {
            "walls": [{"x1": w.x1, "y1": w.y1, "x2": w.x2, "y2": w.y2, "t": w.t,
                       "openings": [asdict(o) for o in w.openings]} for w in p.walls],
            "labels": [asdict(lb) for lb in p.labels],
            "rects": {k: [_rect(r) for r in v] for k, v in p.rects.items()},
            "warnings": list(p.warnings),
        }
    return out


def _levels(project):
    return [{"name": lv.name, "z": lv.z, "kind": lv.kind, "sheet": lv.sheet_above,
             "storey_height": lv.storey_height_above} for lv in project.levels]


def _typed(job, family: str, mark: str | None = None) -> dict:
    """The member's own type when the user gave it one, else its family's."""
    a = getattr(job, "member_types", {}).get(f"{family}:{mark}") or getattr(job, "types", {}).get(family)
    return a.to_json() if a else {}


def _params(fixed=(), **values) -> dict:
    """Each parameter's value, and whether the engine sized it (auto) or the user set it (fixed)."""
    return {k: {"value": v, "mode": "fixed" if k in fixed else "auto"} for k, v in values.items()}


def _box(x, y, bx, by):
    return [[x - bx / 2, y - by / 2], [x + bx / 2, y - by / 2], [x + bx / 2, y + by / 2], [x - bx / 2, y + by / 2]]


def _circle(x, y, D, n: int = 24):
    return [[x + D / 2 * math.cos(2 * math.pi * k / n), y + D / 2 * math.sin(2 * math.pi * k / n)] for k in range(n)]


def _profile(c, b, d):
    return _circle(c.x, c.y, b) if c.shape == "circle" else _box(c.x, c.y, b, d)


def _columns(job):
    z = {lv.name: lv.z for lv in job.project.levels}
    order = [lv.name for lv in job.project.levels]
    per = {}
    for cd in job.columns.values():
        per.setdefault(cd["id"], []).append(cd)
    out = []
    for c in job.scheme.columns:
        rows = sorted(per.get(c.id, []), key=lambda d: order.index(d["level"]))
        storeys = []
        for d in rows:
            nxt = order[order.index(d["level"]) + 1]
            g = d.get("governing") or (None,) * 5
            storeys.append({
                "level": d["level"], "storey": d["storey"], "z0": z[d["level"]], "z1": z[nxt],
                "b": d["b"], "d": d["d"], "main": d["text"]["main"], "ties": d["text"]["ties"],
                "asc": d["asc"], "p": d["p"], "util": d["util"], "status": d["status"],
                "governing": {"P": g[0], "Mx": g[1], "My": g[2], "combo": g[3], "end": g[4]},
                "Vu": d["Vu"], "tie_detail": d["ties"], "checks": d["checks"], "loading": d.get("loading"),
                **({"joint_shear": d["joint_shear"]} if d.get("joint_shear") else {}),
            })
        slender = []
        for st, d in zip(storeys, rows):
            st["slender"] = bool(is456.is_slender(d["lex"], d["d"]) or is456.is_slender(d["ley"], d["b"]))
            if st["slender"]:
                slender.append(st["level"])
        out.append({"id": c.id, "x": c.x, "y": c.y, "b": c.b, "d": c.d, "reason": c.reason,
                    "storeys": storeys,
                    **_typed(job, "column", c.id),
                    "shape": {"kind": "circle", "D": c.b} if c.shape == "circle" else {"kind": "rect", "b": c.b, "d": c.d},
                    "params": _params(c.fixed, b=c.b) if c.shape == "circle" else _params(c.fixed, b=c.b, d=c.d),
                    "classification": {"slender_storeys": slender},
                    "geometry3d": {"kind": "prism", "storeys": [
                        {"level": st["level"], "z0": st["z0"], "z1": st["z1"],
                         "profile": _profile(c, st["b"] / 1000, st["d"] / 1000)} for st in storeys]}})
    return out


def _continuity(n_spans: int, rows: list) -> str:
    """cantilever and simply supported beams are named so; the rest by their line, as before."""
    kinds = {d.get("support", "continuous") for d in rows}
    if "cantilever" in kinds:
        return "cantilever"
    if "simple" in kinds:
        return "simply supported"
    return "continuous" if n_spans > 1 else "single span"


def _beams(job):
    z = {lv.name: lv.z for lv in job.project.levels}
    order = [lv.name for lv in job.project.levels]
    per = {}
    for bd in job.beams.values():
        per.setdefault(bd["id"], []).append(bd)
    spans = {}
    for bm in job.scheme.beams:
        if bm.line:
            spans[bm.line] = spans.get(bm.line, 0) + 1
    out = []
    for bm in job.scheme.beams:
        rows = sorted(per.get(bm.id, []), key=lambda d: order.index(d["level"]))
        levels = []
        for d in rows:
            levels.append({
                "level": d["level"], "z": z[d["level"]], "b": d["b"], "D": d["D"], "L": d["L"], "Lc": d["Lc"],
                **{k: d["text"][k] for k in ("bottom", "top_cont", "top_L", "top_R", "stir_end", "stir_mid")},
                "end_zone": d["end_zone"], "Mu": d["Mu"], "Vu": d["Vu"], "Tu": d["Tu"], "torsion": d["torsion"],
                "req": d["req"], "prov": d["prov"], "util": d["util"], "section_util": d.get("section_util"), "status": d["status"], "checks": d["checks"],
                **({"pattern": d["pattern"]} if d.get("pattern") else {}),
                **({"flange": d["flange"]} if d.get("flange") else {}),
            })
        out.append({"id": bm.id, "x1": bm.x1, "y1": bm.y1, "x2": bm.x2, "y2": bm.y2, "group": bm.group,
                    "line": bm.line, "on_wall": bm.on_wall, "note": bm.note, "levels": levels,
                    **_typed(job, "beam", bm.id),
                    "shape": {"kind": "rect", "b": bm.b, "D": bm.D},
                    "params": _params(bm.fixed, b=bm.b, D=bm.D),
                    "classification": {"continuity": _continuity(spans.get(bm.line, 0), rows), "role": rows[0].get("role", bm.group) if rows else bm.group,
                                       "role_why": rows[0].get("role_why") if rows else None,
                                       "ends": rows[0]["ends"] if rows else ["rigid", "rigid"]},
                    "geometry3d": {"kind": "beam", "path": [[bm.x1, bm.y1], [bm.x2, bm.y2]],
                                   "levels": [{"level": lv["level"], "z_top": lv["z"], "b": lv["b"] / 1000,
                                               "D": lv["D"] / 1000} for lv in levels]}})
    return out


def _slabs(job):
    keep = ("id", "level", "kind", "label", "x0", "y0", "x1", "y1", "lx", "ly", "D", "case", "edge",
            "steel", "Mu", "wu", "continuity", "status", "checks", "occupancy", "sunk", "steps", "continuous", "flat", "rib")
    plabel = {p.id: p.label for p in job.scheme.panels}
    fixed_t = {p.id for p in job.scheme.panels if p.t is not None}
    z = {lv.name: lv.z for lv in job.project.levels}
    families = getattr(job, "types", {})
    out = []
    for s in job.slabs:
        r = {k: s[k] for k in keep if k in s}
        r["label"] = r.get("label") or plabel.get(s["id"], "")
        a = getattr(job, "member_types", {}).get(f"slab:{s['id']}") or \
            (_types.for_panel(s["kind"], families) if families else None)
        if a:
            r.update(a.to_json())
        case = str(s.get("case", ""))
        r["params"] = _params(("t",) if s["id"] in fixed_t else (), t=s["D"])
        r["classification"] = {"spanning": "cantilever" if s["kind"] == "cantilever" else case.split(",")[0]}
        r["geometry3d"] = {"kind": "slab", "z_top": z[s["level"]], "t": s["D"] / 1000,
                           "poly": [[s["x0"], s["y0"]], [s["x1"], s["y0"]], [s["x1"], s["y1"]], [s["x0"], s["y1"]]]}
        if s.get("flat") and s["flat"].get("drop"):
            r["geometry3d"]["drop"] = s["flat"]["drop"] / 1000
        if s.get("rib"):                                         # the viewer draws a topping and the ribs, not a solid slab
            rb = s["rib"]
            r["geometry3d"]["rib"] = {"kind": rb["kind"], "bw": rb["bw"] / 1000, "s": rb["s"] / 1000, "df": rb["df"] / 1000,
                                      "head": (rb.get("head") or 0.0) / 1000,
                                      "along": s.get("short_along", "X") if rb["kind"] == "oneway" else "both"}
        out.append(r)
    return out


def _punching(job) -> list:
    """Punching shear at each column under a flat slab (IS 456 cl 31.6), by level, in the order of the columns."""
    rows = []
    for level, cols in (getattr(job.model, "flat", {}) or {}).get("punch", {}).items():
        rows += [dict(r) for r in cols.values()]
    return rows


CONVENTIONS = {
    "units": {
        "coordinates": "m (plan x, y; levels z)",
        "columns[].b/d, footings[].Bx/By": "m",
        "columns[].storeys[].b/d, beams[].levels[].b/D/L/Lc, slabs[].lx/ly/D, footings[].D": "mm",
        "forces": "kN", "moments": "kNm", "stresses": "N/mm2", "steel areas": "mm2", "weights": "kg",
    },
    "column_orientation": "b is the size along global X, d along global Y",
    "column_shape": "shape.kind rect has b and d; circle has D, and b = d = D",
    "member_status": "ok | fail | combine (footings) | flagged: the member's type is not designed yet; it was sized by its family's designed type for reference",
    "column_storey_key": "a column storey is keyed by its bottom level; model3d element tags are '<level>:<id>'",
    "opening_position": "openings[].start/end are distances along the wall from (x1, y1)",
    "beam_util": "steel required / provided (governing longitudinal bar group)",
    "beam_section_util": "max(Mu / Mu,lim, tau_v / 0.9 tau_c,max); above 1 = doubly reinforced or near the shear ceiling",
    "column_util": "IS 456 cl 39.6 biaxial interaction ratio at the governing end and combination",
    "check_flags": "checks[].ok false with warn true is an advisory, not a failure",
    "seismic_Q_vs_V": "seismic.<dir>.Q is the equivalent static storey force; storey_shear is the RSA result scaled to VB_design",
    "member_types": "type is a key of /api/catalog; type_source is user, default (project defaults) or auto (chosen by the engine, see type_reason)",
    "params": "params.<name>.value in the member's own units (columns and beams m, slab t and footing D mm, footing Bx/By m); mode auto = sized by the engine, fixed = set by the user",
    "geometry3d": "absolute coordinates in m; prism profiles and boxes are plan polygons, z0/z1 and z_top are levels in m, depth and t in m; "
                  "a footing's box may carry parts (further boxes: the second pad of a strap footing, and the strap beam with role strap)",
    "footings": "one record per footing, under one or more columns: columns lists them, column is the first, id is the footing mark (a group takes the mark of its spec, "
                "or the lowest mark of the footings the engine joined); type is fdn.isolated.pad | fdn.combined.rect | fdn.combined.trapezoidal | fdn.strap | fdn.strip.column | fdn.raft.flat | fdn.pile.cap, with type_source and type_reason saying who chose it and why. "
                "x, y is the centroid of the soil-bearing shape and Bx, By its bounding box in m; outlines are closed plan polygons [[x, y], ...] (one for a pad, a combined or a trapezoidal footing, two for a strap footing: exterior pad first); "
                "strap is null or {x1, y1, x2, y2, b, D} with the centre-line between the column centres, b in m and D in mm; "
                "pressure {q_max, q_min, uniform, combo} is the soil pressure under DL+LL in kN/m2 including 10 % for footing and backfill (uniform: the load resultant is on the centroid, so q_max = q_min); "
                "reactions: strap {R1, R2, e, l, P1, P2} with R1 = P1 l / (l - e) and R2 = P1 + P2 - R1 in kN (e: eccentricity of the exterior column from its pad centroid, l: column spacing), combined: the service load of each column; "
                "bars is {x, y} for a pad and also the structured detail for combined and strap footings; quantities {plan_area, concrete, formwork, pcc_area, excavation_area} in m2 and m3, absent for a pad "
                "(compute it from Bx, By, D); status ok | fail | combine (overlap, plot line, uplift, or not sized: a bigger footing is needed) | flagged; "
                "a pile cap (fdn.pile.cap) has no soil pressure: detail.piles {type, n, D mm, L m, spacing m, layout [{x, y, D, R_service, R_min}], capacity {Qb, Qs, Qu, Qsafe, Tsafe in kN, tip_ok, method}, "
                "lateral {factor T or R, stiffness m, zf m, H_allow kN, behaviour, head}, shaft {n, dia, p, links}, concrete m3, length m} and detail.cap {d, lower, steel, bars, shear, punch, pile_punch}; "
                "reactions.piles lists each pile's service load under DL+LL (R_service the larger over the signs of the moments, R_min the smaller) and quantities add pile_concrete, pile_length and piles; "
                "its shape is {kind pilecap, outline, piles [{x, y, D}]} and its 3D parts include one prism per pile (role pile)",
}


def _strap_box(s):
    """Plan rectangle of a strap beam: its centre-line from column to column, b wide."""
    dx, dy = s["x2"] - s["x1"], s["y2"] - s["y1"]
    n = math.hypot(dx, dy) or 1.0
    ox, oy = -dy / n * s["b"] / 2, dx / n * s["b"] / 2
    return [[s["x1"] + ox, s["y1"] + oy], [s["x2"] + ox, s["y2"] + oy], [s["x2"] - ox, s["y2"] - oy], [s["x1"] - ox, s["y1"] - oy]]


def _footings(job):
    keep = ("id", "column", "columns", "x", "y", "Bx", "By", "D", "bars_x", "bars_y", "P_service", "Pu", "qu",
            "combined_with", "status", "checks", "outlines", "strap", "pressure", "reactions", "bars", "quantities", "detail")
    top = next(lv.z for lv in job.project.levels if lv.kind == "foundation")
    out = []
    refs = job.scheme.footings
    for f in job.footings:
        r = {k: f[k] for k in keep if f.get(k) is not None or k in ("strap",)}
        r.setdefault("columns", [f["column"]])
        r.update(_typed(job, "footing", f["id"]))
        fixed = refs.get(f["column"], {}).get("fixed", {})
        kind = f.get("type", "fdn.isolated.pad")
        outlines = f.get("outlines") or [_box(f["x"], f["y"], f["Bx"], f["By"])]
        strap = f.get("strap")
        if strap:
            r["shape"] = {"kind": "strap", "pads": outlines, "strap": strap, "D": f["D"]}
            r["params"] = _params(fixed, D=f["D"], strap_b=strap["b"], strap_D=strap["D"])
        elif kind == "fdn.combined.rect":
            r["shape"] = {"kind": "combined", "outline": outlines[0], "Bx": f["Bx"], "By": f["By"], "D": f["D"]}
            r["params"] = _params(fixed, Bx=f["Bx"], By=f["By"], D=f["D"])
        elif kind == "fdn.strip.column":
            ax = f["detail"]["axis"]
            r["shape"] = {"kind": "strip", "outline": outlines[0], "length": f["detail"]["length"], "B": f["detail"]["B0"], "D": f["D"]}
            r["params"] = _params(fixed, B=f["detail"]["B0"], D=f["D"], proj=f["detail"]["proj"])
        elif kind == "fdn.pile.cap":
            pg = f["detail"]["piles"]
            r["shape"] = {"kind": "pilecap", "outline": outlines[0], "Bx": f["Bx"], "By": f["By"], "D": f["D"], "piles": [{"x": p["x"], "y": p["y"], "D": p["D"]} for p in pg["layout"]]}
            r["params"] = _params(fixed, pile=pg["type"], Dp=pg["D"], L=pg["L"], n=pg["n"], D=f["D"])
        elif kind == "fdn.raft.flat":
            r["shape"] = {"kind": "raft", "outline": outlines[0], "Bx": f["Bx"], "By": f["By"], "D": f["D"]}
            r["params"] = _params(fixed, D=f["D"], proj=f["detail"]["raft"]["projection"], method=f["detail"]["raft"]["method"])
        elif kind == "fdn.combined.trapezoidal":
            r["shape"] = {"kind": "trapezoid", "outline": outlines[0], "D": f["D"]}
            r["params"] = _params(fixed, D=f["D"])
        else:
            r["shape"] = {"kind": "pad", "Bx": f["Bx"], "By": f["By"], "D": f["D"]}
            r["params"] = _params(fixed, Bx=f["Bx"], By=f["By"], D=f["D"])
        r["classification"] = {"flagged_for": "combined footing" if f.get("combined_with") else None,
                               "columns": len(r["columns"])}
        g = {"kind": "box", "z_top": top, "depth": f["D"] / 1000, "profile": outlines[0]}
        parts = [{"kind": "box", "z_top": top, "depth": f["D"] / 1000, "profile": o} for o in outlines[1:]]
        if kind == "fdn.pile.cap":                 # the pile shafts below the cap, as prisms of a 16-sided profile
            pg = f["detail"]["piles"]
            parts += [{"kind": "box", "z_top": top - f["D"] / 1000, "depth": pg["L"], "profile": _circle(p["x"], p["y"], pg["D"] / 1000, 16), "role": "pile"}
                      for p in pg["layout"]]
        if strap:
            parts.append({"kind": "box", "z_top": top, "depth": strap["D"] / 1000, "profile": _strap_box(strap), "role": "strap"})
        if parts:
            g["parts"] = parts
        r["geometry3d"] = g
        out.append(r)
    return out


def _model3d(job):
    fr = job.model.frame
    els = []
    for e in fr.elements:
        els.append({"n1": e.n1, "n2": e.n2, "kind": e.kind, "tag": e.tag})
    return {"nodes": np.asarray(fr.xyz).round(4).tolist(), "elements": els,
            "modes": job.results.mode_shapes}


def _analysis(job):
    r = job.results
    return {"gravity_check": r.gravity_check, "modal": r.modal["modes"], "seismic": r.seismic,
            "drift": r.drift, "wind": job.model.wind, "open_storey": job.open_storey}


def _summary(job):
    fails = {"beams": sum(b["status"] != "ok" for b in job.beams.values()),
             "columns": sum(c["status"] != "ok" for c in job.columns.values()),
             "slabs": sum(s["status"] != "ok" for s in job.slabs),
             "footings": sum(f["status"] != "ok" for f in job.footings),
             "lintels": sum(l["status"] != "ok" for l in job.lintels)}
    r = job.results
    return {
        "counts": {"columns": len(job.scheme.columns), "beam_spans": len(job.scheme.beams),
                   "beam_designs": len(job.beams), "column_designs": len(job.columns),
                   "slab_designs": len(job.slabs), "footings": len(job.footings), "lintels": len(job.lintels),
                   "levels": len(job.project.levels)},
        "fails": fails, "all_pass": not any(fails.values()),
        "T1": r.modal["modes"][0]["T"], "W": r.seismic["W"],
        "VB_X": r.seismic["X"]["VB_design"], "VB_Y": r.seismic["Y"]["VB_design"],
        "max_drift_ratio": max(max(d["ratio_X"], d["ratio_Y"]) for d in r.drift),
        "iterations": len(job.history), "converged": not job.history[-1]["changes"],
        "seconds": job.seconds,
    }


def build(job, extras: dict | None = None) -> dict:
    doc = {
        "schema": SCHEMA,
        "engine_version": __version__,
        "generated": _dt.datetime.now().isoformat(timespec="seconds"),
        "status": "DRAFT - for review and signature by a registered structural engineer",
        "project": {"name": job.project.name, "basis": job.project.basis.to_dict(),
                    "levels": _levels(job.project), "plot": _rect(job.project.plot),
                    "structure_sheet": job.project.structure_sheet,
                    "tank": (None if not job.project.tank else
                             {**job.project.tank, "rect": _rect(job.project.tank["rect"])}),
                    "slab_thickness": job.model.slab_t},
        "drawings": _drawings(job.project),
        "grids": {"x": job.scheme.grids_x, "y": job.scheme.grids_y},
        "panels": [asdict(p) for p in job.scheme.panels],
        "panel_loads": [{k: r[k] for k in ("level", "panel", "kind", "occupancy", "rooms", "dead", "live", "mode", "t")
                         if k in r} for r in job.model.panel_loads],
        "columns": _columns(job),
        "beams": _beams(job),
        "slabs": _slabs(job),
        "footings": _footings(job),
        "scwb": job.scwb,
        "lintels": job.lintels,
        "joint_shear": [js for cd in job.columns.values() for js in cd.get("joint_shear", ())],
        "analysis": _analysis(job),
        "model3d": _model3d(job),
        "summary": _summary(job),
        "history": job.history,
        "notes": job.notes,
        "limitations": LIMITATIONS + ([FLAT_LIMITATION] if getattr(job.model, "flat", None) and job.model.flat.get("punch") else [])
                       + ([RIB_LIMITATION] if any(s.get("rib") for s in job.slabs) else []),
        "limits": {"drift_ratio": 0.004, "gravity_check_rel_tol": 1e-3, "scwb_ratio": 1.4, "joint_shear_ratio": 1.0},
        "conventions": CONVENTIONS,
        "types": {"catalog": _types.CATALOG_SCHEMA,
                  "defaults": dict(job.doc.defaults) if getattr(job, "doc", None) else None,
                  "families": {k: a.to_json() for k, a in getattr(job, "types", {}).items()}},
    }
    if getattr(job.model, "flat", None) and job.model.flat.get("punch"):
        doc["punching"] = _punching(job)
    if extras:
        doc.update(extras)
    return clean(doc)


def write(job, path, extras: dict | None = None) -> dict:
    doc = build(job, extras)
    with open(path, "w") as fh:
        json.dump(doc, fh, separators=(",", ":"))
    return doc
