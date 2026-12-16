"""The structural scheme as a document the user can edit (phase C of docs/plan-member-types-and-plan-editor.md).

    frame(doc)                           -> (StructureDoc, notes)   frame the structure sheet, keeping locked members
    scheme_from_structure(doc, project)  -> Scheme                  what the analysis reads, from the edited document
    check(doc)                           -> notes                   types, parameters and geometry; errors block a design

Framing and then designing gives the same members as designing straight from the walls: the document keeps
the generator's marks, positions and starting sizes, and grids, beam lines and the wall-derived notes are
worked out again the same way the generator does.
"""
from __future__ import annotations

import math
import re

from .doc import BeamSpec, ColumnSpec, FootingSpec, ProjectDoc, SlabSpec, StructureDoc, project_from_doc
from .model import Beam, Column, Panel, Project, Scheme
from .scheme import (MAIN_WALL_T, MERGE_DIST, TOL, _footprint, _note, _parking_check, _r, _room_at, generate,
                     preliminary_column_sizes)
from .types import REGISTRY, RULES, for_panel, resolve

MIN_STRUCTURE_WALL = 10.0  # m of wall on the structure sheet below which the drawing is not read correctly

# sizes every member of a family has, whatever its type; their limits come from the family's designed type
FAMILY_SIZES = {"column": ("b", "d"), "beam": ("b", "D"), "slab": ("t",), "footing": ("Bx", "By", "D")}
SIZED_BY = {"column": "col.rc.tied", "beam": "beam.rc", "slab": "slab.auto", "footing": "fdn.isolated.pad"}


def floors(project: Project) -> int:
    return sum(1 for lv in project.levels if lv.kind in ("floor", "roof"))


def generate_checked(project: Project) -> Scheme:
    """scheme.generate, refusing drawings it cannot frame, with the reason."""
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
    return scheme


# --------------------------------------------------------------------------------------------- framing
def _footing_mark(cid: str) -> str:
    return "F" + cid[1:]


def _to_doc(scheme: Scheme) -> StructureDoc:
    return StructureDoc(
        source="auto",
        columns={c.id: ColumnSpec(x=c.x, y=c.y, b=c.b, d=c.d, note=c.reason) for c in scheme.columns},
        beams={bm.id: BeamSpec(x1=bm.x1, y1=bm.y1, x2=bm.x2, y2=bm.y2, b=bm.b, D=bm.D, group=bm.group)
               for bm in scheme.beams},
        slabs={p.id: SlabSpec(x0=p.x0, y0=p.y0, x1=p.x1, y1=p.y1, kind=p.kind, label=p.label,
                              edge=p.edge if p.kind == "cantilever" else None) for p in scheme.panels},
        footings={_footing_mark(c.id): FootingSpec(columns=[c.id]) for c in scheme.columns})


def _split_mark(mark: str) -> tuple[str, int | None]:
    m = re.fullmatch(r"([A-Za-z]*)(\d+)", mark)
    return (m.group(1), int(m.group(2))) if m else (mark, None)


class _Marks:
    """Marks for regenerated members that do not collide with the marks of locked ones."""

    def __init__(self, *groups):
        self.taken = set()
        self.top: dict[str, int] = {}
        for g in groups:
            for mark in g:
                self._take(mark)

    def _take(self, mark: str):
        self.taken.add(mark)
        prefix, n = _split_mark(mark)
        if n is not None:
            self.top[prefix] = max(self.top.get(prefix, 0), n)

    def free(self, mark: str, locked: set) -> str:
        if mark not in locked:
            return mark
        prefix, _ = _split_mark(mark)
        self.top[prefix] = self.top.get(prefix, 0) + 1
        new = f"{prefix}{self.top[prefix]}"
        self._take(new)
        return new


def _same_line_overlap(a: BeamSpec, b: BeamSpec) -> float:
    """Length two collinear X or Y beams share; 0 when they are not on one line."""
    ah, bh = abs(a.y1 - a.y2) < TOL, abs(b.y1 - b.y2) < TOL
    av, bv = abs(a.x1 - a.x2) < TOL, abs(b.x1 - b.x2) < TOL
    if ah and bh and abs(a.y1 - b.y1) < TOL:
        lo, hi = max(min(a.x1, a.x2), min(b.x1, b.x2)), min(max(a.x1, a.x2), max(b.x1, b.x2))
    elif av and bv and abs(a.x1 - b.x1) < TOL:
        lo, hi = max(min(a.y1, a.y2), min(b.y1, b.y2)), min(max(a.y1, a.y2), max(b.y1, b.y2))
    else:
        return 0.0
    return max(0.0, hi - lo)


