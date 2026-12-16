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
from .design.lintels import design_lintels
from .frame import MIN_STRUCTURE_WALL, check, errors, floors, generate_checked, scheme_from_structure  # noqa: F401
from .project import load
from .scheme import preliminary_column_sizes
from .design import ribs, soil

LIMITATIONS = [
    "Floors are rigid diaphragms; the plinth level is not.",
    "Members are modelled on centre-lines without rigid end zones. Beam-column joint shear is checked (IS 13920 cl 9, beam bars at 1.25 fy); the column's confining hoops are taken through the joint, not designed separately.",
    "Masonry infill is a load only; its stiffness and the strut action on columns are not modelled.",
    "Beams are rectangular at the faces of supports and in hogging; T and L action is used for midspan sagging only, and the frame is analysed with the web section (the flange's extra stiffness is reported, not applied).",
    "Live-load patterns (IS 456 cl 22.4.1) are run for beams where imposed load is over 3/4 of dead load; columns, footings and slabs use the full imposed load on every span.",
    "Lintels over wall openings are simply supported RC beams in the wall, loaded by their own weight and the masonry in a 60 degree triangle over the opening (dead load only); sunshades (chajja) and loads from above the frame beam are not designed.",
    "Accidental torsion is applied as a static case at +/-0.05 b; the 1.5 amplification of the design eccentricity for static analysis is not applied separately.",
    "Wind is along-wind static pressure only (IS 875-3); no dynamic or interference effects.",
    "Footing bases are fixed at the top of footing unless the design basis sets soil_springs: then the columns stand on independent Winkler springs from the footing sizes (a flexible idealisation without coupling between columns; a column on a pile cap keeps its fixed base) and the frame is analysed again with them.",
    "Isolated, combined (rectangular and trapezoidal), strap, strip, flat raft and pile-cap footings are designed; sloped and stepped isolated footings, wall strips, beam-and-slab rafts and a pile cap under several columns are flagged, not designed. Combined footings are rigid-body designs (IS 2950 conventional method: linear soil pressure); a strip footing is a beam on Winkler springs and a raft a rigid slab or, when the columns are far apart, a plate on springs; groundwater uplift and openings in a raft are not checked. A pile cap stands on 2 to 6 bored cast-in-situ piles whose capacity comes from the soil profile by the static formula (IS 2911 Annex B, to be confirmed by a load test) or a tested value; pile settlement, driven and under-reamed piles and piles in rock are not designed.",
    "Stairs, lift pit and machine room, the water tank structure, the stair cabin (mumty) and parapets are not designed; their loads are applied.",
    "Deflection is checked by span/depth ratios (IS 456 cl 23.2.1), not by calculation.",
    "Code tables were transcribed for this prototype and are marked VERIFY; they must be checked against licensed BIS copies.",
]

FLAT_TYPES = {"slab.flat_plate": "plate", "slab.flat_slab": "slab", "slab.waffle_flat": "slab"}
FLAT_LIMITATION = ("Flat slabs and plates are designed by the direct design method (IS 456 cl 31.4) with punching shear and the moment "
                   "transferred to the column (cl 31.3.3, 31.6); a panel outside the limits of cl 31.4.1 is flagged with the reason and "
                   "the equivalent frame method (cl 31.5) is not built. The slab strips on the column lines give the frame its lateral "
                   "stiffness only (half the frame width, cracked to a quarter) and carry no gravity load, so the slab's own bending "
                   "moments are the direct design ones, not the frame's. Openings near columns, marginal-beam reduction (cl 31.3.2) "
                   "and shear-head or stud reinforcement are not designed; the perimeter beams take their own edge load, and the first "
                   "interior column over a discontinuous edge carries a 1.15 continuity factor (practice value).")
RIB_LIMITATION = ("Ribbed and waffle slabs (IS 456 cl 30) are analysed as the solid slab they replace, with the weight of the ribs and topping, "
                  "and each rib takes its spacing's share of the moment and shear; the ribs' stiffness is not put into the beam-supported "
                  "analysis. The rib width, spacing and topping are inputs (only the overall depth is searched), a solid band is designed over a "
                  "support where the ribs alone cannot carry the hogging moment, and cross ribs, openings, the contribution of block walls to "
                  "shear and stiffness (cl 30.3), vibration and the fire rating are not designed. A waffle on columns (cl 31.1) takes its moments "
                  "from the direct design method with the stiffness of its T ribs, and its solid heads are sized by the punching check at "
                  "the head's edge, where only the ribs that cross the perimeter carry the shear.")
