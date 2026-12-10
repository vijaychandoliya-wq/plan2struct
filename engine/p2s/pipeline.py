"""End-to-end run: drawings -> scheme -> loads -> analysis -> design, re-sizing members and
re-analysing until every member passes or the iteration limit is reached."""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np

from . import types
from .analysis.build import build_model
from .analysis.run import analyse
from .design.common import combos
from .project import load
from .scheme import MAIN_WALL_T, generate, preliminary_column_sizes

LIMITATIONS = [
    "Floors are rigid diaphragms; the plinth level is not.",
    "Members are modelled on centre-lines without rigid end zones; beam-column joint shear (IS 13920 cl 9) is not checked.",
    "Masonry infill is a load only; its stiffness and the strut action on columns are not modelled.",
    "Beams are designed as rectangular sections at the faces of supports; T-beam action is ignored.",
    "Imposed load is applied on all spans together; pattern loading (IS 456 cl 22.4.1) is not run.",
    "Accidental torsion is applied as a static case at +/-0.05 b; the 1.5 amplification of the design eccentricity for static analysis is not applied separately.",
    "Wind is along-wind static pressure only (IS 875-3); no dynamic or interference effects.",
    "Footing bases are fixed at the top of footing; soil-structure interaction is not modelled.",
    "Only isolated pad footings are designed; combined, strap and raft footings are flagged, not designed.",
    "Stairs, lift pit and machine room, the water tank structure, the stair cabin (mumty) and parapets are not designed; their loads are applied.",
    "Deflection is checked by span/depth ratios (IS 456 cl 23.2.1), not by calculation.",
    "Code tables were transcribed for this prototype and are marked VERIFY; they must be checked against licensed BIS copies.",
]

MIN_STRUCTURE_WALL = 10.0  # m of wall on the structure sheet below which the drawing is not read correctly

MAX_BEAM_D = 0.75
DEEPEN_UP_TO = 0.60        # then widen
MAX_BEAM_B = 0.40
MAX_COL = 0.75


@dataclass
class Job:
    project: object
    scheme: object
    model: object
    results: object
    beams: dict
    columns: dict
    scwb: list
    slabs: list
    footings: list
    notes: list = field(default_factory=list)
    history: list = field(default_factory=list)
    open_storey: dict | None = None
    seconds: float = 0.0
    doc: object = None                                  # the project document (p2s.doc.ProjectDoc)
    types: dict = field(default_factory=dict)           # family -> types.Assignment


def _open_storey(project) -> dict | None:
    """IS 1893 cl 7.10: a storey with far less infill than the storey above is treated as open."""
    lv = [l for l in project.levels if l.sheet_above]
    for lo, hi in zip(lv, lv[1:]):
        plo, phi = project.plans[lo.sheet_above], project.plans[hi.sheet_above]
        wlo = sum(w.length for w in plo.walls if w.t >= 0.2)
        whi = sum(w.length for w in phi.walls if w.t >= 0.2)
        if hi.kind != "roof" and whi > 0 and wlo / whi < 0.5:
            return {"storey": lo.name, "top": hi.name, "wall_ratio": wlo / whi}
    return None


def _amplify_open_storey(model, res, info, factor):
    lay = res.layout
    for key, e in model.col_el.items():
        if key.split(":")[0] == info["storey"]:
            for k in ("EX", "EY"):
                res.vec[k][lay.col[e]] *= factor
    for key, e in model.beam_el.items():
        if key.split(":")[0] == info["top"]:
            for k in ("EX", "EY"):
                res.vec[k][lay.beam[e]] *= factor