def _same_ends(a: BeamSpec, b: BeamSpec) -> bool:
    """Do two beams join the same two points, in either direction?"""
    p, q = ((a.x1, a.y1), (a.x2, a.y2)), ((b.x1, b.y1), (b.x2, b.y2))
    near = lambda u, v: math.hypot(u[0] - v[0], u[1] - v[1]) < TOL   # noqa: E731
    return (near(p[0], q[0]) and near(p[1], q[1])) or (near(p[0], q[1]) and near(p[1], q[0]))


def _rect_overlap(a: SlabSpec, b: SlabSpec) -> bool:
    return a.x0 < b.x1 - TOL and b.x0 < a.x1 - TOL and a.y0 < b.y1 - TOL and b.y0 < a.y1 - TOL


def _drop(notes, family: str, mark: str, where: str, why: str):
    _note(notes, "info", "FRM-DROP", f"{family} {mark}{where} was not regenerated: {why}", mark)


def _keep_locked(old: StructureDoc, fresh: StructureDoc, notes: list) -> StructureDoc:
    """Regenerate: locked members stay as they are, with their marks; regenerated members that clash with
    one are dropped and reported; the rest get marks that do not collide with locked ones."""
    lk_cols = {k: v for k, v in old.columns.items() if v.locked}
    lk_beams = {k: v for k, v in old.beams.items() if v.locked}
    lk_slabs = {k: v for k, v in old.slabs.items() if v.locked}
    lk_fdns = {k: v for k, v in old.footings.items() if v.locked}
    if not (lk_cols or lk_beams or lk_slabs or lk_fdns):
        return fresh
    marks = _Marks(fresh.columns, fresh.beams, fresh.slabs, fresh.footings, lk_cols, lk_beams, lk_slabs, lk_fdns)

    cols, renamed, replaced = {}, {}, []
    for cid, c in fresh.columns.items():
        clash = next((k for k, l in lk_cols.items() if math.hypot(l.x - c.x, l.y - c.y) < MERGE_DIST), None)
        if clash:
            _drop(notes, "column", cid, f" at ({c.x:g}, {c.y:g})", f"within {MERGE_DIST * 1000:.0f} mm of locked column {clash}")
            replaced.append(((c.x, c.y), (lk_cols[clash].x, lk_cols[clash].y)))
            continue
        renamed[cid] = marks.free(cid, set(lk_cols))
        cols[renamed[cid]] = c
    cols.update(lk_cols)

    def follow(b: BeamSpec) -> BeamSpec:
        """A regenerated beam that ended on a column a locked one replaced ends on the locked column."""
        upd = {}
        for (px, py), (lx, ly) in replaced:
            if _at(b.x1, b.y1, px, py):
                upd.update(x1=lx, y1=ly)
            if _at(b.x2, b.y2, px, py):
                upd.update(x2=lx, y2=ly)
        return b.model_copy(update=upd) if upd else b

    beams = {}
    for bid, b in fresh.beams.items():
        b = follow(b)
        where = f" ({b.x1:g}, {b.y1:g})-({b.x2:g}, {b.y2:g})"
        if math.hypot(b.x2 - b.x1, b.y2 - b.y1) < TOL:
            _drop(notes, "beam", bid, "", "both its ends are on one locked column")
            continue
        clash = next((k for k, l in lk_beams.items() if l.group == b.group and
                      (_same_line_overlap(l, b) > TOL or _same_ends(l, b))), None)
        if clash:
            _drop(notes, "beam", bid, where, f"it runs along locked beam {clash}")
            continue
        beams[marks.free(bid, set(lk_beams))] = b
    beams.update(lk_beams)

    slabs = {}
    for sid, s in fresh.slabs.items():
        clash = next((k for k, l in lk_slabs.items() if _rect_overlap(l, s)), None)
        if clash:
            _drop(notes, "slab", sid, "", f"it overlaps locked slab {clash}")
            continue
        slabs[marks.free(sid, set(lk_slabs))] = s
    slabs.update(lk_slabs)

    # locked footings follow their columns: a locked column by mark, a regenerated one by where it stood
    fdns, under = {}, {}
    for fid, f in lk_fdns.items():
        keep = []
        for cid in f.columns:
            if cid in lk_cols:
                keep.append(cid)
                continue
            was = old.columns.get(cid)
            now = next((k for k, c in cols.items() if k not in lk_cols and was is not None
                        and math.hypot(c.x - was.x, c.y - was.y) < MERGE_DIST), None)
            if now:
                keep.append(now)
        if not keep:
            _drop(notes, "footing", fid, "", "none of its columns is left")
            continue
        fdns[fid] = f.model_copy(update={"columns": keep})
        for cid in keep:
            under[cid] = fid
    for fid, f in fresh.footings.items():
        cid = renamed.get(f.columns[0])
        if cid is None:
            _drop(notes, "footing", fid, "", f"its column {f.columns[0]} was dropped")
            continue
        if cid in under:
            continue                                   # a locked footing stands under it
        fdns[marks.free(_footing_mark(cid), set(lk_fdns) | set(fdns))] = FootingSpec(columns=[cid])
        under[cid] = fid
    for cid in lk_cols:
        if cid not in under:
            fdns[marks.free(_footing_mark(cid), set(lk_fdns) | set(fdns))] = FootingSpec(columns=[cid])
    return StructureDoc(source="auto+edits", columns=cols, beams=beams, slabs=slabs, footings=fdns)