MAX_PASS = 4                # passes of the foundation loop when the basis puts the building on soil springs
MAX_BEAM_D = 0.75
DEEPEN_UP_TO = 0.60        # then widen
MAX_BEAM_B = 0.40
MAX_COL = 0.75              # largest rectangular column the design grows to, m
MAX_COL_CIRCLE = 0.90       # and the largest circular one
CIRCLE_STEP = 0.025         # a circle grows in 25 mm steps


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
    member_types: dict = field(default_factory=dict)    # "family:mark" -> types.Assignment, for members the user typed and footings the engine grouped
    lintels: list = field(default_factory=list)         # simply supported RC lintels over wall openings (not frame members)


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


class StructureProblems(ValueError):
    """The document's structure has errors that stop a design run (p2s.frame.check)."""

    def __init__(self, notes: list[dict]):
        self.notes = notes
        head = "; ".join(n["message"] for n in notes[:12]) + ("; ..." if len(notes) > 12 else "")
        super().__init__(f"the structure has {len(notes)} problem{'s' if len(notes) != 1 else ''} to fix before a "
                         f"design run: {head}")


def _flag_types(doc, scheme, families, beams, cols, slabs, footings) -> dict:
    """Types the user gave members. A member whose type is not designed was sized by its family's designed
    type: its rows are marked flagged and say so."""
    st = doc.structure
    out = {}
    for r in footings:                     # a choice the engine made (grouping), with the numbers behind it
        if r.get("auto_reason"):
            out[f"footing:{r['id']}"] = types.Assignment(r["type"], "auto", r["auto_reason"])
    if st is None:
        return out

    def mark(family, mid, spec_type, rows, kind="slab"):
        a = types.for_member(family, spec_type, families, kind)
        if a is None or a.source != "user":
            return
        out[f"{family}:{mid}"] = a
        row = types.not_designed(a, types.for_panel(kind, families) if family == "slab" else families[family])
        if row:
            for r in rows:
                r["status"] = "flagged"
                r["checks"].append(dict(row))

    for cid, c in st.columns.items():
        mark("column", cid, c.type, [d for d in cols.values() if d["id"] == cid])
    for bid, b in st.beams.items():
        mark("beam", bid, b.type, [d for d in beams.values() if d["id"] == bid])
    for sid, s in st.slabs.items():
        mark("slab", sid, s.type, [d for d in slabs if d["id"] == sid], s.kind)
    for fid, f in st.footings.items():
        seen = set()
        for r in footings:                 # one record can stand under several columns: one row, flagged once
            if r["id"] not in seen and set(r["columns"]) & set(f.columns):
                seen.add(r["id"])
                mark("footing", r["id"], f.type, [r])
    return out


