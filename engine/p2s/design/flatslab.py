"""Flat slabs and flat plates to IS 456:2000 cl 31: the direct design method (cl 31.4), column and middle strips
(cl 31.5.5), drop panels and column heads (cl 31.2.2, 31.2.3, 31.7.2), span/depth (cl 31.2.1), punching shear with the
moment transferred to the column (cl 31.3.3, 31.6; design.punching) and the moments the slab puts into the columns
(cl 31.4.5).

How a flat slab is carried in the building. The panels rest on columns, with no beams inside. Loads on a panel edge
that has no beam go to the two columns at its ends (analysis.build), so the column loads are the slab's reactions;
slab strips on the column lines give the frame its lateral stiffness. The strips take no gravity load, so the slab is
designed here for gravity by the direct design method, and the column design gets the slab's gravity moments from
`column_moments` and the lateral moments from the frame.

The equivalent frame method (cl 31.5) is not built: where a layout is outside the limits of cl 31.4.1 the panel is
flagged and the direct design figures are given for reference only.

Units: kN, kN/m2, kN.m, m for loads and spans; mm and N.mm for sections.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from ..codes import is456
from . import punching as pn
from . import ribs
from .common import BAR_AREA, slab_bars

TOL = 0.05                       # m: panel edges and columns that line up within this are on one line
BAR = 8.0                        # mm to the centre of the outer layer from the face of the cover
INNER = 14.0                     # mm further to the inner layer (a 12 to 16 mm outer bar)
D_PUNCH = 14.0                   # mm from cover to the mean of the two layers, for punching (practice value)
DIAS = (10, 12, 16, 20)
T_MAX = 450                      # mm, the largest thickness the engine grows to (the registry's range)
T_MAX_RIBS = 600                 # a waffle is deeper for the same span (its ribs, not a solid slab)
HEAD_STEPS = (0, 200, 400, 600, 800, 1000, 1500)   # mm added to the default solid head when a waffle's head is auto
T_STEP = 25
DROPS = (0, 50, 75, 100, 125, 150, 200)    # mm projections the engine tries when a flat slab's drop is auto
CONT = 1.15                      # column reaction of the first interior column over a discontinuous edge (practice value, VERIFY)
LL_DL_MAX = 3.0                  # cl 31.4.1(e)
CS_NEG_INT, CS_NEG_EXT, CS_POS = 0.75, 1.0, 0.60       # cl 31.5.5
RCC = 25.0                       # kN/m3

# Table 17: minimum alpha_c to leave the positive moments alone, by live/dead load and l2/l1 (cl 31.4.6)
_T17_RATIO = (0.5, 0.8, 1.0, 1.25, 2.0)
_T17 = {0.5: (0.0, 0.0, 0.0, 0.0, 0.0), 1.0: (0.6, 0.7, 0.7, 0.8, 1.2),
        2.0: (1.3, 1.5, 1.6, 1.9, 4.9), 3.0: (1.8, 2.0, 2.3, 2.8, 13.0)}


# ------------------------------------------------------------------------------------------------ clause formulas
def end_span(alpha_c: float) -> tuple[float, float, float]:
    """(interior negative, positive, exterior negative) shares of M0 in an end span, cl 31.4.3.3."""
    k = 1.0 + 1.0 / alpha_c if alpha_c > 0 else math.inf
    return 0.75 - 0.10 / k, 0.63 - 0.28 / k, 0.65 / k


INTERIOR_SPAN = (0.65, 0.35)     # cl 31.4.3.2: negative, positive


def alpha_c_min(ll_dl: float, l2_l1: float) -> float:
    """Table 17, interpolated in both the load ratio and l2/l1."""
    r = min(max(l2_l1, _T17_RATIO[0]), _T17_RATIO[-1])
    rows = sorted(_T17)
    q = min(max(ll_dl, rows[0]), rows[-1])
    vals = [float(np.interp(r, _T17_RATIO, _T17[k])) for k in rows]
    return float(np.interp(q, rows, vals))


def beta_s(wd: float, wl: float, alpha_c: float, a_min: float) -> float:
    """Multiplier of the positive moments when alpha_c is under the Table 17 minimum, cl 31.4.6(b)."""
    if a_min <= 0 or alpha_c >= a_min:
        return 1.0
    r = wd / wl
    return 1.0 + (2.0 - r) / (4.0 + r) * (1.0 - alpha_c / a_min)


def column_moment(wd: float, wl: float, l2: float, ln: float, wd_s: float, l2_s: float, ln_s: float,
                  alpha_c: float) -> tuple[float, float]:
    """Moment the slab puts into an interior column, cl 31.4.5.2, as (dead part, live part) for design loads wd, wl
    (kN/m2): 0.08 [(wd + 0.5 wl) l2 ln^2 - wd' l2' ln'^2] / (1 + 1/alpha_c), the primed terms of the shorter span."""
    f = 0.08 / (1.0 + 1.0 / alpha_c) if alpha_c > 0 else 0.0
    return f * (wd * l2 * ln ** 2 - wd_s * l2_s * ln_s ** 2), f * 0.5 * wl * l2 * ln ** 2


def support(c, head: float = 0.0) -> tuple[float, float]:
    """The support size (x, y) m the slab sees: a circular column is the square of the same area (cl 31.4.2.3), and a
    column head larger than the column replaces it (cl 31.2.3: a head flared at 45 degrees lies inside the 90 degree
    cone). The size is per direction, so a head only widens the sides it is wider than."""
    if c.shape == "circle":
        s = 0.886 * c.b
        return max(s, head), max(s, head)
    return max(c.b, head), max(c.d, head)


def _inertia(c, axis: str) -> float:
    """Second moment of the column section about the axis perpendicular to the span direction, mm4."""
    if c.shape == "circle":
        return math.pi * (c.b * 1e3) ** 4 / 64
    b, d = c.b * 1e3, c.d * 1e3
    return d * b ** 3 / 12 if axis == "x" else b * d ** 3 / 12


# ------------------------------------------------------------------------------------------------ the level
@dataclass
class FP:
    """A flat panel as one evaluation sees it: the thickness and drop that evaluation is trying."""
    p: object
    pl: dict
    D: float                 # mm
    drop: float              # mm
    head: float              # m
    wd: float = 0.0          # kN/m2 service dead, with the change of the slab's own weight and the drops
    wl: float = 0.0
    rib: dict | None = None  # waffle on columns: bw, s, df in mm and the solid head's side `head` in mm, as this evaluation tries it

    @property
    def Ds(self) -> float:
        """Thickness of the solid slab with the same stiffness (mm): the thickness itself unless the slab is a waffle."""
        return ribs.stiff_depth(self.rib, self.D) if self.rib else self.D

    @property
    def wu(self) -> float:
        return 1.5 * (self.wd + self.wl)


@dataclass
class Strip:
    """The design strip of one panel on one column line, in one direction (cl 31.4.2.1): the line's span, its moments
    and the column and middle strips that take them, per metre."""
    pid: str
    axis: str
    line: int                          # 0: the low side of the panel (S, W), 1: the high side (N, E)
    l1: float = 0.0
    l2: float = 0.0
    ln: float = 0.0
    M0: float = 0.0
    wd: float = 0.0
    wl: float = 0.0
    ends: tuple = ("int", "int")
    alpha_c: tuple = (0.0, 0.0)
    neg: list = field(default_factory=lambda: [0.0, 0.0])       # total negative moments at the two ends, kN.m
    pos: float = 0.0
    beta: float = 1.0
    w_cs: float = 0.0                  # width of the column strip of the line (both sides), m
    w_ms: float = 0.0
    cs_neg: list = field(default_factory=lambda: [0.0, 0.0])    # per metre, kN.m/m
    ms_neg: list = field(default_factory=lambda: [0.0, 0.0])
    cs_pos: float = 0.0
    ms_pos: float = 0.0
    problems: list = field(default_factory=list)
    cols: tuple = (None, None)


def _view(p, axis: str) -> tuple:
    """(u0, u1, v0, v1): span direction u, across it v."""
    return (p.x0, p.x1, p.y0, p.y1) if axis == "x" else (p.y0, p.y1, p.x0, p.x1)


_LINE_SIDE = {"x": ("S", "N"), "y": ("W", "E")}
_END_SIDE = {"x": ("W", "E"), "y": ("S", "N")}


class Level:
    """One floor or roof level's flat panels with the loads and thickness an evaluation is trying."""

    def __init__(self, model, name: str, li: int, panels: list[FP]):
        b = model.project.basis
        self.model, self.name, self.li = model, name, li
        self.fck, self.fy, self.cover = b.fck_slab, b.fy, b.cover_slab
        self.Ec_c = is456.ec(b.fck_column)
        self.Ec_s = is456.ec(b.fck_slab)
        self.cols = list(model.scheme.columns)
        self.fp = {f.p.id: f for f in panels}
        z = [lv.z for lv in model.levels]
        self.h_below = (z[li] - z[li - 1]) if li > 0 else None
        self.h_above = (z[li + 1] - z[li]) if li + 1 < len(z) else None
        self.strips: dict = {}

    # ---- geometry
    def col_at(self, x: float, y: float):
        for c in self.cols:
            if abs(c.x - x) < TOL and abs(c.y - y) < TOL:
                return c
        return None

    def adjacent(self, f: FP, side: str) -> list[tuple]:
        """[(FP, overlap m)] of the flat panels against edge `side` of f, the longest first."""
        p = f.p
        out = []
        for g in self.fp.values():
            q = g.p
            if q is p:
                continue
            if side in "SN":
                y = p.y0 if side == "S" else p.y1
                if abs((q.y1 if side == "S" else q.y0) - y) >= TOL:
                    continue
                ov = min(q.x1, p.x1) - max(q.x0, p.x0)
            else:
                x = p.x0 if side == "W" else p.x1
                if abs((q.x1 if side == "W" else q.x0) - x) >= TOL:
                    continue
                ov = min(q.y1, p.y1) - max(q.y0, p.y0)
            if ov > TOL:
                out.append((g, ov))
        return sorted(out, key=lambda t: -t[1])

    def quadrants(self, x: float, y: float) -> dict:
        """Which of the four quadrants round (x, y) have flat slab."""
        d = 0.05
        def inside(px, py):
            return any(g.p.x0 - 1e-6 <= px <= g.p.x1 + 1e-6 and g.p.y0 - 1e-6 <= py <= g.p.y1 + 1e-6 for g in self.fp.values())
        return {"NE": inside(x + d, y + d), "NW": inside(x - d, y + d), "SE": inside(x + d, y - d), "SW": inside(x - d, y - d)}

    def kc(self, c, axis: str, ln_alpha: bool = True) -> float:
        """Flexural stiffness 4 E I / L of the columns above and below the slab at c, N.mm per radian (cl 31.4.3.3)."""
        i = _inertia(c, axis)
        k = 0.0
        for h in (self.h_below, self.h_above):
            if h:
                k += 4.0 * self.Ec_c * i / (h * 1e3)
        return k

    def ks(self, l1: float, l2: float, D: float) -> float:
        """Flexural stiffness 4 E I / l of the slab strip, N.mm per radian (gross section)."""
        return 4.0 * self.Ec_s * (l2 * 1e3) * D ** 3 / 12.0 / (l1 * 1e3)

    # ---- one design strip
    def strip(self, f: FP, axis: str, line: int) -> Strip:
        p = f.p
        u0, u1, v0, v1 = _view(p, axis)
        l1, h = u1 - u0, v1 - v0
        s = Strip(f.p.id, axis, line, l1=l1)
        side = _LINE_SIDE[axis][line]
        nb = self.adjacent(f, side)
        g = nb[0][0] if nb else None
        hq = None
        if g is not None:
            gu0, gu1, gv0, gv1 = _view(g.p, axis)
            hq = gv1 - gv0
        v_line = v0 if line == 0 else v1
        s.l2 = (h + hq) / 2.0 if g is not None else h / 2.0      # cl 31.4.2.4, 31.4.2.5
        if g is not None:
            wt = h + hq
            s.wd, s.wl = (f.wd * h + g.wd * hq) / wt, (f.wl * h + g.wl * hq) / wt
        else:
            s.wd, s.wl = f.wd, f.wl
        xy = (lambda u, v: (u, v)) if axis == "x" else (lambda u, v: (v, u))
        ca, cb = self.col_at(*xy(u0, v_line)), self.col_at(*xy(u1, v_line))
        s.cols = (ca, cb)
        for k, c in enumerate((ca, cb)):
            if c is None:
                s.problems.append(f"no column at ({xy((u0, u1)[k], v_line)[0]:g}, {xy((u0, u1)[k], v_line)[1]:g})")
        dims = [support(c, f.head)[0 if axis == "x" else 1] if c is not None else 0.0 for c in (ca, cb)]
        s.ln = max(l1 - (dims[0] + dims[1]) / 2.0, 0.65 * l1)     # cl 31.4.2.2
        wu = 1.5 * (s.wd + s.wl)
        s.M0 = wu * s.l2 * s.ln ** 2 / 8.0
        ends = _END_SIDE[axis]
        s.ends = tuple("int" if self.adjacent(f, e) else "ext" for e in ends)
        # alpha_c: the columns' stiffness over the slab's, at each end
        ks_own = self.ks(l1, s.l2, f.Ds)
        ac = []
        for k in range(2):
            c = (ca, cb)[k]
            if c is None:
                ac.append(0.0)
                continue
            if s.ends[k] == "ext":
                ac.append(self.kc(c, axis) / ks_own)
            else:
                q = self.adjacent(f, ends[k])[0][0]
                qu0, qu1, _, _ = _view(q.p, axis)
                ac.append(self.kc(c, axis) / (ks_own + self.ks(qu1 - qu0, s.l2, q.Ds)))
        s.alpha_c = tuple(ac)
        # negative and positive design moments (cl 31.4.3)
        int_a, int_b = s.ends[0] == "int", s.ends[1] == "int"
        if int_a and int_b:
            s.neg = [INTERIOR_SPAN[0] * s.M0, INTERIOR_SPAN[0] * s.M0]
            s.pos = INTERIOR_SPAN[1] * s.M0
        elif not int_a and not int_b:                              # one span only: outside cl 31.4.1(a), equilibrium
            s.neg = [end_span(ac[0])[2] * s.M0, end_span(ac[1])[2] * s.M0]
            s.pos = s.M0 - 0.5 * (s.neg[0] + s.neg[1])
        else:
            k_ext = 0 if not int_a else 1
            n_int, pos, n_ext = end_span(ac[k_ext])
            s.neg[k_ext], s.neg[1 - k_ext] = n_ext * s.M0, n_int * s.M0
            s.pos = pos * s.M0
        # pattern loading, cl 31.4.6
        if s.wd > 0 and s.wl / s.wd > 0.5:
            a_min = alpha_c_min(s.wl / s.wd, (s.l2 / l1) if l1 else 1.0)
            s.beta = beta_s(s.wd, s.wl, min(ac), a_min)
            s.pos *= s.beta
        # strips of the line (cl 31.1.1): 0.25 l2 but not over 0.25 l1 each side of the column line
        hc = 0.25 * min(l1, h)
        hq_c = 0.25 * min(l1, hq) if hq else 0.0
        s.w_cs = hc + hq_c
        s.w_ms = max(s.l2 - s.w_cs, 0.0)
        return s

    def resolve(self):
        """All strips, with the negative moment at an interior support the larger of the two spans' (cl 31.4.3.5), then
        the column strip and middle strip moments per metre (cl 31.5.5)."""
        self.strips = {}
        for f in self.fp.values():
            for axis in ("x", "y"):
                for line in (0, 1):
                    self.strips[(f.p.id, axis, line)] = self.strip(f, axis, line)
        for (pid, axis, line), s in self.strips.items():
            f = self.fp[pid]
            for k in range(2):
                if s.ends[k] != "int":
                    continue
                nb = self.adjacent(f, _END_SIDE[axis][k])
                if not nb:
                    continue
                q = nb[0][0]
                u0, u1, v0, v1 = _view(f.p, axis)
                v_line = v0 if line == 0 else v1
                qu0, qu1, qv0, qv1 = _view(q.p, axis)
                ql = 0 if abs(qv0 - v_line) < TOL else 1 if abs(qv1 - v_line) < TOL else None
                if ql is None:
                    continue
                t = self.strips.get((q.p.id, axis, ql))
                if t is None:
                    continue
                # the support is end `k` of this strip and the opposite end of the neighbour's; compare per metre of strip
                mine = s.neg[k]
                theirs = t.neg[1 - k]
                s.neg[k] = max(mine, theirs * s.l2 / t.l2) if t.l2 > 0 else mine
        for s in self.strips.values():
            for k in range(2):
                ext = s.ends[k] == "ext"
                cs_f = CS_NEG_EXT if ext else CS_NEG_INT
                s.cs_neg[k] = cs_f * s.neg[k] / s.w_cs if s.w_cs > 0 else 0.0
                s.ms_neg[k] = (1 - cs_f) * s.neg[k] / s.w_ms if s.w_ms > 1e-9 else 0.0
            s.cs_pos = CS_POS * s.pos / s.w_cs if s.w_cs > 0 else 0.0
            s.ms_pos = (1 - CS_POS) * s.pos / s.w_ms if s.w_ms > 1e-9 else 0.0

    # ---- limits of the direct design method
    def limits(self) -> dict:
        """{panel id: [reasons the layout is outside cl 31.4.1]}."""
        bad = {pid: [] for pid in self.fp}
        for pid, f in self.fp.items():
            p = f.p
            if p.ly / p.lx > 2.0 + 1e-9:
                bad[pid].append(f"the panel is {p.ly / p.lx:.2f} : 1, over 2 : 1 (cl 31.4.1(b))")
            if f.wd > 0 and f.wl > LL_DL_MAX * f.wd:
                bad[pid].append(f"the design live load {f.wl:.1f} is over three times the dead load {f.wd:.1f} kN/m2 (cl 31.4.1(e))")
            for axis in ("x", "y"):
                run = self._run(f, axis)
                if len(run) < 3:
                    bad[pid].append(f"only {len(run)} span{'s' if len(run) != 1 else ''} along {axis.upper()} in this row "
                                    f"(cl 31.4.1(a) wants three continuous)")
                spans = [(_view(g.p, axis)[1] - _view(g.p, axis)[0]) for g in run]
                for a, b in zip(spans, spans[1:]):
                    if abs(a - b) > max(a, b) / 3.0 + 1e-9:
                        bad[pid].append(f"successive spans along {axis.upper()} of {a:.2f} and {b:.2f} m differ by more than a third "
                                        f"of the longer (cl 31.4.1(d))")
                        break
                if len(spans) >= 3 and spans[0] > max(spans[1:-1]) + 1e-9 or len(spans) >= 3 and spans[-1] > max(spans[1:-1]) + 1e-9:
                    bad[pid].append(f"an end span along {axis.upper()} is longer than an interior span (cl 31.4.1(d))")
                for side in _END_SIDE[axis]:
                    for g, ov in self.adjacent(f, side):
                        u0, u1, v0, v1 = _view(p, axis)
                        gv = _view(g.p, axis)
                        off = max(abs(gv[2] - v0), abs(gv[3] - v1))
                        if off > 0.1 * (u1 - u0) + 1e-9:
                            bad[pid].append(f"the panel across its {side} edge is out of line by {off:.2f} m, over 10 % of the span "
                                            f"(cl 31.4.1(c))")
                        break
                for line in (0, 1):
                    for pr in self.strips.get((pid, axis, line), Strip(pid, axis, line)).problems:
                        if pr not in bad[pid]:
                            bad[pid].append(pr)
        for pid in bad:
            bad[pid] = list(dict.fromkeys(bad[pid]))
        return bad

    def _run(self, f: FP, axis: str) -> list[FP]:
        """The panels in this panel's row along `axis`, in order (the panel and the ones against its two end edges, and so on)."""
        ends = _END_SIDE[axis]
        out = [f]
        for k, side in enumerate(ends):
            cur = f
            while len(out) < 60:
                nb = self.adjacent(cur, side)
                if not nb or nb[0][0] in out:
                    break
                cur = nb[0][0]
                out.insert(0, cur) if k == 0 else out.append(cur)
        return out


# ------------------------------------------------------------------------------------------------ steel
def steel(lv: Level, m: float, D: float, d: float) -> dict:
    """Bars for a design moment of m kN.m per metre in a section D thick with effective depth d (mm): the area it needs,
    the minimum (cl 26.5.2.1), the largest spacing (3 d or 300, cl 26.3.3; twice the thickness, cl 31.7.1) and the bars
    that give it. `ok` is False when the section is too small to carry the moment singly reinforced."""
    mu = abs(m) * 1e6
    mlim = is456.mu_lim(lv.fck, lv.fy, 1000.0, d)
    ok = mu <= mlim
    try:
        req = is456.ast_singly(min(mu, mlim), lv.fck, lv.fy, 1000.0, d) if mu > 0 else 0.0
    except ValueError:
        req, ok = 0.0, False
    a_min = is456.slab_min_steel(lv.fy, 1000.0, D)
    s_max = min(3.0 * d, 300.0, 2.0 * D)
    bars = slab_bars(max(req, a_min), s_max, DIAS)
    if bars is None:
        ok = False
    dia, s, prov = bars if bars else (DIAS[-1], 75.0, 1000 * BAR_AREA[DIAS[-1]] / 75.0)
    return {"M": float(m), "d": float(d), "req": float(req), "min": float(a_min), "dia": dia, "s": float(s),
            "area": float(prov), "spec": f"{dia} @ {s:.0f}", "ok": bool(ok)}


def _layer_d(lv: Level, D: float, axis: str) -> float:
    """Effective depth of the layer of bars running along `axis` (x outer, y inner), mm."""
    return D - lv.cover - BAR - (INNER if axis == "y" else 0.0)


def _drop_half(f: FP, axis: str, l1: float, cu: float) -> float:
    """Distance from the column face to the edge of the drop, m (cl 31.2.2: a third of the panel, so a sixth each side of the
    column's centre-line)."""
    return max(l1 / 6.0 - cu / 2.0, 0.0)


def design_panel(lv: Level, f: FP) -> dict:
    """Both directions' column-strip and middle-strip steel for one panel, from the strips' moments (cl 31.5.5, 31.7)."""
    p = f.p
    out = {}
    for axis in ("x", "y"):
        s0, s1 = lv.strips[(p.id, axis, 0)], lv.strips[(p.id, axis, 1)]
        u0, u1, v0, v1 = _view(p, axis)
        h, l1 = v1 - v0, u1 - u0
        hc = 0.25 * min(l1, h)
        d = _layer_d(lv, f.D, axis)
        if f.rib:                                           # the ribs take the sagging moment as T sections
            off = INNER if axis == "y" else 0.0
            pos_cs = ribs.strip_positive(f.rib, f.D, max(s0.cs_pos, s1.cs_pos), l1 * 1e3, lv.fck, lv.fy, lv.cover, off)
            pos_ms = ribs.strip_positive(f.rib, f.D, 0.5 * (s0.ms_pos + s1.ms_pos), l1 * 1e3, lv.fck, lv.fy, lv.cover, off)
        else:
            pos_cs = steel(lv, max(s0.cs_pos, s1.cs_pos), f.D, d)
            pos_ms = steel(lv, 0.5 * (s0.ms_pos + s1.ms_pos), f.D, d)
        head_edge = []
        cs_neg, ms_neg = [], []
        for k in range(2):
            col = s0.cols[k] or s1.cols[k]
            cu = (support(col, f.head)[0 if axis == "x" else 1]) if col is not None else 0.3
            Dn = f.D + (min(f.drop, 0.25 * _drop_half(f, axis, l1, cu) * 1e3) if f.drop > 0 else 0.0)
            dn = _layer_d(lv, Dn, axis)
            cs_neg.append(dict(steel(lv, max(s0.cs_neg[k], s1.cs_neg[k]), f.D, dn), D=float(Dn)))
            ms_neg.append(steel(lv, 0.5 * (s0.ms_neg[k] + s1.ms_neg[k]), f.D, d))
            if f.rib:                                        # solid head: the hogging bars sit in it; beyond its edge the ribs carry what is left
                a = max(f.rib["head"] / 2.0 - cu * 1e3 / 2.0, 0.0)
                head_edge.append(ribs.head_edge_check(f.rib, f.D, max(s0.cs_neg[k], s1.cs_neg[k]), s0.ln * 1e3, a, lv.fck, lv.fy, lv.cover))
        out[axis] = {"l1": l1 * 1e3, "l2": h * 1e3, "ln": float(s0.ln * 1e3), "M0": float(max(s0.M0, s1.M0)),
                     "ends": list(s0.ends), "alpha_c": [float(a) for a in s0.alpha_c], "beta": float(max(s0.beta, s1.beta)),
                     "w_cs": float(2 * hc * 1e3), "w_ms": float(max(h - 2 * hc, 0.0) * 1e3),
                     "neg": [float(max(s0.neg[k], s1.neg[k])) for k in range(2)], "pos": float(max(s0.pos, s1.pos)),
                     "cs": {"pos": pos_cs, "neg": cs_neg}, "ms": {"pos": pos_ms, "neg": ms_neg}}
        if f.rib:
            out[axis]["head_edge"] = head_edge
    return out


def _mean_area(d: dict, key: str, p) -> tuple[float, float]:
    """Mid-span steel per metre over the panel's width: (provided, required) mm2, column strip and middle strip by width."""
    cs, ms = d["cs"]["pos"], d["ms"]["pos"]
    w_cs, w_ms = d["w_cs"], d["w_ms"]
    wt = w_cs + w_ms
    prov = (cs["area"] * w_cs + ms["area"] * w_ms) / wt
    req = (max(cs["req"], cs["min"]) * w_cs + max(ms["req"], ms["min"]) * w_ms) / wt
    return prov, req


def deflection(lv: Level, f: FP, d: dict) -> tuple[bool, float, float, str]:
    """Span / effective depth of the longer span against cl 23.2.1 (continuous), times 0.9 without a drop (cl 31.2.1)."""
    axis = "x" if d["x"]["l1"] >= d["y"]["l1"] else "y"
    L = d[axis]["l1"]
    dd = _layer_d(lv, f.D, axis)
    prov, req = _mean_area(d[axis], axis, f.p)
    if f.rib:                                          # a flanged beam: pt on the web, the flange factor of Fig 6 (cl 30.4)
        dd = d[axis]["cs"]["pos"]["d"]
        k = f.rib["s"] / 1000.0
        bf = d[axis]["cs"]["pos"].get("bf", f.rib["s"])
        ok, actual, allowed = is456.span_depth_ok(L, dd, "continuous", 100 * prov * k / (f.rib["bw"] * dd), max(req, 1.0), prov, lv.fy,
                                                  kf=is456.kf_flanged(f.rib["bw"], bf))
    else:
        ok, actual, allowed = is456.span_depth_ok(L, dd, "continuous", 100 * prov / (1000 * dd), max(req, 1.0), prov, lv.fy)
    fac = 1.0 if f.drop > 0 else 0.9
    allowed *= fac
    return actual <= allowed + 1e-9, actual, allowed, axis


# ------------------------------------------------------------------------------------------------ columns
def col_moments(lv: Level, c) -> dict:
    """The moment the slab puts into column c per axis, unfactored, as {axis: (dead, live, 'ext'|'int')} kN.m: at an
    exterior support the whole exterior negative moment of the span, at an interior one the cl 31.4.5.2 formula."""
    out = {}
    for axis in ("x", "y"):
        west = east = None
        for s in lv.strips.values():
            if s.axis != axis:
                continue
            if s.cols[0] is c and east is None:
                east = s
            if s.cols[1] is c and west is None:
                west = s
        if east is None and west is None:
            continue
        if east is not None and west is not None:
            a, b = (west, east) if west.ln >= east.ln else (east, west)
            ac = west.alpha_c[1]
            md, ml = column_moment(a.wd, a.wl, a.l2, a.ln, b.wd, b.l2, b.ln, ac)
            out[axis] = (max(md, 0.0), ml, "int")
        else:
            s, k = (east, 0) if east is not None else (west, 1)
            tot = s.wd + s.wl
            m = s.neg[k] / 1.5 if tot > 0 else 0.0                # unfactored equivalent: neg is in design loads
            out[axis] = (m * s.wd / tot if tot > 0 else 0.0, m * s.wl / tot if tot > 0 else 0.0, "ext")
    return out


def _quad_key(q: dict) -> str:
    n = sum(bool(v) for v in q.values())
    return "interior" if n == 4 else "edge" if n == 2 else "corner" if n == 1 else "re-entrant"


def _adjacent_panels(lv: Level, c) -> list[FP]:
    """The flat panels that have column c at a corner."""
    return [g for g in lv.fp.values()
            if (abs(g.p.x0 - c.x) < TOL or abs(g.p.x1 - c.x) < TOL) and (abs(g.p.y0 - c.y) < TOL or abs(g.p.y1 - c.y) < TOL)]


def slab_share(model, li: int, c) -> tuple[float, float]:
    """The share of a lateral moment at a slab-column joint the slab has to transfer, (in the x-z plane, in the y-z plane).

    Beams and slab strips that run in the plane of the moment and frame into the column take it between them in
    proportion to their flexural stiffness (E I / L, cracked as the model has them); a beam does not put its share through
    the slab. Where only strips frame in, the slab transfers all of it. A joint with neither (a column the frame does not
    reach at that level) gives the slab all of it, to be safe."""
    f = model.frame
    node = model.node_at.get((li, round(c.x, 3), round(c.y, 3)))
    if node is None:
        return 1.0, 1.0
    prefix = f"{model.levels[li].name}:"
    stiff = {"beam": {"x": 0.0, "y": 0.0}, "strip": {"x": 0.0, "y": 0.0}}
    for kind, table in (("beam", model.beam_el), ("strip", model.strip_el)):
        for name, e in table.items():
            if not name.startswith(prefix):
                continue
            el = f.elements[e]
            if node not in (el.n1, el.n2):
                continue
            end = 0 if el.n1 == node else 1
            rel = el.releases
            if rel is not None and any((rel.start if end == 0 else rel.end)[4:6]):
                continue                                              # pinned into the column: it carries no moment there
            a, b = f.xyz[el.n1], f.xyz[el.n2]
            dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
            length = math.hypot(dx, dy)
            if length < 1e-9:
                continue
            stiff[kind]["x" if dx >= dy else "y"] += el.E * el.sec.Iy * el.cracked / length
    out = []
    for ax in ("x", "y"):
        k_s, k_b = stiff["strip"][ax], stiff["beam"][ax]
        out.append(1.0 if k_s + k_b <= 0 else k_s / (k_s + k_b))
    return out[0], out[1]


def lateral_moments(model, res, cmb) -> dict:
    """{(level, column id): [(name, gd, gl, Mx, My)]}: the lateral moment kN.m the slab must transfer at each slab-column joint
    in each combination, for slabs spanning along X (Mx, a moment in the x-z plane) and along Y (My). It is the sum of the end
    moments of the columns above and below the slab, magnitudes (a lateral case acts both ways), with the combination's factor,
    less the share the beams framing in take (slab_share)."""
    out = {}
    if res is None or cmb is None:
        return out
    lay = res.layout
    names = [lv.name for lv in model.levels]
    for li, nm in enumerate(names):
        for c in model.scheme.columns:
            eb = model.col_el.get(f"{names[li - 1]}:{c.id}") if li > 0 else None
            ea = model.col_el.get(f"{nm}:{c.id}")
            sx, sy = slab_share(model, li, c)
            rows = []
            for cb in cmb:
                if cb["e"] is None:
                    continue
                mx = my = 0.0
                for e, (ix, iy) in ((eb, (11, 10)), (ea, (5, 4))):
                    if e is None:
                        continue
                    E = cb["e"][lay.col[e]] * cb["f"]
                    mx += abs(E[ix])
                    my += abs(E[iy])
                rows.append((cb["name"], cb["gd"], cb["gl"], float(mx * sx), float(my * sy)))
            if rows:
                out[(nm, c.id)] = rows
    return out


# ------------------------------------------------------------------------------------------------ punching at a column
def _drop_rect(lv: Level, c, panels: list[FP], quad: dict, sup: tuple) -> tuple | None:
    """The drop panel round column c, mm: a sixth of the panel's span each way from the column's centre-line towards the
    slab, only to the face towards a free edge (cl 31.2.2)."""
    solid = max((g.rib["head"] for g in panels if g.rib), default=0.0)       # a waffle's solid head: a square of this side, mm
    if max((g.drop for g in panels), default=0.0) <= 0 and solid <= 0:
        return None
    lx = max(g.p.x1 - g.p.x0 for g in panels)
    ly = max(g.p.y1 - g.p.y0 for g in panels)
    if solid > 0:
        hx, hy = max(solid / 2e3, sup[0] / 2.0), max(solid / 2e3, sup[1] / 2.0)
    else:
        hx, hy = max(lx / 6.0, sup[0] / 2.0), max(ly / 6.0, sup[1] / 2.0)
    west = hx if (quad["NW"] or quad["SW"]) else sup[0] / 2.0
    east = hx if (quad["NE"] or quad["SE"]) else sup[0] / 2.0
    south = hy if (quad["SW"] or quad["SE"]) else sup[1] / 2.0
    north = hy if (quad["NW"] or quad["NE"]) else sup[1] / 2.0
    return ((c.x - west) * 1e3, (c.y - south) * 1e3, (c.x + east) * 1e3, (c.y + north) * 1e3)


def _section_check(lv: Level, rect: tuple, quad: dict, Dt: float, V: float, M: tuple, w: float, col_xy: tuple,
                   dims: tuple, eta: float = 1.0) -> dict:
    """The stress at the critical section round `rect` (mm), a slab Dt mm thick there: V N, M = (Mx, My) N.mm, w N/mm2."""
    d = Dt - lv.cover - D_PUNCH
    segs = pn.critical_section(rect, d, quad)
    v = max(V - w * pn._area_inside(rect, d / 2.0, quad), 0.0)
    st = pn.stress(v, M[0], M[1], segs, d, col_xy)
    if eta < 1.0:                                     # a waffle outside its solid head: only the ribs that cross the perimeter carry the shear
        for key in ("tau", "tau_v", "tau_mx", "tau_my"):
            if key in st:
                st[key] = st[key] / eta
    ks_tc, tc, tmax = pn.strength(lv.fck, *dims)
    st.update({"d": d, "V": v, "ks_tc": ks_tc, "tc": tc, "tau_max": tmax, "segs": segs})
    return st


def punch(lv: Level, c, V_d: float, V_l: float, mom: dict, lat: list, f_ref: list[FP]) -> dict:
    """Punching shear at column c over the combinations (service dead and live column loads V_d, V_l kN; gravity moments
    `mom` from col_moments; lateral moments `lat`). The governing combination is the one with the largest stress over
    its strength. Returns a record with the column check, the drop-edge check when there is a drop, shear reinforcement
    and the flexural transfer."""
    quad = lv.quadrants(c.x, c.y)
    head = max((g.head for g in f_ref), default=0.0)
    sup = support(c, head)
    rect = ((c.x - sup[0] / 2) * 1e3, (c.y - sup[1] / 2) * 1e3, (c.x + sup[0] / 2) * 1e3, (c.y + sup[1] / 2) * 1e3)
    drop = max((g.drop for g in f_ref), default=0.0)
    D = max(g.D for g in f_ref)
    wd = sum(g.wd for g in f_ref) / len(f_ref)
    wl = sum(g.wl for g in f_ref) / len(f_ref)
    drect = _drop_rect(lv, c, f_ref, quad, sup)
    col_xy = (c.x * 1e3, c.y * 1e3)
    combos = [(n, gd, gl, mx, my) for n, gd, gl, mx, my in (lat or [])]
    combos.append(("1.5(DL+LL)", 1.5, 1.5, 0.0, 0.0))
    best = None
    for name, gd, gl, lmx, lmy in combos:
        V = (gd * V_d + gl * V_l) * 1e3
        md = mom.get("x", (0, 0, "int")), mom.get("y", (0, 0, "int"))
        mx = (gd * md[0][0] + gl * md[0][1] + lmx) * 1e6
        my = (gd * md[1][0] + gl * md[1][1] + lmy) * 1e6
        w = (gd * wd + gl * wl) * 1e-3
        chk = _section_check(lv, rect, quad, D + drop, V, (mx, my), w, col_xy, sup)
        chk["name"], chk["Mx_tot"], chk["My_tot"] = name, mx, my
        score = chk["tau"] / chk["ks_tc"]
        dchk = None
        if drect is not None:
            dd = (drect[2] - drect[0], drect[3] - drect[1])
            rib = next((g.rib for g in f_ref if g.rib), None)
            dchk = _section_check(lv, drect, quad, D, V, (mx, my), w, col_xy, dd, eta=(rib["bw"] / rib["s"]) if rib else 1.0)
            dchk["name"] = name
            score = max(score, dchk["tau"] / dchk["ks_tc"])
        if best is None or score > best[0]:
            best = (score, chk, dchk, gd, gl, w)
    _, chk, dchk, gd, gl, w = best
    out = {"id": c.id, "level": lv.name, "x": c.x, "y": c.y, "position": _quad_key(quad), "combo": chk["name"],
           "support": [sup[0] * 1e3, sup[1] * 1e3], "d": chk["d"], "b0": chk["b0"], "V": chk["V"] / 1e3,
           "tau": chk["tau"], "ks_tc": chk["ks_tc"], "tau_max": chk["tau_max"], "tc": chk["tc"],
           "tau_v": chk["tau_v"], "tau_m": chk["tau_mx"] + chk["tau_my"],
           "alpha": [chk["alpha_x"], chk["alpha_y"]], "M_c": [chk["Mx_c"] / 1e6, chk["My_c"] / 1e6],
           "e": [chk["ex"], chk["ey"]], "drop": drop, "drop_rect": [v / 1e3 for v in drect] if drect is not None else None,
           "links": None, "edge_check": None, "ok": True, "warn": []}
    if chk["tau"] > chk["tau_max"] + 1e-9:
        out["ok"] = False
    elif chk["tau"] > chk["ks_tc"] + 1e-9:
        fyv = is456.stirrup_fy(lv.fy)
        out["links"] = pn.shear_links(chk["V"], rect, chk["d"], quad, w, lv.fck, fyv, chk["tau"])
        out["links"]["fyv"] = fyv
    if dchk is not None:
        out["edge_check"] = {"d": dchk["d"], "b0": dchk["b0"], "tau": dchk["tau"], "ks_tc": dchk["ks_tc"],
                             "V": dchk["V"] / 1e3, "ok": dchk["tau"] <= dchk["ks_tc"] + 1e-9,
                             "eta": (rib["bw"] / rib["s"]) if rib else 1.0}
        if not out["edge_check"]["ok"]:
            out["ok"] = False
    out["ratio"] = max(chk["tau"] / chk["ks_tc"], (dchk["tau"] / dchk["ks_tc"]) if dchk else 0.0)
    out["_chk"] = chk
    out["_gd"], out["_gl"] = gd, gl
    return out


# ------------------------------------------------------------------------------------------------ one evaluation
def _fps(model, pls: list[dict], t_try, drop_try, head_try=None) -> list[FP]:
    """The level's flat panels with the thickness and drop being tried: a panel whose thickness (drop) the user fixed keeps
    it, the others take t_try (drop_try). The loads are the build's, adjusted for the slab's and the drops' own weight."""
    panels = {p.id: p for p in model.scheme.panels}
    out = []
    for pl in pls:
        p = panels[pl["panel"]]
        D = p.t * 1e3 if p.t is not None else (t_try if t_try is not None else pl["t"] * 1e3)
        if p.flat == "plate":
            drop = 0.0
        elif p.drop is not None:
            drop = p.drop * 1e3
        elif drop_try is not None:
            drop = float(drop_try)
        else:                                                     # the drop the design has carried from the last pass
            drop = getattr(model.scheme, "flat_drop", {}).get(pl["level"], 0.0) * 1e3
        # the loads in the model are at its own thickness and drop; the weight of the difference goes on
        wd = pl["dead"] + RCC * (D - pl["t"] * 1e3) / 1e3 + RCC * (drop - pl.get("drop", 0.0)) / 1e3 / 9.0
        rib = None
        if p.rib and p.flat:                                       # a waffle: the ribs' weight instead of a solid slab's, and the head tried
            area = (p.x1 - p.x0) * (p.y1 - p.y0)
            head_mm = p.rib["head"] if p.rib.get("head") else (head_try if head_try is not None else pl["rib"]["head"])
            rib = dict(p.rib, head=float(head_mm))
            was = ribs.self_weight(pl["rib"], pl["t"] * 1e3, RCC) + ribs.head_weight(pl["rib"], pl["t"] * 1e3, area, pl["rib"]["head"] / 1e3, RCC)
            now = ribs.self_weight(rib, D, RCC) + ribs.head_weight(rib, D, area, head_mm / 1e3, RCC)
            wd = pl["dead"] - was + now
        out.append(FP(p, pl, float(D), drop, p.head, wd, pl["live"], rib))
    return out


def _first_interior(lv: Level, c) -> bool:
    """An interior column next to an end span carries more than its tributary load (continuity): practice factor CONT."""
    if not all(lv.quadrants(c.x, c.y).values()):
        return False
    return any(c in s.cols and s.ends[1 - s.cols.index(c)] == "ext" for s in lv.strips.values())


def evaluate(model, name: str, li: int, pls: list[dict], t_try, drop_try, lat: dict, head_try=None) -> dict:
    """Design every flat panel and punching connection of a level at one thickness and drop. Returns the panel records,
    the punching records and whether every check passes."""
    fps = _fps(model, pls, t_try, drop_try, head_try)
    lv = Level(model, name, li, fps)
    lv.resolve()
    limits = lv.limits()
    panels, punches = {}, {}
    cols = {c.id: c for c in lv.cols if any((abs(f.p.x0 - c.x) < TOL or abs(f.p.x1 - c.x) < TOL)
                                           and (abs(f.p.y0 - c.y) < TOL or abs(f.p.y1 - c.y) < TOL) for f in fps)}
    for cid, c in cols.items():
        adj = _adjacent_panels(lv, c)
        # the slab's whole tributary reaction at the column, service dead and live (a quarter of each adjoining panel). A beam round the
        # edge is not allowed to take any of it off, so a corner and an edge column are checked for what the slab hands them (cl 31.6.1).
        vd = sum(g.wd * (g.p.x1 - g.p.x0) * (g.p.y1 - g.p.y0) / 4.0 for g in adj)
        vl = sum(g.wl * (g.p.x1 - g.p.x0) * (g.p.y1 - g.p.y0) / 4.0 for g in adj)
        cont = _first_interior(lv, c)
        if cont:
            vd, vl = vd * CONT, vl * CONT
        rec = punch(lv, c, vd, vl, col_moments(lv, c), lat.get((name, cid), []), adj)
        rec["continuity"] = cont
        punches[cid] = rec
    ok = True
    for f in fps:
        d = design_panel(lv, f)
        defl = deflection(lv, f, d)
        steel_ok = all(x["ok"] for ax in d.values() for x in (ax["cs"]["pos"], ax["ms"]["pos"], *ax["cs"]["neg"], *ax["ms"]["neg"]))
        mine = [r for cid, r in punches.items() if f in _adjacent_panels(lv, cols[cid])]
        punch_ok = all(r["ok"] for r in mine)
        rib_ok = True
        if f.rib:                                          # cl 30.5 sizes, the ribs beyond the solid head, the topping mesh
            rib_ok = (all(ok for ok, _ in ribs.geometry(f.rib, f.D)) and all(c["ok"] for ax in d.values() for c in ax["head_edge"])
                      and ribs.topping(f.rib, f.wu, lv.fck, lv.fy, lv.cover)["ok"])
        fail = (not steel_ok) or (not defl[0]) or (not punch_ok) or (not rib_ok)
        ok &= not fail
        panels[f.p.id] = {"f": f, "d": d, "defl": defl, "steel_ok": steel_ok, "punch": [r["id"] for r in mine],
                          "punch_ok": punch_ok, "rib_ok": rib_ok, "fail": fail, "limits": limits[f.p.id]}
    return {"lv": lv, "fps": fps, "panels": panels, "punch": punches, "ok": ok}


def _volume(fps: list[FP]) -> float:
    v = 0.0
    for f in fps:
        area = (f.p.x1 - f.p.x0) * (f.p.y1 - f.p.y0)
        if f.rib:                                           # the ribs' and heads' concrete, as an equivalent depth in mm
            v += area * (ribs.equiv_depth(f.rib, f.D) + ribs.head_weight(f.rib, f.D, area, f.rib["head"] / 1e3, 1000.0))
        else:
            v += area * (f.D + f.drop / 9.0)
    return v


def design_level(model, name: str, li: int, pls: list[dict], lat: dict) -> tuple[dict, int | None]:
    """The flat panels of a level: the cheapest thickness (25 mm steps, for the panels whose thickness is free), drop (for flat
    slabs whose drop is auto) and solid head (for waffles whose head is auto) that pass every check, by concrete volume. Returns
    the evaluation at the level's present thickness with that drop and head, and the thickness to grow to (mm) when the present
    one is not enough."""
    panels = {p.id: p for p in model.scheme.panels}
    free_t = any(panels[pl["panel"]].t is None for pl in pls)
    waffle = [panels[pl["panel"]] for pl in pls if panels[pl["panel"]].rib]
    auto_drop = any(panels[pl["panel"]].flat == "slab" and panels[pl["panel"]].drop is None for pl in pls)
    auto_head = any(not p.rib.get("head") for p in waffle)
    t0 = round(model.slab_t[name] * 1e3 / T_STEP) * T_STEP
    t_max = T_MAX_RIBS if waffle else T_MAX
    ts = list(range(max(t0, 125), t_max + 1, T_STEP)) if free_t else [None]
    carried = getattr(model.scheme, "flat_drop", {}).get(name, 0.0) * 1e3
    ds = [d for d in DROPS if d >= carried - 1e-9] if auto_drop else [None]
    if auto_head:
        base = ribs.default_head(min(p.lx for p in waffle)) * 1e3
        carried_h = getattr(model.scheme, "flat_head", {}).get(name, 0.0) * 1e3
        hs = [base + k for k in HEAD_STEPS if base + k >= carried_h - 1e-9] or [carried_h]
    else:
        hs = [None]
    cands = []
    for t in ts:
        for d in ds:
            for h in hs:
                cands.append((_volume(_fps(model, pls, t, d, h)), t or 0, d or 0, h or 0, t, d, h))
    cands.sort(key=lambda c: c[:4])
    chosen = None
    cache = {}
    for *_, t, d, h in cands:
        ev = cache[(t, d, h)] = evaluate(model, name, li, pls, t, d, lat, h)
        if ev["ok"]:
            chosen = (t, d, h)
            break
    if chosen is None:                                # nothing passes: report the present thickness with the largest drop and head
        chosen = (ts[0], ds[-1], hs[-1])
    t_best, d_best, h_best = chosen
    here = cache.get((ts[0], d_best, h_best)) or evaluate(model, name, li, pls, ts[0], d_best, lat, h_best)
    need = int(t_best) if (free_t and t_best is not None and t_best > ts[0] and cache.get((t_best, d_best, h_best), {}).get("ok")) else None
    return here, need


# ------------------------------------------------------------------------------------------------ records
def _fmt_axis(ax: dict, name: str) -> str:
    cs, ms = ax["cs"], ax["ms"]
    ends = "/".join(ax["ends"])
    return (f"{name}: span {ax['l1'] / 1e3:.2f} m (clear {ax['ln'] / 1e3:.2f}), {ends} ends, M0 {ax['M0']:.1f} kNm; "
            f"column strip {ax['w_cs'] / 1e3:.2f} m: -ve {cs['neg'][0]['spec']} / {cs['neg'][1]['spec']}, +ve {cs['pos']['spec']}; "
            f"middle strip {ax['w_ms'] / 1e3:.2f} m: -ve {ms['neg'][0]['spec']} / {ms['neg'][1]['spec']}, +ve {ms['pos']['spec']}")


def _punch_public(r: dict) -> dict:
    out = {k: v for k, v in r.items() if not k.startswith("_")}
    out["alpha"] = [float(a) for a in out["alpha"]]
    return out


def _punch_rows(r: dict) -> list[dict]:
    pos = r["position"]
    rows = [{"ok": r["ok"], "text": (
        f"punching at {r['id']} ({pos} column{', continuity x 1.15' if r.get('continuity') else ''}): stress {r['tau']:.2f} N/mm2 "
        f"{'<=' if r['tau'] <= r['ks_tc'] + 1e-9 else '>'} ks tau_c {r['ks_tc']:.2f}"
        f"{'' if r['links'] is None else f' (shear reinforcement needed, up to 1.5 tau_c = {r['tau_max']:.2f})'} "
        f"on {r['b0']:.0f} mm at d/2 = {r['d'] / 2:.0f} mm, V {r['V']:.0f} kN, transfer moments "
        f"{r['M_c'][0]:.0f} / {r['M_c'][1]:.0f} kNm, case {r['combo']} (IS 456 cl 31.6)")}]
    if r["links"]:
        k = r["links"]
        rows.append({"ok": True, "text": f"shear reinforcement at {r['id']}: {k['Asv']:.0f} mm2 of links on each of {k['lines']} "
                                         f"perimeter{'s' if k['lines'] != 1 else ''} out to {k['reach']:.0f} mm from the column (cl 31.6.3.2)"})
    if r["edge_check"]:
        e = r["edge_check"]
        edge = "the solid head" if e.get("eta", 1.0) < 1.0 else "the drop"
        ribs_only = f" (only the ribs across the perimeter carry it: {e['eta']:.2f} of the width)" if e.get("eta", 1.0) < 1.0 else ""
        rows.append({"ok": e["ok"], "text": f"punching at the edge of {edge} at {r['id']}: {e['tau']:.2f} "
                                            f"{'<=' if e['ok'] else '>'} ks tau_c {e['ks_tc']:.2f} N/mm2 on {e['b0']:.0f} mm, d {e['d']:.0f} mm{ribs_only}"})
    return rows


def records(ev: dict, name: str) -> list[dict]:
    """The panel records of an evaluation, in the shape the slab outputs read (design.slabs), with a `flat` block."""
    lv, out = ev["lv"], []
    for pid, e in ev["panels"].items():
        f, d = e["f"], e["d"]
        p = f.p
        checks = []
        if e["limits"]:
            checks.append({"ok": False, "warn": True, "text": (
                "outside the limits of the direct design method (IS 456 cl 31.4.1), so these moments are not a design; the equivalent "
                "frame method (cl 31.5) is not built: " + "; ".join(e["limits"]))})
        for ax, nm in (("x", "X"), ("y", "Y")):
            checks.append({"ok": True, "text": _fmt_axis(d[ax], nm)})
            if d[ax]["beta"] > 1.0 + 1e-9:
                checks.append({"ok": True, "text": f"{nm}: live load over half the dead load and the columns too flexible (alpha_c under the "
                                                   f"Table 17 minimum): positive moments x {d[ax]['beta']:.2f} (cl 31.4.6)"})
        ok_d, actual, allowed, axis = e["defl"]
        checks.append({"ok": bool(ok_d), "text": f"span/d {actual:.1f} {'<=' if ok_d else '>'} {allowed:.1f}, longer span along "
                                                 f"{axis.upper()}{'' if f.drop > 0 else ', x 0.9 for a slab without drops'} (IS 456 cl 31.2.1, 23.2.1)"})
        tp = None
        if f.rib:                                           # the rules of cl 30.5, the ribs beyond the solid head, the topping mesh
            checks += [{"ok": ok, "text": text} for ok, text in ribs.geometry(f.rib, f.D)]
            for ax, nm in (("x", "X"), ("y", "Y")):
                for k, c in enumerate(d[ax]["head_edge"]):
                    checks.append({"ok": c["ok"], "text": (
                        f"{nm}: ribs at the edge of the solid head ({f.rib['head']:.0f} mm square), {c['a']:.0f} mm from the support face "
                        f"{'start' if k == 0 else 'end'}: hogging {c['M']:.1f} kNm per rib against {c['cap']:.1f} kNm a {f.rib['bw']:.0f} mm "
                        f"rib carries" + (f", {c['bars']} top bars" if c["bars"] else "") + " (moment taken to fall off over a quarter of the clear span)")})
            tp = ribs.topping(f.rib, f.wu, lv.fck, lv.fy, lv.cover)
            checks.append({"ok": tp["ok"], "text": tp["text"]})
        if not e["steel_ok"]:
            bad = [f"{ax.upper()} {part}" for ax in d for part, item in
                   (("column strip +ve", d[ax]["cs"]["pos"]), ("middle strip +ve", d[ax]["ms"]["pos"]),
                    ("column strip -ve (start)", d[ax]["cs"]["neg"][0]), ("column strip -ve (end)", d[ax]["cs"]["neg"][1]),
                    ("middle strip -ve (start)", d[ax]["ms"]["neg"][0]), ("middle strip -ve (end)", d[ax]["ms"]["neg"][1])) if not item["ok"]]
            checks.append({"ok": False, "text": f"the slab is too thin to carry the moment singly reinforced: {', '.join(bad)}"})
        for cid in e["punch"]:
            checks += _punch_rows(ev["punch"][cid])
        status = "fail" if e["fail"] else "flagged" if e["limits"] else "ok"
        cs = {ax: d[ax]["cs"] for ax in d}
        steel = {"x_mid": cs["x"]["pos"]["spec"], "y_mid": cs["y"]["pos"]["spec"],
                 "x_sup": max(cs["x"]["neg"], key=lambda t: t["area"])["spec"],
                 "y_sup": max(cs["y"]["neg"], key=lambda t: t["area"])["spec"]}
        if tp is not None:
            steel["topping"] = tp["bars"] or "-"
        areas = {"x_mid": cs["x"]["pos"]["area"], "y_mid": cs["y"]["pos"]["area"],
                 "x_sup": max(t["area"] for t in cs["x"]["neg"]), "y_sup": max(t["area"] for t in cs["y"]["neg"])}
        Mu = {"x_mid": cs["x"]["pos"]["M"], "y_mid": cs["y"]["pos"]["M"],
              "x_sup": max(abs(t["M"]) for t in cs["x"]["neg"]), "y_sup": max(abs(t["M"]) for t in cs["y"]["neg"])}
        cont = {side: bool(lv.adjacent(f, side)) for side in "SNWE"}
        out.append({"level": name, "id": pid, "kind": "slab", "label": p.label, "occupancy": f.pl["occupancy"],
                    "D": float(f.D), "lx": p.lx * 1e3, "ly": p.ly * 1e3, "ratio": p.ly / p.lx, "wu": float(f.wu),
                    "case": f"{'waffle flat slab with solid heads' if f.rib else 'flat slab with drops' if p.flat == 'slab' and f.drop > 0 else 'flat slab' if p.flat == 'slab' else 'flat plate'}, "
                            f"direct design method (IS 456 cl 31.4)",
                    "continuity": cont, "Mu": Mu, "steel": steel, "areas": areas,
                    "short_along": "X" if (p.x1 - p.x0) <= (p.y1 - p.y0) else "Y", "torsion_steel": None, "disc_top": 0.0,
                    "checks": checks, "status": status, "x0": p.x0, "y0": p.y0, "x1": p.x1, "y1": p.y1,
                    **({"rib": {"kind": "waffle", "bw": f.rib["bw"], "s": f.rib["s"], "df": f.rib["df"], "block": 0.0, "D": float(f.D),
                                "head": float(f.rib["head"]),
                                "weight": {"slab": ribs.self_weight(f.rib, f.D), "solid": RCC * f.D / 1000.0,
                                           "equiv_depth": ribs.equiv_depth(f.rib, f.D)},
                                "topping": {k: v for k, v in tp.items() if k != "text"}}} if f.rib else {}),
                    "flat": {"type": p.flat, "drop": float(f.drop), "head": float(f.head * 1e3), "D_drop": float(f.D + f.drop),
                             "x": d["x"], "y": d["y"], "limits": e["limits"], "punch": e["punch"],
                             "defl": {"actual": float(actual), "allowed": float(allowed), "axis": axis, "ok": bool(ok_d)}}})
    return out


def design_flat_level(model, name: str, li: int, pls: list[dict], lat: dict) -> tuple[list[dict], int | None]:
    """The records of a level's flat panels, and the thickness (mm) the level should grow to when it is too thin. The punching
    records are kept in model.flat['punch'][level][column id]."""
    ev, need = design_level(model, name, li, pls, lat)
    model.flat.setdefault("punch", {})[name] = {cid: _punch_public(r) for cid, r in ev["punch"].items()}
    model.flat.setdefault("drop", {})[name] = max((f.drop for f in ev["fps"]), default=0.0)
    heads = [f.rib["head"] for f in ev["fps"] if f.rib]
    if heads:
        model.flat.setdefault("head", {})[name] = max(heads)
    return records(ev, name), need


def column_moments(model) -> dict:
    """The gravity moments the flat slabs put into the columns, for the column design: {(column key 'Level:Id', 'bottom'|'top'):
    {'mux': (dead, live), 'muy': (dead, live)}} in kN.m unfactored. A span along X gives a moment in the x-z plane, which is
    the column's muy; along Y, its mux. The moment at a joint goes to the column above and below in proportion to their
    stiffness (cl 31.4.5.2), all to the one below under a roof."""
    out = {}
    by_level = {}
    for pl in model.panel_loads:
        if pl["kind"] == "slab" and pl.get("flat"):
            by_level.setdefault(pl["level"], []).append(pl)
    names = [lv.name for lv in model.levels]
    for name, pls in by_level.items():
        li = names.index(name)
        lv = Level(model, name, li, _fps(model, pls, None, None))
        lv.resolve()
        for c in lv.cols:
            mom = col_moments(lv, c)
            if not mom:
                continue
            kb = (1.0 / lv.h_below) if lv.h_below else 0.0
            ka = (1.0 / lv.h_above) if lv.h_above else 0.0
            if f"{name}:{c.id}" not in model.col_el:
                ka = 0.0
            tot = kb + ka
            if tot <= 0:
                continue
            for end, key, share in (("top", f"{names[li - 1]}:{c.id}" if li > 0 else None, kb / tot),
                                    ("bottom", f"{name}:{c.id}", ka / tot)):
                if key is None or share <= 0 or key not in model.col_el:
                    continue
                row = out.setdefault((key, end), {"mux": (0.0, 0.0), "muy": (0.0, 0.0)})
                for axis, which in (("x", "muy"), ("y", "mux")):
                    if axis in mom:
                        md, ml, _ = mom[axis]
                        row[which] = (row[which][0] + share * md, row[which][1] + share * ml)
    return out