def frame(doc: ProjectDoc) -> tuple[StructureDoc, list[dict]]:
    """Frame the structure sheet as scheme.generate does, with the starting column sizes a design run would
    use. When the document already has a structure, its locked members are kept (regenerate)."""
    project = project_from_doc(doc)
    scheme = generate_checked(project)
    preliminary_column_sizes(scheme, project, floors(project))
    st = _to_doc(scheme)
    notes = list(scheme.notes)
    if doc.structure is not None:
        st = _keep_locked(doc.structure, st, notes)
    return st, notes


# --------------------------------------------------------------------------------- document -> scheme
def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _fixed(params: dict, names) -> dict[str, float]:
    return {k: _num(params[k]) for k in names if _num(params.get(k)) is not None}


END_CONDITIONS = ("auto", "pinned", "free")


def _ends(params: dict) -> tuple[str, str]:
    """A beam's end conditions from its params; anything else than pinned or free is a rigid joint."""
    return tuple(params.get(k) if params.get(k) in ("pinned", "free") else "auto" for k in ("end_a", "end_b"))


ROLES = ("auto", "floor", "plinth", "tie", "spandrel")


def _role_param(params: dict) -> str:
    return params.get("role") if params.get("role") in ROLES else "auto"


def _flange_param(params: dict) -> str:
    return params.get("flange") if params.get("flange") in ("none", "T", "L") else "auto"


def _covered(intervals: list[tuple[float, float]], lo: float, hi: float) -> tuple[float, float] | None:
    """The first gap in [lo, hi] that the intervals leave open, or None when they cover it."""
    reach = lo
    for a, b in sorted(intervals):
        if a > reach + TOL:
            break
        reach = max(reach, b)
    return None if reach >= hi - TOL else (reach, hi)


def _horizontal(x1, y1, x2, y2) -> bool:
    return abs(y1 - y2) < TOL


def _on_walls(bm: Beam, walls) -> bool:
    if bm.horizontal:
        ivs = [(min(w.x1, w.x2), max(w.x1, w.x2)) for w in walls if w.horizontal and abs(w.y1 - bm.y1) < TOL]
        return _covered(ivs, min(bm.x1, bm.x2), max(bm.x1, bm.x2)) is None
    if abs(bm.x1 - bm.x2) < TOL:
        ivs = [(min(w.y1, w.y2), max(w.y1, w.y2)) for w in walls if not w.horizontal and abs(w.x1 - bm.x1) < TOL]
        return _covered(ivs, min(bm.y1, bm.y2), max(bm.y1, bm.y2)) is None
    return False