def run(folder, max_iter: int = 8, log=print) -> Job:
    t0 = time.time()
    doc, project = load(folder)
    family_types = types.resolve(doc.defaults)
    design = types.designers(family_types)
    footing_auto = family_types["footing"].source == "auto"    # the engine may combine or strap footings left on "default"
    if doc.structure is None:
        scheme = generate_checked(project)
    else:
        found = check(doc)
        bad = errors(found)
        if bad:
            raise StructureProblems(bad)
        scheme = scheme_from_structure(doc, project)
        scheme.notes += found
    scheme.footing_auto = footing_auto
    slab_specs = doc.structure.slabs if doc.structure is not None else {}
    for p in scheme.panels:                 # a panel left on "default" takes the project's slab type
        if p.kind == "slab":
            spec = slab_specs.get(p.id)
            a = types.for_member("slab", spec.type if spec is not None else "", family_types, "slab")
            p.spanning = "one_way" if a is not None and a.type == "slab.one_way" else "auto"
            p.flat = FLAT_TYPES.get(a.type, "") if a is not None else ""
            if p.flat == "plate":                    # a flat plate has no drop panel and no column head, whatever the document says
                p.drop, p.head = 0.0, 0.0
            kind = ribs.RIB_TYPES.get(a.type) if a is not None else None
            p.rib = ribs.from_params(kind, spec.params if spec is not None else {}) if kind else None
            if p.rib is not None:
                if a.type == "slab.ribbed":          # ribs span the short side, whatever the ratio
                    p.spanning = "one_way"
                p.drop, p.head = 0.0, 0.0            # a waffle has solid heads (rib['head']), not drops or column heads
    scheme.flat_drop = {}                   # level -> m: the drop panels the flat slab search has settled on, carried between passes
    scheme.flat_head = {}                   # level -> m: the solid heads of waffle slabs on columns, carried between passes
    for c in scheme.columns:                # a column left on "default" takes its family's type
        if not c.type:
            c.type = family_types["column"].type
    preliminary_column_sizes(scheme, project, floors(project))
    open_storey = _open_storey(project)
    slab_t = None
    history = []
    cols_by_id = {c.id: c for c in scheme.columns}
    beams_by_id = {b.id: b for b in scheme.beams}
    soil_springs = bool(project.basis.soil_springs)
    base_springs = None                         # pass 1: fixed bases; later passes: springs from the footing sizes of the pass before
    spring_note = None
    n_iter = 0
    for pass_no in range(1, MAX_PASS + 1 if soil_springs else 2):
        for it in range(1, max_iter + 1):
            model = build_model(project, scheme, slab_t, base_springs)
            try:
                res = analyse(model)
            except ZeroDivisionError as exc:
                raise ValueError("the frame has a member of zero length, so the walls in this drawing do not give a "
                                 "usable structure. Check the wall lines, or send a drawing with walls as paired lines "
                                 "on layer A-WALL.") from exc
            if open_storey:
                _amplify_open_storey(model, res, open_storey, project.basis.open_storey_factor)
            cmb = combos(res.vec)
            beams = design["beam"](model, res, combos(res.vec, res.patterns.names))   # beams see the live-load patterns
            cols, scwb = design["column"](model, res, cmb, beams)
            slabs, need_t = design["slab"](model, model.slab_t, res, cmb)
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
                if "b" in bm.fixed:                 # a size the user fixed is never changed; the member may stay failed
                    nb = ob
                if "D" in bm.fixed:
                    nD = oD
                if nb == ob and nD == oD:
                    if oD < MAX_BEAM_D - 1e-9 and "D" not in bm.fixed:
                        nD = round(oD + 0.05, 3)
                    elif ob < MAX_BEAM_B - 1e-9 and "b" not in bm.fixed:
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
            hints = {}                              # sizes (m) that clear a failing beam-column joint, per column
            for cd in cols.values():
                if cd.get("grow_to"):
                    h0 = hints.get(cd["id"], (0.0, 0.0))
                    hints[cd["id"]] = (max(h0[0], cd["grow_to"][0]), max(h0[1], cd["grow_to"][1]))
            for cd in cols.values():
                if cd["resize"] and cd["id"] not in grown:
                    c = cols_by_id[cd["id"]]
                    can_b = "b" not in c.fixed and c.b < MAX_COL - 1e-9
                    can_d = "d" not in c.fixed and c.d < MAX_COL - 1e-9
                    if c.shape == "circle":
                        if "b" in c.fixed or c.b >= MAX_COL_CIRCLE - 1e-9:
                            continue
                        c.b = c.d = round(c.b + CIRCLE_STEP, 3)
                    elif c.b <= c.d and can_b:
                        c.b = round(c.b + 0.05, 3)
                    elif can_d:
                        c.d = round(c.d + 0.05, 3)
                    elif can_b:                      # d is fixed: b grows past it
                        c.b = round(c.b + 0.05, 3)
                    else:
                        continue
                    if c.shape != "circle" and cd["id"] in hints:      # joint shear: go straight to a size that passes
                        hb, hd = hints[cd["id"]]
                        if "b" not in c.fixed:
                            c.b = max(c.b, round(hb, 3))
                        if "d" not in c.fixed:
                            c.d = max(c.d, round(hd, 3))
                    grown.add(cd["id"])
                    changes.append(f"{c.id} -> {c.b * 1000:.0f}x{c.d * 1000:.0f}")
            new_t = dict(model.slab_t)
            for lvl, t in need_t.items():
                if t / 1000 > new_t[lvl] + 1e-9:
                    new_t[lvl] = t / 1000
                    changes.append(f"slab {lvl} -> {t:.0f}")
            slab_t = new_t
            for lvl, mm in model.flat.get("head", {}).items():      # solid heads of waffles only grow, for the same reason
                if mm / 1000 > scheme.flat_head.get(lvl, 0.0) + 1e-9:
                    scheme.flat_head[lvl] = mm / 1000
                    changes.append(f"solid heads {lvl} -> {mm:.0f}")
            for lvl, mm in model.flat.get("drop", {}).items():      # drop panels only deepen, like the thickness, so the passes settle
                if mm / 1000 > scheme.flat_drop.get(lvl, 0.0) + 1e-9:
                    scheme.flat_drop[lvl] = mm / 1000
                    changes.append(f"drop panels {lvl} -> {mm:.0f}")
            fails = {"beams": sum(b["status"] != "ok" for b in beams.values()),
                     "columns": sum(c["status"] != "ok" for c in cols.values()),
                     "slabs": sum(s["status"] != "ok" for s in slabs)}
            n_iter += 1
            entry = {"iteration": n_iter, "changes": changes, "fails": fails,
                     "T1": res.modal["modes"][0]["T"], "W": res.seismic["W"]}
            if soil_springs:
                entry["pass"] = pass_no
            history.append(entry)
            log(f"iteration {n_iter}: {len(changes)} changes, failures {fails}")
            if not changes:
                break
        if not soil_springs:
            break
        # the footings the converged frame asks for set the springs of the next pass; stop when they no longer move
        sized, _ = design["footing"](model, res)
        new = soil.base_springs(project.basis, sized, {c.id: (c.x, c.y) for c in scheme.columns})
        if soil.springs_agree(base_springs, new):
            spring_note = (f"the building was analysed on soil springs under the columns, from the footing sizes of the pass before "
                           f"({pass_no} pass{'es' if pass_no > 1 else ''}, the springs agree within {soil.SPRING_TOL * 100:.0f} %)")
            break
        base_springs = new
        log(f"pass {pass_no}: footing springs set, analysing again")
    else:
        spring_note = (f"the footing springs were still changing after {MAX_PASS} passes: the sizes and the soil springs "
                       f"do not agree yet, rerun or fix a footing size")
    footings, fnotes = design["footing"](model, res)
    lintels = design_lintels(model)
    notes = [dict(n, source="drawing") for name, p in project.plans.items() for n in
             ({"severity": "warning", "code": "DWG", "message": f"{name}: {w}", "where": name} for w in p.warnings)]
    notes += scheme.notes + model.notes + fnotes
    if open_storey:
        notes.append({"severity": "warning", "code": "SEIS-OPEN",
                      "message": f"{open_storey['storey']} storey has {open_storey['wall_ratio'] * 100:.0f} % of the walls of the storey above "
                                 f"(open/stilt storey): its columns and the beams at {open_storey['top']} use "
                                 f"{project.basis.open_storey_factor} x seismic forces (IS 1893 cl 7.10, engineer to confirm)"})
    if not project.basis.joint_shear:
        notes.append({"severity": "warning", "code": "JOINT-OFF",
                      "message": "the beam-column joint shear check (IS 13920 cl 9) is switched off in the design basis (joint_shear = false): "
                                 "the joints are not checked and no column was enlarged for them"})
    if spring_note:
        notes.append({"severity": "info" if "agree" in spring_note else "warning", "code": "SOIL-SPRING", "message":
                      spring_note + ". Each column sits on its own patch of soil (flexible idealisation): the coupling of one column's "
                      "settlement with its neighbours' is not in it, and a raft or strip footing is designed as a rigid body on the loads this analysis gives."})
    if history[-1]["changes"]:
        notes.append({"severity": "warning", "code": "ITER",
                      "message": f"sizes were still changing after {max_iter} iterations; rerun or resize manually"})
    member_types = _flag_types(doc, scheme, family_types, beams, cols, slabs, footings)
    job = Job(project, scheme, model, res, beams, cols, scwb, slabs, footings, notes, history, open_storey,
              doc=doc, types=family_types, member_types=member_types, lintels=lintels)
    job.seconds = time.time() - t0
    return job
