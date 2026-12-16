"""Build the analysis model from the scheme: nodes, members, diaphragms, gravity and wind load
cases, and seismic weights (IS 875 Parts 1-3, IS 1893 cl 7.3). Units: kN, m."""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np

from ..codes import is456, is875, is1893
from ..design import ribs
from ..model import Beam, Panel, Project, Rect, Scheme
from .frame3d import Diaphragm, Element, Frame, LoadCase, Releases, circle_section, rect_section

TOL = 0.01
G_ACC = 9.81
BEAM_TORSION_FACTOR = 0.10     # IS 456 cl 41.1: compatibility torsion may be neglected
STRIP_WIDTH = 0.5              # a flat slab's lateral frame: slab strips of this fraction of the frame width l2 (practice value, VERIFY)
STRIP_CRACK = 0.25             # and the share of their gross stiffness they keep when cracked (practice value, ACI 318 6.6.3.1.2)


@dataclass
class Model:
    project: Project
    scheme: Scheme
    frame: Frame
    levels: list
    slab_t: dict
    beam_el: dict = field(default_factory=dict)        # "Level:Bk" -> element index
    strip_el: dict = field(default_factory=dict)       # "Level:STRIPk" -> element index: slab strips of a flat slab (stiffness only, no loads, not designed)
    slab_col_moments: dict = field(default_factory=dict)   # (column key, "bottom"|"top") -> {"mux", "muy"}: (dead, live) kN.m a flat slab puts into the column end
    flat: dict = field(default_factory=dict)           # results of the flat slab design: {"punch": {level: {column id: record}}, "drop": {level: mm}}
    end_kind: dict = field(default_factory=dict)       # "Level:Bk" -> (start, far): rigid | pinned | free
    eq_torque: dict = field(default_factory=dict)      # element -> largest line torque (kN.m/m) a slab hangs on it
    col_el: dict = field(default_factory=dict)         # "Level:Ck" (bottom level) -> element index
    node_at: dict = field(default_factory=dict)        # (level index, x, y) -> node
    cases: dict = field(default_factory=dict)          # name -> LoadCase
    panel_loads: list = field(default_factory=list)    # per level and panel: dead, live, occupancy
    seismic: list = field(default_factory=list)        # per diaphragm level
    wind: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)
    base_z: float = 0.0


def _note(m: Model, severity, code, message, where=""):
    m.notes.append({"severity": severity, "code": code, "message": message, "where": where})


def initial_slab_thickness(panels: list[Panel], fy: float) -> float:
    """IS 456 cl 24.1 Note 2 span/overall-depth 32 (continuous) x 0.8 for Fe500 -> lx/28 conservatively,
    minimum 125 mm, in 25 mm steps; refined by the slab design check."""
    lx = max((p.lx for p in panels if p.kind == "slab" and not p.flat), default=3.0)
    ratio = 32 * (0.8 if fy >= 500 else 1.0)
    t = max(0.125, math.ceil(lx / ratio / 0.025 - 1e-9) * 0.025)
    for p in panels:                        # a flat slab spans its longer side with no beams: about span/28 to start (cl 31.2.1)
        if p.kind == "slab" and p.flat and not p.rib:
            t = max(t, math.ceil(p.ly / 28.0 / 0.025 - 1e-9) * 0.025)
    for p in panels:                        # ribs: a flanged beam, about span/20 to start (cl 30.4); a waffle on columns span/22 of the longer side
        if p.kind == "slab" and p.rib:
            span = p.ly if p.flat else p.lx
            t = max(t, 0.15, math.ceil(span / (22.0 if p.rib["kind"] == "waffle" else 20.0) / 0.025 - 1e-9) * 0.025)
    return t


def column_area(c) -> float:
    return math.pi * c.b * c.b / 4 if c.shape == "circle" else c.b * c.d


def column_section(c):
    return circle_section(c.b) if c.shape == "circle" else rect_section(c.b, c.d)


def cantilever_thickness(projection: float, t_slab: float) -> float:
    """Root thickness so that l/d stays near 7 x 1.3 (IS 456 cl 23.2.1), 25 mm steps."""
    return max(t_slab, math.ceil((projection / 9.0 + 0.03) / 0.025 - 1e-9) * 0.025)


def _sheet_plan(project: Project, level):
    return project.plans.get(level.sheet_above) if level.sheet_above else None