def scheme_from_structure(doc: ProjectDoc, project: Project) -> Scheme:
    st = doc.structure
    plan = project.plans[project.structure_sheet]
    walls = [w for w in plan.walls if w.t >= MAIN_WALL_T]
    partitions = [w for w in plan.walls if w.t < MAIN_WALL_T]
    notes: list[dict] = []
    locked = sum(m.locked for g in (st.columns, st.beams, st.slabs, st.footings) for m in g.values())
    _note(notes, "info", "SCH-USER", f"structure from the project document ({st.source}): {len(st.columns)} columns, "
          f"{len(st.beams)} beam spans, {len(st.slabs)} slab panels, {locked} locked", "")

    columns = []
    for cid, c in st.columns.items():
        fx = _fixed(c.params, ("b",) if c.shape == "circle" else ("b", "d"))
        b = fx.get("b", c.b)
        d = b if c.shape == "circle" else fx.get("d", c.d)
        columns.append(Column(cid, c.x, c.y, b, d, c.note, c.shape, tuple(fx), "" if c.type == "default" else c.type))

    xs = sorted({_r(c.x) for c in columns})
    ys = sorted({_r(c.y) for c in columns})
    grids_x = [(str(i + 1), x) for i, x in enumerate(xs)]
    grids_y = [(chr(ord("A") + i), y) for i, y in enumerate(ys)]
    gx = {x: n for n, x in grids_x}
    gy = {y: n for n, y in grids_y}

    beams = []
    for bid, s in st.beams.items():
        fx = _fixed(s.params, ("b", "D"))
        horiz = _horizontal(s.x1, s.y1, s.x2, s.y2)
        name = gy.get(_r(s.y1), f"y{_r(s.y1):g}") if horiz else gx.get(_r(s.x1), f"x{_r(s.x1):g}")
        line = f"{'P' if s.group == 'plinth' else ''}{'H' if horiz else 'V'}-{name}"
        bm = Beam(bid, s.x1, s.y1, s.x2, s.y2, fx.get("b", s.b), fx.get("D", s.D), s.group, True, line=line,
                  fixed=tuple(fx), ends=_ends(s.params), flange=_flange_param(s.params),
                  role=_role_param(s.params))
        if s.group == "floor":
            bm.on_wall = _on_walls(bm, walls)
            if not bm.on_wall:
                bm.note = f"no wall on this line: visible beam drop in {_room_at(plan, (s.x1 + s.x2) / 2, (s.y1 + s.y2) / 2)}"
                _note(notes, "info", "SCH-DROP", bm.note, bm.id)
        beams.append(bm)

    fp = _footprint(plan)
    panels = []
    for sid, s in st.slabs.items():
        t = _num(s.params.get("t"))
        sk = _num(s.params.get("sunk")) if s.kind == "slab" else None
        p = Panel(sid, s.x0, s.y0, s.x1, s.y1, s.kind, label=s.label, t=None if t is None else t / 1000,
                  sunk=None if sk is None else sk / 1000)
        if s.kind == "slab":                                   # flat slab: the drop panel and the column head the user set
            dr, hd = _num(s.params.get("drop")), _num(s.params.get("head"))
            p.drop = None if dr is None else dr / 1000
            p.head = 0.0 if hd is None else hd / 1000
        if s.kind == "cantilever":
            p.edge = s.edge
            near, edge = {"S": (s.y1, fp.y0), "N": (s.y0, fp.y1), "W": (s.x1, fp.x0), "E": (s.x0, fp.x1)}[s.edge]
            p.support_beam = f"{'h' if s.edge in 'NS' else 'v'}:{edge if abs(near - edge) < TOL else near}"
            proj = (s.y1 - s.y0) if s.edge in "NS" else (s.x1 - s.x0)
            if proj > 1.5:
                _note(notes, "warning", "SCH-CANT", f"cantilever projects {proj:.2f} m; above 1.5 m needs a back-span check", sid)
            # the beam carrying a balcony gets depth for torsion, as the generator gives it
            for bm in beams:
                if bm.group != "floor":
                    continue
                if s.edge in "NS" and bm.horizontal and abs(bm.y1 - (s.y1 if s.edge == "S" else s.y0)) < TOL \
                   and min(bm.x1, bm.x2) < s.x1 and max(bm.x1, bm.x2) > s.x0 \
                   or s.edge in "EW" and not bm.horizontal and abs(bm.x1 - (s.x1 if s.edge == "W" else s.x0)) < TOL \
                   and min(bm.y1, bm.y2) < s.y1 and max(bm.y1, bm.y2) > s.y0:
                    if "D" not in bm.fixed:
                        bm.D = max(bm.D, 0.45)
                    bm.note = (bm.note + "; " if bm.note else "") + f"supports balcony {sid} (torsion)"
        panels.append(p)

    for w in partitions:
        _note(notes, "info", "SCH-PART",
              f"{w.t * 1000:.0f} mm partition ({w.x1:g},{w.y1:g})-({w.x2:g},{w.y2:g}) carried by the slab as an equivalent load", "")
    if any(p.kind == "stair" for p in panels):
        _note(notes, "limit", "LIM-STAIR", "stair flights and landings are applied as loads on the well beams; "
              "the stair itself is not designed in Phase 0", "")

    scheme = Scheme(columns, beams, panels, grids_x, grids_y, notes)
    for fid, f in st.footings.items():
        t = REGISTRY.get(f.type)
        names = tuple(p.name for p in t.params) if t is not None and t.status == "designed" else ("Bx", "By", "D")
        fixed = _fixed(f.params, names)
        if t is not None and t.status == "designed":                 # choice parameters (text) carry as they are, 'auto' leaves them to the engine
            fixed.update({p.name: f.params[p.name] for p in t.params if p.choices and f.params.get(p.name) in p.choices and f.params[p.name] != "auto"})
        group = len(f.columns) > 1 and t is not None and t.status == "designed" and t.family == "footing"
        for cid in f.columns:
            scheme.footings[cid] = {"id": fid if len(f.columns) == 1 or group else f"{fid}-{cid}", "spec": fid, "type": f.type,
                                    "columns": list(f.columns), "group": group, "fixed": fixed}
    _parking_check(project, columns, notes)
    return scheme