def run(folder, max_iter: int = 8, log=print) -> Job:
    t0 = time.time()
    doc, project = load(folder)
    family_types = types.resolve(doc.defaults)
    design = types.designers(family_types)
    plan = project.plans[project.structure_sheet]
    total = sum(w.length for w in plan.walls)
    if total < MIN_STRUCTURE_WALL:
        raise ValueError(f"{project.structure_sheet}: only {len(plan.walls)} walls ({total:.1f} m) were read, "
                         "too little to frame a building. Check the drawing units in project.json, and that "
                         "walls are on layer A-WALL or Walls.")
    scheme = generate(project)
    if not scheme.columns:
        raise ValueError(f"{project.structure_sheet}: no columns could be placed. Only walls at least "
                         f"{MAIN_WALL_T * 1000:.0f} mm thick are treated as structural, and those do not form a "
                         "grid of wall junctions in this drawing. Check the drawing units and wall thicknesses.")
    floors = sum(1 for lv in project.levels if lv.kind in ("floor", "roof"))
    preliminary_column_sizes(scheme, project, floors)
    open_storey = _open_storey(project)
    slab_t = None
    history = []
    cols_by_id = {c.id: c for c in scheme.columns}
    beams_by_id = {b.id: b for b in scheme.beams}
    for it in range(1, max_iter + 1):
        model = build_model(project, scheme, slab_t)
        try:
            res = analyse(model)
        except ZeroDivisionError as exc:
            raise ValueError("the frame has a member of zero length, so the walls in this drawing do not give a "
                             "usable structure. Check the wall lines, or send a drawing with walls as paired lines "
                             "on layer A-WALL.") from exc
        if open_storey:
            _amplify_open_storey(model, res, open_storey, project.basis.open_storey_factor)
        cmb = combos(res.vec)
        beams = design["beam"](model, res, cmb)
        cols, scwb = design["column"](model, res, cmb, beams)
        slabs, need_t = design["slab"](model, model.slab_t)
        changes = []
        grown = set()
        # beam re-sizing: the top of an open storey gets its own size; other levels share one size
        special = open_storey["top"] if open_storey else None
        target = {}
        for bd in beams.values():
            if bd["resize"]:
                lvl = bd["level"] if bd["level"] == special else None
                t = target.setdefault((bd["id"], lvl), {"b": 0.0, "D": 0.0})
                t["b"] = max(t["b"], bd["resize"]["b"])
                t["D"] = max(t["D"], bd["resize"]["D"])
        for (bid, lvl), t in target.items():
            bm = beams_by_id[bid]
            ob, oD = bm.size(lvl)
            nb, nD = max(ob, round(t["b"], 3)), max(oD, round(t["D"], 3))
            if nb == ob and nD == oD:
                if oD < MAX_BEAM_D - 1e-9:
                    nD = round(oD + 0.05, 3)
                elif ob < MAX_BEAM_B - 1e-9:
                    nb = round(ob + 0.05, 3)
                else:
                    continue
            if lvl is None:
                bm.b, bm.D = nb, nD
                for k, (xb, xD) in list(bm.overrides.items()):
                    bm.overrides[k] = (max(xb, nb), max(xD, nD))
            else:
                bm.overrides[lvl] = (nb, nD)
            grown.add(bid)
            changes.append(f"{bm.id}{'@' + lvl if lvl else ''} -> {nb * 1000:.0f}x{nD * 1000:.0f}")
        for cd in cols.values():
            if cd["resize"] and cd["id"] not in grown:
                c = cols_by_id[cd["id"]]
                if c.b <= c.d and c.b < MAX_COL - 1e-9:
                    c.b = round(c.b + 0.05, 3)
                elif c.d < MAX_COL - 1e-9:
                    c.d = round(c.d + 0.05, 3)
                else:
                    continue
                grown.add(cd["id"])
                changes.append(f"{c.id} -> {c.b * 1000:.0f}x{c.d * 1000:.0f}")
        new_t = dict(model.slab_t)
        for lvl, t in need_t.items():
            if t / 1000 > new_t[lvl] + 1e-9:
                new_t[lvl] = t / 1000
                changes.append(f"slab {lvl} -> {t:.0f}")
        slab_t = new_t
        fails = {"beams": sum(b["status"] != "ok" for b in beams.values()),
                 "columns": sum(c["status"] != "ok" for c in cols.values()),
                 "slabs": sum(s["status"] != "ok" for s in slabs)}
        history.append({"iteration": it, "changes": changes, "fails": fails,
                        "T1": res.modal["modes"][0]["T"], "W": res.seismic["W"]})
        log(f"iteration {it}: {len(changes)} changes, failures {fails}")
        if not changes:
            break
    footings, fnotes = design["footing"](model, res)
    notes = [dict(n, source="drawing") for name, p in project.plans.items() for n in
             ({"severity": "warning", "code": "DWG", "message": f"{name}: {w}", "where": name} for w in p.warnings)]
    notes += scheme.notes + model.notes + fnotes
    if open_storey:
        notes.append({"severity": "warning", "code": "SEIS-OPEN",
                      "message": f"{open_storey['storey']} storey has {open_storey['wall_ratio'] * 100:.0f} % of the walls of the storey above "
                                 f"(open/stilt storey): its columns and the beams at {open_storey['top']} use "
                                 f"{project.basis.open_storey_factor} x seismic forces (IS 1893 cl 7.10, engineer to confirm)"})
    if history[-1]["changes"]:
        notes.append({"severity": "warning", "code": "ITER",
                      "message": f"sizes were still changing after {max_iter} iterations; rerun or resize manually"})
    job = Job(project, scheme, model, res, beams, cols, scwb, slabs, footings, notes, history, open_storey,
              doc=doc, types=family_types)
    job.seconds = time.time() - t0
    return job
