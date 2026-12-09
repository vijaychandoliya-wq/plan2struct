"""One JSON document with everything the viewer and the report need (schema plan2struct/results@1)."""
from __future__ import annotations

import datetime as _dt
import json
import math
from dataclasses import asdict, is_dataclass

import numpy as np

from .. import __version__
from ..pipeline import LIMITATIONS

SCHEMA = "plan2struct/results@1"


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
                "Vu": d["Vu"], "tie_detail": d["ties"], "checks": d["checks"],
            })
        out.append({"id": c.id, "x": c.x, "y": c.y, "b": c.b, "d": c.d, "reason": c.reason,
                    "storeys": storeys})
    return out


def _beams(job):
    z = {lv.name: lv.z for lv in job.project.levels}
    order = [lv.name for lv in job.project.levels]
    per = {}
    for bd in job.beams.values():
        per.setdefault(bd["id"], []).append(bd)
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
            })
        out.append({"id": bm.id, "x1": bm.x1, "y1": bm.y1, "x2": bm.x2, "y2": bm.y2, "group": bm.group,
                    "line": bm.line, "on_wall": bm.on_wall, "note": bm.note, "levels": levels})
    return out


def _slabs(job):
    keep = ("id", "level", "kind", "label", "x0", "y0", "x1", "y1", "lx", "ly", "D", "case", "edge",
            "steel", "Mu", "wu", "continuity", "status", "checks", "occupancy")
    plabel = {p.id: p.label for p in job.scheme.panels}
    out = []
    for s in job.slabs:
        r = {k: s[k] for k in keep if k in s}
        r["label"] = r.get("label") or plabel.get(s["id"], "")
        out.append(r)
    return out


CONVENTIONS = {
    "units": {
        "coordinates": "m (plan x, y; levels z)",
        "columns[].b/d, footings[].Bx/By": "m",
        "columns[].storeys[].b/d, beams[].levels[].b/D/L/Lc, slabs[].lx/ly/D, footings[].D": "mm",
        "forces": "kN", "moments": "kNm", "stresses": "N/mm2", "steel areas": "mm2", "weights": "kg",
    },
    "column_orientation": "b is the size along global X, d along global Y",
    "column_storey_key": "a column storey is keyed by its bottom level; model3d element tags are '<level>:<id>'",
    "opening_position": "openings[].start/end are distances along the wall from (x1, y1)",
    "beam_util": "steel required / provided (governing longitudinal bar group)",
    "beam_section_util": "max(Mu / Mu,lim, tau_v / 0.9 tau_c,max); above 1 = doubly reinforced or near the shear ceiling",
    "column_util": "IS 456 cl 39.6 biaxial interaction ratio at the governing end and combination",
    "check_flags": "checks[].ok false with warn true is an advisory, not a failure",
    "seismic_Q_vs_V": "seismic.<dir>.Q is the equivalent static storey force; storey_shear is the RSA result scaled to VB_design",
}


def _footings(job):
    keep = ("id", "column", "x", "y", "Bx", "By", "D", "bars_x", "bars_y", "P_service", "Pu", "qu",
            "combined_with", "status", "checks")
    return [{k: f[k] for k in keep if k in f} for f in job.footings]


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
             "footings": sum(f["status"] != "ok" for f in job.footings)}
    r = job.results
    return {
        "counts": {"columns": len(job.scheme.columns), "beam_spans": len(job.scheme.beams),
                   "beam_designs": len(job.beams), "column_designs": len(job.columns),
                   "slab_designs": len(job.slabs), "footings": len(job.footings),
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
        "analysis": _analysis(job),
        "model3d": _model3d(job),
        "summary": _summary(job),
        "history": job.history,
        "notes": job.notes,
        "limitations": LIMITATIONS,
        "limits": {"drift_ratio": 0.004, "gravity_check_rel_tol": 1e-3, "scwb_ratio": 1.4},
        "conventions": CONVENTIONS,
    }
    if extras:
        doc.update(extras)
    return clean(doc)


def write(job, path, extras: dict | None = None) -> dict:
    doc = build(job, extras)
    with open(path, "w") as fh:
        json.dump(doc, fh, separators=(",", ":"))
    return doc