# --------------------------------------------------------------------------------------------- checks
FLAT_SLAB_TYPES = ("slab.flat_plate", "slab.flat_slab", "slab.waffle_flat")


def _err(notes, code, message, where=""):
    _note(notes, "error", code, message, where)


def _member_type(family: str, m, families):
    """(type, chosen by the user?) for a member; None for stair and lift wells, which are not slabs."""
    if m.type != "default":
        return REGISTRY.get(m.type), True
    a = for_panel(m.kind, families) if family == "slab" else families[family]
    return (REGISTRY[a.type] if a else None), False


def _edges(s: SlabSpec):
    """(side, axis, coordinate, lo, hi) of each edge that must rest on beams."""
    sides = {"S": ("h", s.y0, s.x0, s.x1), "N": ("h", s.y1, s.x0, s.x1),
             "W": ("v", s.x0, s.y0, s.y1), "E": ("v", s.x1, s.y0, s.y1)}
    if s.kind == "cantilever":
        support = {"S": "N", "N": "S", "W": "E", "E": "W"}[s.edge]   # it hangs off the building on that side
        return [(support, *sides[support])]
    return [(k, *v) for k, v in sides.items()]


def _beam_intervals(beams, axis: str, coord: float, group: str = "floor"):
    out = []
    for b in beams:
        if b.group != group:
            continue
        if axis == "h" and abs(b.y1 - b.y2) < TOL and abs(b.y1 - coord) < TOL:
            out.append((min(b.x1, b.x2), max(b.x1, b.x2)))
        elif axis == "v" and abs(b.x1 - b.x2) < TOL and abs(b.x1 - coord) < TOL:
            out.append((min(b.y1, b.y2), max(b.y1, b.y2)))
    return out