def _occupancy(project: Project, level, panel: Panel) -> tuple[str, list[str]]:
    plan = _sheet_plan(project, level)
    if panel.kind == "cantilever":
        return "balcony", ["BALCONY"]
    if panel.kind == "stair":
        return "stair", ["STAIR"]
    names = [lb.text for lb in plan.labels if panel.x0 - TOL < lb.x < panel.x1 + TOL
             and panel.y0 - TOL < lb.y < panel.y1 + TOL] if plan else []
    tags = [is875.occupancy_of(n) for n in names]
    if level.kind == "roof":
        tags = [t if t in ("lift_machine", "stair") else "roof" for t in tags] or ["roof"]
    tags = tags or ["room"]
    gov = max(tags, key=lambda t: is875.IMPOSED.get(t, 2.0))
    return gov, names


def _edge_pieces(panel: Panel, w: float, mode: str):
    """Line loads on the four edges: {(side): [(g0, g1, q0, q1)]} in global coordinates along the edge."""
    Lx, Ly = panel.x1 - panel.x0, panel.y1 - panel.y0
    lx = min(Lx, Ly)
    out = {}
    for side, (g0, g1) in (("S", (panel.x0, panel.x1)), ("N", (panel.x0, panel.x1)),
                           ("W", (panel.y0, panel.y1)), ("E", (panel.y0, panel.y1))):
        Le = g1 - g0
        if mode == "stair":
            out[side] = [(g0, g1, w * Lx * Ly / 4 / Le, w * Lx * Ly / 4 / Le)]
            continue
        if mode == "oneway":
            long_side = Le >= max(Lx, Ly) - 1e-9
            out[side] = [(g0, g1, w * lx / 2, w * lx / 2)] if long_side else []
            continue
        h = lx / 2
        pk = min(h, Le / 2)
        pcs = [(g0, g0 + pk, 0.0, w * pk)]
        if Le > 2 * h + 1e-9:
            pcs.append((g0 + h, g1 - h, w * h, w * h))
        pcs.append((g1 - pk, g1, w * pk, 0.0))
        out[side] = pcs
    return out