def _rule(key: str, mid: str, m, st: StructureDoc, basis: dict | None = None) -> str | None:
    """Why the member breaks the rule, or None."""
    if key in ("one_column", "two_or_more_columns", "two_columns"):
        n = len(m.columns)
        want = {"one_column": n == 1, "two_or_more_columns": n >= 2, "two_columns": n == 2}[key]
        return None if want else f"{mid} has {n} column{'s' if n != 1 else ''}"
    if key == "all_columns":
        missing = [c for c in st.columns if c not in m.columns]
        return None if not missing else f"{mid} leaves out {', '.join(missing[:6])}{', ...' if len(missing) > 6 else ''}"
    if key == "pile_data":
        b = basis or {}
        if b.get("pile_layers") or float(b.get("pile_capacity") or 0) > 0:
            return None
        return f"{mid} has no pile data: the design basis needs pile_layers or pile_capacity"
    if key == "circle":
        return None if m.shape == "circle" else f"{mid} is {m.shape}"
    if key == "no_beams_inside":
        for side, axis, coord, lo, hi in _edges(m):
            neighbour = any(o is not m and o.kind == "slab" and _touches(o, axis, coord, lo, hi) for o in st.slabs.values())
            if neighbour and any(min(b, hi) - max(a, lo) > TOL for a, b in _beam_intervals(st.beams.values(), axis, coord)):
                return f"{mid} has a beam on its {side} edge, inside the building"
        return None
    return None


def _touches(o: SlabSpec, axis: str, coord: float, lo: float, hi: float) -> bool:
    """Does slab o lie across the line on the other side, overlapping [lo, hi]?"""
    if axis == "h":
        on = abs(o.y0 - coord) < TOL or abs(o.y1 - coord) < TOL
        return on and min(o.x1, hi) - max(o.x0, lo) > TOL
    on = abs(o.x0 - coord) < TOL or abs(o.x1 - coord) < TOL
    return on and min(o.y1, hi) - max(o.y0, lo) > TOL


def _check_params(mid: str, family: str, t, params: dict, notes):
    if t is not None and t.status == "designed" and t.params:
        known = {p.name: p for p in t.params}          # a designed type takes the parameters it declares, no others
    else:
        known = {p.name: p for p in REGISTRY[SIZED_BY[family]].params if p.name in FAMILY_SIZES[family]}
        if t is not None:
            known.update({p.name: p for p in t.params})
    label = t.label if t is not None else family
    for k, v in params.items():
        p = known.get(k)
        if p is None:
            _err(notes, "PARAM-UNKNOWN", f"{mid}: {k} is not a parameter of {label} "
                 f"(it has {', '.join(known) or 'none'})", mid)
            continue
        if v == "auto":
            continue
        if p.choices:
            if v not in p.choices:
                _err(notes, "PARAM-CHOICE", f"{mid}.{k}: {v!r} is not one of {', '.join(map(str, p.choices))}", mid)
                continue
        elif _num(v) is None:
            _err(notes, "PARAM-VALUE", f"{mid}.{k}: expected a number in {p.unit} or 'auto', got {v!r}", mid)
            continue
        elif (p.min is not None and v < p.min) or (p.max is not None and v > p.max):
            rng = f"{p.min:g} to {p.max:g}" if p.min is not None and p.max is not None else \
                  f"at least {p.min:g}" if p.min is not None else f"at most {p.max:g}"
            _err(notes, "PARAM-RANGE", f"{mid}.{k} = {v:g} {p.unit} is outside the range for {p.label.lower()} "
                 f"({rng} {p.unit})", mid)
            continue
        if p.status != "designed":
            when = f" (phase {p.phase})" if p.phase else ""
            _note(notes, "warning", "PARAM-PLANNED", f"{mid}.{k}: {p.label} is {p.status}{when}; the engine does not "
                  "use it yet", mid)


def _check_types(st: StructureDoc, families, notes, basis: dict | None = None):
    for family, group in (("column", st.columns), ("beam", st.beams), ("slab", st.slabs), ("footing", st.footings)):
        for mid, m in group.items():
            t, user = _member_type(family, m, families)
            if user and t is None:
                _err(notes, "TYPE-UNKNOWN", f"{mid}: unknown member type {m.type!r}", mid)
                continue
            if user and t.family != family:
                _err(notes, "TYPE-FAMILY", f"{mid}: {m.type} is a {t.family} type, not a {family} type", mid)
                continue
            if t is not None:
                if user and t.status != "designed":
                    when = f" (phase {t.phase})" if t.phase else ""
                    _note(notes, "warning", "TYPE-PLANNED", f"{mid}: {t.label} is {t.status}{when}: its loads are carried, "
                          "it is not designed", mid)
                if family == "column" and t.shapes and m.shape not in t.shapes:
                    _err(notes, "TYPE-SHAPE", f"{mid}: {t.label} takes {' or '.join(t.shapes)} columns; this one is "
                         f"{m.shape}", mid)
                for key in t.rules:
                    why = _rule(key, mid, m, st, basis)
                    if why:
                        _err(notes, "TYPE-RULE", f"{RULES[key]['text']}: {why}", mid)
            _check_params(mid, family, t, m.params, notes)


def _axis(b: BeamSpec) -> bool:
    return abs(b.y1 - b.y2) < TOL or abs(b.x1 - b.x2) < TOL


def _inside(b: BeamSpec, x: float, y: float) -> bool:
    """(x, y) on beam b, away from both its ends."""
    if abs(b.y1 - b.y2) < TOL:
        return abs(y - b.y1) < TOL and min(b.x1, b.x2) + TOL < x < max(b.x1, b.x2) - TOL
    if abs(b.x1 - b.x2) < TOL:
        return abs(x - b.x1) < TOL and min(b.y1, b.y2) + TOL < y < max(b.y1, b.y2) - TOL
    return False


def _at(x, y, px, py) -> bool:
    return math.hypot(x - px, y - py) < TOL


def _check_geometry(st: StructureDoc, notes):
    beams = list(st.beams.items())
    cols = list(st.columns.items())
    for bid, b in beams:
        if not _axis(b):
            _err(notes, "GEO-SKEW", f"{bid} is not along X or Y; only X and Y beams are analysed until phase E", bid)
    for i, (a, ca) in enumerate(cols):
        for k, cb in cols[i + 1:]:
            gap = math.hypot(ca.x - cb.x, ca.y - cb.y)
            if gap < MERGE_DIST:
                _err(notes, "GEO-CLOSE", f"{a} and {k} are {gap * 1000:.0f} mm apart; columns closer than "
                     f"{MERGE_DIST * 1000:.0f} mm act as one: delete or move one", f"{a}, {k}")
    for bid, b in beams:
        seen = set()
        pts = [(cid, c.x, c.y) for cid, c in cols]
        pts += [(oid, x, y) for oid, o in beams if oid != bid and o.group == b.group for x, y in ((o.x1, o.y1), (o.x2, o.y2))]
        for who, x, y in pts:
            key = (_r(x), _r(y))
            if key not in seen and _inside(b, x, y):
                seen.add(key)
                _err(notes, "GEO-SPLIT", f"{who} meets {bid} at ({x:g}, {y:g}), part way along it: split {bid} there "
                     "so the two are joined", bid)
    for i, (aid, a) in enumerate(beams):
        for bid, b in beams[i + 1:]:
            if a.group != b.group or not (_axis(a) and _axis(b)):
                continue
            h, v = (a, b) if abs(a.y1 - a.y2) < TOL else (b, a)
            if abs(h.y1 - h.y2) >= TOL or abs(v.x1 - v.x2) >= TOL:
                continue
            x, y = v.x1, h.y1
            if _inside(h, x, y) and _inside(v, x, y):
                _note(notes, "warning", "GEO-CROSS", f"{aid} and {bid} cross at ({x:g}, {y:g}) without a joint; split both "
                      "there so they carry each other", f"{aid}, {bid}")
    floor_beams = [b for _, b in beams if b.group == "floor"]
    for sid, s in st.slabs.items():
        if s.kind == "slab" and s.type in FLAT_SLAB_TYPES:        # rests on columns: an edge needs no beam, its corners need columns
            for cx, cy in ((s.x0, s.y0), (s.x1, s.y0), (s.x1, s.y1), (s.x0, s.y1)):
                if not any(_at(cx, cy, c.x, c.y) for _, c in cols):
                    _err(notes, "GEO-FLAT-CORNER", f"{sid} is a flat slab, so it rests on a column at each corner, and there is "
                         f"none at ({cx:g}, {cy:g}): add a column there or give the panel another type", sid)
            continue
        for side, axis, coord, lo, hi in _edges(s):
            gap = _covered(_beam_intervals(floor_beams, axis, coord), lo, hi)
            if gap:
                _err(notes, "GEO-EDGE", f"{sid}: its {side} edge has no beam under it from {gap[0]:g} to {gap[1]:g} m, so "
                     "its load would have nowhere to go: add a beam there", sid)
    ends = [(x, y) for _, b in beams for x, y in ((b.x1, b.y1), (b.x2, b.y2))]
    for cid, c in cols:
        if not any(_at(x, y, c.x, c.y) for x, y in ends):
            _note(notes, "warning", "GEO-ALONE", f"{cid} has no beam framing into it", cid)
    for bid, b in beams:
        declared = _ends(b.params)
        for (x, y), d in zip(((b.x1, b.y1), (b.x2, b.y2)), declared):
            if d == "free" or any(_at(x, y, c.x, c.y) for _, c in cols):
                continue
            if any(oid != bid and o.group == b.group and (_at(x, y, o.x1, o.y1) or _at(x, y, o.x2, o.y2) or _inside(o, x, y))
                   for oid, o in beams):
                continue
            _note(notes, "warning", "GEO-FREE", f"{bid} ends at ({x:g}, {y:g}) on no column or beam: it is a cantilever "
                  "there; set its end to FREE to say so", bid)
    _check_ends(beams, cols, notes)
    _check_roles(beams, notes)