class _Builder:
    def __init__(self, project: Project, scheme: Scheme, slab_t: dict | None, base_springs: dict | None = None):
        self.base_springs = base_springs or {}
        self.p = project
        self.s = scheme
        self.b = project.basis
        self.f = Frame()
        levels = project.levels
        self.levels = levels
        self.base_z = next(lv.z for lv in levels if lv.kind == "plinth")
        default_t = initial_slab_thickness(scheme.panels, self.b.fy)
        self.slab_t = {lv.name: round((slab_t or {}).get(lv.name, default_t), 3) for lv in levels if lv.kind in ("floor", "roof")}
        self.m = Model(project, scheme, self.f, levels, self.slab_t, base_z=self.base_z)
        self._col_id = {(round(c.x, 3), round(c.y, 3)): c.id for c in scheme.columns}

    # ---------------------------------------------------------------- geometry
    def build_geometry(self):
        f, m = self.f, self.m
        Ec = is456.ec(self.b.fck_column) * 1e3
        Eb = is456.ec(self.b.fck_beam) * 1e3
        for li, lv in enumerate(self.levels):
            for c in self.s.columns:
                n = f.node(c.x, c.y, lv.z)
                m.node_at[(li, round(c.x, 3), round(c.y, 3))] = n
                if lv.kind == "foundation":
                    k = self.base_springs.get(c.id)
                    if k is not None and k[2] > 0.0:
                        # on the soil: the footing is held against sliding and twist, the vertical and the two rocking
                        # DOFs are springs (design.soil.base_springs); everything else stays fixed
                        f.restrain(n, (1, 1, 0, 0, 0, 1))
                        f.spring(n, k)
                    else:
                        f.fixed.add(n)
        for li, lv in enumerate(self.levels[:-1]):
            for c in self.s.columns:
                n1 = m.node_at[(li, round(c.x, 3), round(c.y, 3))]
                n2 = m.node_at[(li + 1, round(c.x, 3), round(c.y, 3))]
                # local y = global X (width b), local z = global Y (depth d): Iy = b d^3/12, Iz = d b^3/12
                sec = column_section(c)
                e = f.add(Element(n1, n2, Ec, Ec / 2.4, sec, "column", f"{lv.name}:{c.id}", 0.70))
                m.col_el[f"{lv.name}:{c.id}"] = e
        for li, lv in enumerate(self.levels):
            if lv.kind == "foundation":
                continue
            group = "plinth" if lv.kind == "plinth" else "floor"
            made = []
            for bm in self.s.beams:
                if bm.group != group:
                    continue
                n1 = self._node(li, bm.x1, bm.y1)
                n2 = self._node(li, bm.x2, bm.y2)
                bb, DD = bm.size(lv.name)
                sec = rect_section(bb, DD)
                sec.J *= BEAM_TORSION_FACTOR       # cracked torsional stiffness: compatibility torsion relieved
                e = f.add(Element(n1, n2, Eb, Eb / 2.4, sec, "beam", f"{lv.name}:{bm.id}", 0.35))
                m.beam_el[f"{lv.name}:{bm.id}"] = e
                made.append((bm, e))
            self._end_conditions(lv, made)
            if lv.kind in ("floor", "roof"):
                self._flat_strips(li, lv)


    def _waffle_head(self, lv, p) -> float:
        """Side of the solid head round the columns of a waffle on columns, m: the user's, else the one the punching search has
        settled on for this level (carried between passes like the drop panels), else a third of the shorter span (cl 31.2.2's drop)."""
        if p.rib.get("head"):
            return p.rib["head"] / 1000.0
        carried = getattr(self.s, "flat_head", {}).get(lv.name)
        return carried if carried else ribs.default_head(p.lx)

    def _flat_strips(self, li, lv):
        """Slab strips along the column lines of column-supported slabs, for the lateral stiffness of the slab-column
        frame (IS 456 cl 31.5.1: equivalent frames on column lines). A strip is a beam of the slab's thickness and
        STRIP_WIDTH of the frame width (the panel half on each side of the line), cracked to STRIP_CRACK. It carries no
        load, so the gravity design (direct design method) and the column loads do not depend on it, and it is not in
        beam_el, so no beam design, resizing or pattern run sees it. A column line that has a beam gets no strip."""
        flat = [p for p in self.s.panels if p.kind == "slab" and p.flat]
        if not flat:
            return
        f, m = self.f, self.m
        Es = is456.ec(self.b.fck_slab) * 1e3
        seen, k = set(), 0
        for p in flat:
            for side in "SNWE":
                horiz = side in "SN"
                coord = {"S": p.y0, "N": p.y1, "W": p.x0, "E": p.x1}[side]
                lo, hi = (p.x0, p.x1) if horiz else (p.y0, p.y1)
                on = sorted((c.x if horiz else c.y) for c in self.s.columns
                            if abs((c.y if horiz else c.x) - coord) < TOL and lo - TOL <= (c.x if horiz else c.y) <= hi + TOL)
                for a, b in zip(on, on[1:]):
                    key = (horiz, round(coord, 3), round(a, 3), round(b, 3))
                    if key in seen:
                        continue
                    seen.add(key)
                    if any(True for _ in self._beams_on(lv, horiz, coord, a, b)):
                        continue
                    frame_w = 0.0                     # the frame is bounded by the centre-line of the panel on each side of the line
                    for q in flat:
                        qc = (q.y0, q.y1) if horiz else (q.x0, q.x1)
                        qa, qb = (q.x0, q.x1) if horiz else (q.y0, q.y1)
                        if min(qb, b) - max(qa, a) > TOL and any(abs(coord - v) < TOL for v in qc):
                            frame_w += (qc[1] - qc[0]) / 2
                    t = p.t if p.t is not None else self.slab_t.get(lv.name, 0.15)
                    if p.rib:                         # a waffle's strip has the stiffness of its T ribs, not of a solid slab
                        t = ribs.stiff_depth(p.rib, t * 1000) / 1000
                    n1 = self._node(li, a if horiz else coord, coord if horiz else a)
                    n2 = self._node(li, b if horiz else coord, coord if horiz else b)
                    sec = rect_section(STRIP_WIDTH * frame_w, t)
                    sec.J *= BEAM_TORSION_FACTOR
                    name = f"{lv.name}:STRIP{k}"
                    m.strip_el[name] = f.add(Element(n1, n2, Es, Es / 2.4, sec, "beam", name, STRIP_CRACK))
                    k += 1

    def _end_conditions(self, lv, made):
        """End conditions of the beams of one level. A beam end that touches no column and no other beam
        is a cantilever tip (free, nothing to release). A declared pinned end releases the two bending
        rotations into its support; a declared free end on a node that other members share is detached
        from it. Torsion stays connected, so a pinned beam cannot spin about its own axis."""
        f, m = self.f, self.m
        touch = defaultdict(int)
        for el in f.elements:
            touch[el.n1] += 1
            touch[el.n2] += 1
        for bm, e in made:
            el = f.elements[e]
            decl, kind = [], []
            for d, n in zip(bm.ends, (el.n1, el.n2)):
                alone = touch[n] == 1 and not f.is_support(n)
                if d == "pinned" and alone:
                    raise ValueError(f"{bm.id}: a pinned end needs a column or beam to rest on; "
                                     f"({f.xyz[n][0]:g}, {f.xyz[n][1]:g}) has none")
                decl.append("auto" if alone else d)
                kind.append("free" if (alone or d == "free") else "pinned" if d == "pinned" else "rigid")
            el.releases = Releases.of(*decl)
            m.end_kind[f"{lv.name}:{bm.id}"] = tuple(kind)

    def _node(self, li, x, y):
        key = (li, round(x, 3), round(y, 3))
        if key not in self.m.node_at:
            self.m.node_at[key] = self.f.node(x, y, self.levels[li].z)
        return self.m.node_at[key]

    # ---------------------------------------------------------------- helpers
    def _beams_on(self, lv, horiz: bool, coord: float, lo: float, hi: float):
        """Beam elements on a line at a level overlapping [lo, hi]; yields (element, beam, g_n1, sign)."""
        group = "plinth" if lv.kind == "plinth" else "floor"
        for bm in self.s.beams:
            if bm.group != group or bm.horizontal != horiz:
                continue
            if horiz and abs(bm.y1 - coord) > TOL:
                continue
            if not horiz and abs(bm.x1 - coord) > TOL:
                continue
            a, b = (bm.x1, bm.x2) if horiz else (bm.y1, bm.y2)
            if min(a, b) >= hi - 1e-9 or max(a, b) <= lo + 1e-9:
                continue
            e = self.m.beam_el.get(f"{lv.name}:{bm.id}")
            if e is None:
                continue
            el = self.f.elements[e]
            g1 = self.f.xyz[el.n1][0] if horiz else self.f.xyz[el.n1][1]
            g2 = self.f.xyz[el.n2][0] if horiz else self.f.xyz[el.n2][1]
            yield e, bm, g1, g2

    def _apply_line(self, case: LoadCase, lv, horiz, coord, pieces, torque=False, sign=-1.0):
        """Apply global-coordinate line-load pieces on the beams of a line; returns load not placed (kN)."""
        placed = 0.0
        total = sum((g1 - g0) * (q0 + q1) / 2 for g0, g1, q0, q1 in pieces)
        for g0, g1, q0, q1 in pieces:
            for e, bm, a, b in self._beams_on(lv, horiz, coord, min(g0, g1), max(g0, g1)):
                lo, hi = max(g0, min(a, b)), min(g1, max(a, b))
                if hi - lo < 1e-9:
                    continue
                ql = q0 + (q1 - q0) * (lo - g0) / (g1 - g0)
                qh = q0 + (q1 - q0) * (hi - g0) / (g1 - g0)
                sl, sh = abs(lo - a), abs(hi - a)
                if sl > sh:
                    sl, sh, ql, qh = sh, sl, qh, ql
                if torque:
                    case.add_torque(e, sl, sh, ql, qh)      # ql, qh already signed in local x
                else:
                    case.add_dist(e, sl, sh, sign * ql, sign * qh)
                placed += (hi - lo) * (ql + qh) / 2
        return total - placed

    # ---------------------------------------------------------------- gravity
    def gravity(self):
        m, b = self.m, self.b
        DL, LL = LoadCase("DL"), LoadCase("LL")
        m.cases.update(DL=DL, LL=LL)
        gw = is875.UNIT_WEIGHT[b.wall_material]
        rcc = is875.UNIT_WEIGHT["rcc"]
        self.mass_items = defaultdict(list)       # level index -> [(W, x, y, own_polar_r2)]
        ratio_ll_dl = []

        for li, lv in enumerate(self.levels):
            if lv.kind == "foundation":
                continue
            t_slab = self.slab_t.get(lv.name, 0.0)
            group = "plinth" if lv.kind == "plinth" else "floor"
            # beam self weight
            for bm in self.s.beams:
                if bm.group != group:
                    continue
                e = m.beam_el[f"{lv.name}:{bm.id}"]
                L = self.f.length(e)
                bb, DD = bm.size(lv.name)
                w = rcc * bb * (DD - (t_slab if group == "floor" else 0.0))
                DL.add_dist(e, 0.0, L, -w, -w)
                self._mass(li, w * L, (bm.x1 + bm.x2) / 2, (bm.y1 + bm.y2) / 2, L * L / 12)
            # walls standing on this level
            self._walls(li, lv, DL, gw)
            if lv.kind not in ("floor", "roof"):
                continue
            # slab panels
            partition = self._partitions(li, lv, gw, t_slab)
            for p in self.s.panels:
                if p.kind == "cantilever":
                    if lv.sheet_above != self.p.structure_sheet:
                        continue
                    self._cantilever(li, lv, p, DL, LL, t_slab)
                    continue
                if p.kind == "lift" and lv.kind != "roof":
                    continue
                occ, names = _occupancy(self.p, lv, p)
                area = (p.x1 - p.x0) * (p.y1 - p.y0)
                if p.kind == "stair" and lv.kind != "roof":
                    dead = b.stair_dead
                    mode = "stair"
                elif p.kind == "stair":
                    dead, mode = b.stair_dead, "stair"
                else:
                    finish = b.terrace_finish if lv.kind == "roof" else b.floor_finish
                    t_p = t_slab if p.t is None else p.t
                    dead = (ribs.self_weight(p.rib, t_p * 1000, rcc) if p.rib else rcc * t_p) + finish
                    if p.rib and p.flat:                 # the solid heads of a waffle on columns
                        dead += ribs.head_weight(p.rib, t_p * 1000, area, self._waffle_head(lv, p), rcc)
                    if p.sunk is not None:               # a depth the user set (0 = flush): the fill that brings it back to level
                        dead += b.sunk_density * p.sunk
                    elif occ == "toilet" and lv.kind != "roof":
                        dead += b.sunk_fill
                    dead += partition.get(p.id, 0.0) / area
                    if p.flat == "slab":                 # the drop panels, a ninth of the panel at their depth (a sixth of the span each way)
                        drop = p.drop if p.drop is not None else getattr(self.s, "flat_drop", {}).get(lv.name, 0.0)
                        dead += rcc * drop / 9.0
                    mode = "oneway" if (p.spanning == "one_way" or p.ly / p.lx > 2.0) and not p.flat else "twoway"
                tank = self.p.tank
                if tank and tank["level"] == lv.name:
                    r = tank["rect"]
                    ov = max(0.0, min(r.x1, p.x1) - max(r.x0, p.x0)) * max(0.0, min(r.y1, p.y1) - max(r.y0, p.y0))
                    dead += tank["load"] * ov / area
                live = is875.IMPOSED.get(occ, 2.0)
                m.panel_loads.append({"level": lv.name, "panel": p.id, "kind": p.kind, "occupancy": occ,
                                      "rooms": names, "dead": round(dead, 3), "live": live, "mode": mode,
                                      "t": t_slab if p.t is None else p.t, "partition": round(partition.get(p.id, 0.0), 2),
                                      "flat": p.flat, "drop": (p.drop if p.drop is not None else getattr(self.s, "flat_drop", {}).get(lv.name, 0.0)) * 1000
                                      if p.flat == "slab" else 0.0,
                                      "rib": dict(p.rib, head=self._waffle_head(lv, p) * 1000) if p.rib and p.flat else p.rib})
                if dead > 0:
                    ratio_ll_dl.append((live / dead, f"{lv.name}:{p.id}"))
                for case, w in ((DL, dead), (LL, live)):
                    for side, pcs in _edge_pieces(p, w, mode).items():
                        if not pcs:
                            continue
                        horiz = side in "SN"
                        coord = {"S": p.y0, "N": p.y1, "W": p.x0, "E": p.x1}[side]
                        lost = self._apply_line(case, lv, horiz, coord, pcs)
                        if p.flat:                       # no beam under this edge: its load goes to the columns at its ends
                            self._to_columns(li, lv, p, case, side, lost)
                        elif lost > 0.01 * max(1e-9, w * area):
                            _note(m, "warning", "LD-EDGE", f"{lost:.1f} kN of {case.name} on {p.id} edge {side} at "
                                  f"{lv.name} has no beam under it", p.id)
                frac = is1893.imposed_fraction(live, lv.kind == "roof")
                own = ((p.x1 - p.x0) ** 2 + (p.y1 - p.y0) ** 2) / 12
                self._mass(li, (dead + frac * live) * area, (p.x0 + p.x1) / 2, (p.y0 + p.y1) / 2, own)
        # columns: half the weight to each end
        for li, lv in enumerate(self.levels[:-1]):
            for c in self.s.columns:
                h = self.levels[li + 1].z - lv.z
                w = rcc * column_area(c) * h
                for lj in (li, li + 1):
                    n = m.node_at[(lj, round(c.x, 3), round(c.y, 3))]
                    DL.add_nodal(n, [0, 0, -w / 2, 0, 0, 0])
                    self._mass(lj, w / 2, c.x, c.y, 0.0)
    def _to_columns(self, li, lv, p, case, side, kn):
        """Load of a flat slab's edge that no beam takes, kN: half to the column at each end of the edge (the reactions of
        the strip load, which is symmetric about the edge's mid-point)."""
        if kn <= 1e-9:
            return
        ends = {"S": ((p.x0, p.y0), (p.x1, p.y0)), "N": ((p.x0, p.y1), (p.x1, p.y1)),
                "W": ((p.x0, p.y0), (p.x0, p.y1)), "E": ((p.x1, p.y0), (p.x1, p.y1))}[side]
        for x, y in ends:
            cid = self._col_id.get((round(x, 3), round(y, 3)))
            if cid is None:
                _note(self.m, "warning", "LD-EDGE", f"{kn / 2:.1f} kN of {case.name} on {p.id} edge {side} at {lv.name} has "
                      f"neither a beam nor a column at ({x:g}, {y:g})", p.id)
                continue
            n = self.m.node_at[(li, round(x, 3), round(y, 3))]
            case.add_nodal(n, [0, 0, -kn / 2, 0, 0, 0])

    def _mass(self, li, W, x, y, own):
        self.mass_items[li].append((W, x, y, own))

    def _beam_depth_above(self, li, horiz, coord, a):
        if li + 1 >= len(self.levels):
            return 0.0
        for bm in self.s.beams:
            if bm.group == "floor" and bm.horizontal == horiz and abs((bm.y1 if horiz else bm.x1) - coord) < TOL:
                lo, hi = sorted((bm.x1, bm.x2) if horiz else (bm.y1, bm.y2))
                if lo - TOL <= a <= hi + TOL:
                    return bm.size(self.levels[li + 1].name)[1]
        return self.slab_t.get(self.levels[li + 1].name, 0.15)

    def _walls(self, li, lv, DL, gw):
        plan = _sheet_plan(self.p, lv)
        if plan is None:
            return
        H = lv.storey_height_above
        for w in plan.walls:
            if w.t < 0.2 and lv.kind != "roof":
                continue                              # partitions: carried by the slab
            horiz = w.horizontal
            coord = w.y1 if horiz else w.x1
            g0 = min(w.x1, w.x2) if horiz else min(w.y1, w.y2)
            g1 = max(w.x1, w.x2) if horiz else max(w.y1, w.y2)
            if lv.kind == "roof":
                h = H
            else:
                h = H - self._beam_depth_above(li, horiz, coord, (g0 + g1) / 2)
            q = gw * w.t * h
            # opening deductions: split the wall into pieces
            cuts = sorted((g0 + o.start, g0 + o.end, max(0.0, min(o.head, h) - o.sill)) for o in w.openings)
            pieces, s = [], g0
            for o0, o1, oh in cuts:
                if o0 > s:
                    pieces.append((s, o0, q, q))
                pieces.append((o0, o1, gw * w.t * (h - oh), gw * w.t * (h - oh)))
                s = o1
            if s < g1:
                pieces.append((s, g1, q, q))
            lost = self._apply_line(DL, lv, horiz, coord, pieces)
            W = sum((b - a) * qa for a, b, qa, _ in pieces)
            if lost > 0.05 * W:
                _note(self.m, "warning", "LD-WALL", f"{lost:.1f} kN of wall ({w.x1:g},{w.y1:g})-({w.x2:g},{w.y2:g}) on "
                      f"{lv.name} has no beam below", lv.name)
            L = g1 - g0
            xc, yc = ((g0 + g1) / 2, coord) if horiz else (coord, (g0 + g1) / 2)
            if lv.kind == "roof":
                self._mass(li, W, xc, yc, L * L / 12)
            else:
                self._mass(li, W / 2, xc, yc, L * L / 12)
                self._mass(li + 1, W / 2, xc, yc, L * L / 12)

    def _partitions(self, li, lv, gw, t_slab):
        """Light partitions (< 200 mm) as an equivalent load on the panel they stand in (kN per panel)."""
        plan = _sheet_plan(self.p, lv)
        out = defaultdict(float)
        if plan is None or lv.kind == "roof":
            return out
        above = self.slab_t.get(self.levels[li + 1].name, t_slab) if li + 1 < len(self.levels) else t_slab
        h = lv.storey_height_above - above
        for w in plan.walls:
            if w.t >= 0.2:
                continue
            open_len = sum((o.end - o.start) * (min(o.head, h) - o.sill) / h for o in w.openings)
            W = gw * w.t * h * (w.length - open_len)
            mx, my = (w.x1 + w.x2) / 2, (w.y1 + w.y2) / 2
            for p in self.s.panels:
                if p.kind != "cantilever" and p.x0 - TOL <= mx <= p.x1 + TOL and p.y0 - TOL <= my <= p.y1 + TOL:
                    out[p.id] += W
                    break
        return out

    def _cantilever(self, li, lv, p: Panel, DL, LL, t_slab):
        b, rcc = self.b, is875.UNIT_WEIGHT["rcc"]
        gw = is875.UNIT_WEIGHT[b.wall_material]
        horiz = p.edge in "NS"
        l = (p.y1 - p.y0) if horiz else (p.x1 - p.x0)
        coord = {"S": p.y1, "N": p.y0, "W": p.x1, "E": p.x0}[p.edge]
        g0, g1 = (p.x0, p.x1) if horiz else (p.y0, p.y1)
        t_c = cantilever_thickness(l, t_slab) if p.t is None else p.t
        dead = rcc * t_c + b.floor_finish
        live = is875.IMPOSED["balcony"]
        parapet = gw * 0.115 * 1.0
        # torque about the support line from load on the projecting side, as a global vector
        arm = {"S": np.array([0, -1, 0]), "N": np.array([0, 1, 0]), "W": np.array([-1, 0, 0]), "E": np.array([1, 0, 0])}[p.edge]
        down = np.array([0, 0, -1.0])
        tvec = np.cross(arm, down)                     # moment per (load x lever)
        # slab panels on the other side of the support line: when they run along the whole balcony
        # the cantilever moment is carried by slab continuity (back-span), not by beam torsion
        backs = []
        covered = 0.0
        for q in self.s.panels:
            if q.kind != "slab":
                continue
            on = {"S": abs(q.y0 - coord) < TOL, "N": abs(q.y1 - coord) < TOL,
                  "W": abs(q.x0 - coord) < TOL, "E": abs(q.x1 - coord) < TOL}[p.edge]
            if not on:
                continue
            lo_, hi_ = (q.x0, q.x1) if horiz else (q.y0, q.y1)
            ov = max(0.0, min(hi_, g1) - max(lo_, g0))
            if ov > 0:
                backs.append(q.id)
                covered += ov
        backspan = covered >= 0.95 * (g1 - g0)
        for case, w, pp in ((DL, dead, parapet), (LL, live, 0.0)):
            v = w * l + pp
            mt = w * l * l / 2 + pp * l
            self._apply_line(case, lv, horiz, coord, [(g0, g1, v, v)])
            if backspan:
                continue
            for e, bm, a, bb in self._beams_on(lv, horiz, coord, g0, g1):
                lo, hi = max(g0, min(a, bb)), min(g1, max(a, bb))
                if hi - lo < 1e-9:
                    continue
                xloc = self.f.axes(e)[0]
                t = mt * float(np.dot(tvec, xloc))
                if abs(t) > 0.0 and case is DL:
                    self.m.eq_torque[e] = max(self.m.eq_torque.get(e, 0.0), abs(mt))
                sl, sh = sorted((abs(lo - a), abs(hi - a)))
                case.add_torque(e, sl, sh, t, t)
        self.m.panel_loads.append({"level": lv.name, "panel": p.id, "kind": "cantilever", "occupancy": "balcony",
                                   "rooms": ["BALCONY"], "dead": round(dead, 3), "live": live, "mode": "cantilever",
                                   "t": t_c, "parapet": parapet, "projection": l,
                                   "backspan": backs if backspan else [], "support": coord, "edge": p.edge,
                                   "range": (g0, g1)})
        area = (p.x1 - p.x0) * (p.y1 - p.y0)
        self._mass(li, (dead + 0.25 * live) * area + parapet * (g1 - g0), (p.x0 + p.x1) / 2, (p.y0 + p.y1) / 2,
                   ((p.x1 - p.x0) ** 2 + (p.y1 - p.y0) ** 2) / 12)

    # ---------------------------------------------------------------- diaphragms and masses
    def diaphragms(self):
        m = self.m
        for li, lv in enumerate(self.levels):
            if lv.kind not in ("floor", "roof"):
                continue
            items = self.mass_items[li]
            W = sum(i[0] for i in items)
            cx = sum(i[0] * i[1] for i in items) / W
            cy = sum(i[0] * i[2] for i in items) / W
            I = sum(i[0] * ((i[1] - cx) ** 2 + (i[2] - cy) ** 2 + i[3]) for i in items) / G_ACC
            nodes = [n for (lj, _, _), n in m.node_at.items() if lj == li]
            self.f.diaphragms.append(Diaphragm(lv.name, lv.z, nodes, (cx, cy), W / G_ACC, I))
            xs = [self.f.xyz[n][0] for n in nodes]
            ys = [self.f.xyz[n][1] for n in nodes]
            m.seismic.append({"level": lv.name, "z": lv.z, "h": lv.z - self.base_z, "W": W, "cm": (cx, cy),
                              "inertia": I, "bx": max(xs) - min(xs), "by": max(ys) - min(ys),
                              "cg": ((max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2)})

    # ---------------------------------------------------------------- wind (IS 875 Part 3)
    def wind(self):
        m, b = self.m, self.b
        WX, WY = LoadCase("WLX"), LoadCase("WLY")
        m.cases.update(WLX=WX, WLY=WY)
        levels = [s for s in m.seismic]
        rows = []
        top = levels[-1]["h"] + self.levels[-1].storey_height_above
        for k, s in enumerate(levels):
            below = s["h"] - (levels[k - 1]["h"] if k else 0.0)
            above = (levels[k + 1]["h"] - s["h"]) if k + 1 < len(levels) else (top - s["h"]) * 2
            trib = below / 2 + above / 2
            face_x = s["by"] * top           # face hit by wind along X
            face_y = s["bx"] * top
            pdx = is875.design_pressure(b.basic_wind_speed, max(s["h"], 10.0), b.terrain, face_x)
            pdy = is875.design_pressure(b.basic_wind_speed, max(s["h"], 10.0), b.terrain, face_y)
            fx = b.force_coefficient * pdx * s["by"] * trib
            fy = b.force_coefficient * pdy * s["bx"] * trib
            (cx, cy), (gx, gy) = s["cm"], s["cg"]
            WX.master[k] = np.array([fx, 0.0, -(gy - cy) * fx])
            WY.master[k] = np.array([0.0, fy, (gx - cx) * fy])
            rows.append({"level": s["level"], "h": s["h"], "pd_x": pdx, "pd_y": pdy, "Fx": fx, "Fy": fy})
        m.wind = {"rows": rows, "Vx": sum(r["Fx"] for r in rows), "Vy": sum(r["Fy"] for r in rows),
                  "basis": f"Vb {b.basic_wind_speed} m/s, terrain {b.terrain}, Cf {b.force_coefficient}, k1=k3=k4=1"}


def build_model(project: Project, scheme: Scheme, slab_t: dict | None = None, base_springs: dict | None = None) -> Model:
    """`base_springs` {column id: 6 stiffnesses} puts the column bases on springs; without it they are fixed."""
    bld = _Builder(project, scheme, slab_t, base_springs)
    bld.build_geometry()
    bld.gravity()
    if any(p.flat for p in scheme.panels):            # the gravity moments flat slabs put into their columns (cl 31.4.5)
        from ..design import flatslab
        bld.m.slab_col_moments = flatslab.column_moments(bld.m)
    bld.diaphragms()
    bld.wind()
    return bld.m