def _check_roles(beams, notes):
    """A role that contradicts the level the beam is on: plinth belongs to the plinth level, spandrel to a floor."""
    for bid, b in beams:
        role = _role_param(b.params)
        if role == "plinth" and b.group != "plinth":
            _err(notes, "ROLE-GROUP", f"{bid} is a floor beam, so its role cannot be plinth; plinth beams are the ones "
                 "drawn on the plinth level", bid)
        elif role == "spandrel" and b.group == "plinth":
            _err(notes, "ROLE-GROUP", f"{bid} is a plinth beam, so its role cannot be spandrel (a spandrel edges a floor)", bid)


def _check_ends(beams, cols, notes):
    """Beam end conditions that would leave a member or a joint with nothing to hold it."""
    def rigid_at(bid, group, x, y):
        """Something that resists rotation at (x, y): a column, or another beam that is rigid there."""
        if any(_at(x, y, c.x, c.y) for _, c in cols):
            return True
        for oid, o in beams:
            if oid == bid or o.group != group:
                continue
            od = _ends(o.params)
            for (ox, oy), k in zip(((o.x1, o.y1), (o.x2, o.y2)), od):
                if _at(x, y, ox, oy) and k == "auto":
                    return True
        return False

    def touched(bid, group, x, y):
        return any(_at(x, y, c.x, c.y) for _, c in cols) or any(
            oid != bid and o.group == group and (_at(x, y, o.x1, o.y1) or _at(x, y, o.x2, o.y2))
            for oid, o in beams)

    for bid, b in beams:
        kinds = []
        for (x, y), d in zip(((b.x1, b.y1), (b.x2, b.y2)), _ends(b.params)):
            held = touched(bid, b.group, x, y)
            if d == "pinned" and not held:
                _err(notes, "ENDS-PIN", f"{bid}: pinned at ({x:g}, {y:g}) where it rests on nothing; a pin needs a "
                     "column or a beam under it (use FREE for a cantilever tip)", bid)
            elif d == "pinned" and not rigid_at(bid, b.group, x, y):
                _err(notes, "ENDS-ROT", f"{bid}: pinned at ({x:g}, {y:g}) where every member meeting it is pinned or "
                     "free, so nothing holds the joint against rotation; leave one of them rigid", bid)
            kinds.append("free" if d == "free" or not held else d)
        if kinds[0] == "free" and kinds[1] == "free":
            _err(notes, "ENDS-MECH", f"{bid} is free at both ends, so nothing holds it: fix one end", bid)
        elif "free" in kinds and "pinned" in kinds:
            _err(notes, "ENDS-MECH", f"{bid} is free at one end and pinned at the other: a mechanism; make the pinned "
                 "end rigid", bid)


def check(doc: ProjectDoc) -> list[dict]:
    """Types, parameters and geometry of the structure, without designing. Notes with severity "error" stop
    a design run; warnings and info go into the results notes."""
    st = doc.structure
    if st is None:
        try:
            st, _ = frame(doc)
        except ValueError as exc:
            return [{"severity": "error", "code": "FRM-NONE", "message": f"the structure could not be framed: {exc}",
                     "where": ""}]
    notes: list[dict] = []
    _check_types(st, resolve(doc.defaults), notes, doc.basis)
    _check_geometry(st, notes)
    return notes


def errors(notes: list[dict]) -> list[dict]:
    return [n for n in notes if n["severity"] == "error"]
