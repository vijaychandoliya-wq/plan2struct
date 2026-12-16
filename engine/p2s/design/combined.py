"""Combined (rectangular, trapezoidal) and strap footings, phase D of docs/plan-member-types-and-plan-editor.md.

Footings here carry more than one column. They are designed after the isolated pads are sized and use the
same service and factored load vectors as the pads (design/footings.py):

  bearing   service DL+LL on the safe bearing capacity; seismic combinations at +25 % on the Meyerhof
            effective area (IS 1893 Table 1, engineer to confirm for the soil); self weight and backfill
            as 1.10 of the load, as for the pads
  combined  rigid footing under a line of columns. The footing is centred on the resultant of the DL+LL
            column loads so the soil pressure is uniform under service gravity loads (rectangle: the
            footing is symmetric about the resultant; trapezoid: B1 and B2 put the centroid on it).
            Shear force and bending moment follow from the factored soil pressure and the column loads,
            enveloped over the combinations; the strip is designed as a beam of the footing width
            (flexure cl 38 / Annex G, shear cl 34.2.4.1(a) and cl 40), punching at each column (cl 31.6),
            and a transverse band under each column that cantilevers to the footing edge (cl 34.2.3.2)
  strap     two pads joined by a strap beam that does not bear on the soil. R1 = P1 l / (l - e) and
            R2 = P1 + P2 - R1; the exterior pad is a one-way strip cantilevering from the strap, the
            interior pad a pad under R2, the strap a beam (cl 22, 23, 40). IS 456 has no strap clause

Seismic results are magnitudes, so their sign is unknown. Every sign pattern of the seismic axial
force over the columns of a footing is tried (all, for up to 8 columns), and the column base moments
are added in the direction that hurts: as for the pads. Column moments enter the strip as couples
taken in both senses. The soil is taken as a linear (rigid footing) pressure; where that would put the
soil in tension, a triangle over the part of the footing in contact stands in for it.

Constants marked VERIFY are practice values to check against the licensed codes.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

import numpy as np

from ..codes import is456
from . import bef as bm
from . import soil
from .common import BAR_AREA, ceil_to, choose_bars, floor_to, slab_bars

SELF_WEIGHT = 1.10        # footing and backfill, as a factor on the column load (as the pads)
SEISMIC_INC = 1.25        # IS 1893 Table 1: allowable bearing up to 25 % higher in seismic combinations
MIN_PROJ = 0.30           # m beyond the column face to the footing edge (the pads' b + 0.6)
MAX_COMBINED_B = 4.0      # m; a wider combined footing is not practical: raft or piles
MAX_COMBINED_L = 15.0     # m
COLLINEAR_TOL = 0.15      # m; columns this close to a line count as on it
ENUM_LIMIT = 8            # columns up to which every sign pattern of the seismic axial force is tried
STRAP_MIN_CLEAR = 0.30    # m clear between the pads along a strap
STRAP_MAX_OFFSET = 1.5   # m, column 1 centre to the plot line: beyond this a pad can be centred on the column
STRAP_ASPECT = 2.0        # exterior pad: long side at most this times the short side along the strap (practice)
STRAP_B_MIN = 0.30        # m
STRAP_D_RATIO = 10        # strap depth about l / 10 (practice, between l/8 and l/12)
RIGID_LAMBDA = 1.75       # IS 2950 App. C: rigid when the column spacing is under 1.75 / lambda
BEF_ELEMENT = 0.1         # m: longest element of the beam on springs (strip footings)


@dataclass
class Col:
    """One column's loads on its footing: reactions (Rz, Rmx, Rmy at indices 2, 3, 4) of each load case."""
    id: str
    x: float
    y: float
    b: float                 # size along X, m
    d: float                 # size along Y, m
    D: np.ndarray
    L: np.ndarray
    E: np.ndarray            # seismic envelope (magnitudes)


# ------------------------------------------------------------------------------------------ geometry
def polygon_area(poly) -> float:
    a = 0.0
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        a += x1 * y2 - x2 * y1
    return abs(a) / 2


def polygon_perimeter(poly) -> float:
    return sum(math.hypot(x2 - x1, y2 - y1) for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]))


def offset_area(poly, d: float) -> float:
    """Area of a convex polygon pushed out by d on every side: A + d P + d^2 sum tan(phi/2)."""
    n = len(poly)
    tans = 0.0
    for i in range(n):
        p0, p1, p2 = poly[i - 1], poly[i], poly[(i + 1) % n]
        a1 = math.atan2(p1[1] - p0[1], p1[0] - p0[0])
        a2 = math.atan2(p2[1] - p1[1], p2[0] - p1[0])
        phi = abs((a2 - a1 + math.pi) % (2 * math.pi) - math.pi)
        tans += math.tan(phi / 2)
    return polygon_area(poly) + d * polygon_perimeter(poly) + d * d * tans


def bbox(polys):
    xs = [p[0] for poly in polys for p in poly]
    ys = [p[1] for poly in polys for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def rect_poly(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


class Strip:
    """A footing under a column line: a trapezoid whose width runs linearly from B0 at u = 0 to B1 at u = L,
    u measured along the axis ('x' or 'y') from s0; the centre line sits at t = tc."""

    def __init__(self, axis: str, s0: float, L: float, tc: float, B0: float, B1: float):
        self.axis, self.s0, self.L, self.tc, self.B0, self.B1 = axis, s0, L, tc, B0, B1

    def width(self, u):
        return self.B0 + (self.B1 - self.B0) * np.asarray(u) / self.L

    @property
    def area(self) -> float:
        return self.L * (self.B0 + self.B1) / 2

    @property
    def ubar(self) -> float:
        """Centroid along the axis, from s0."""
        return self.L * (self.B0 + 2 * self.B1) / (3 * (self.B0 + self.B1))

    @property
    def cen(self) -> float:
        return self.s0 + self.ubar

    @property
    def Ia(self) -> float:
        """Second moment of area about the transverse axis through the centroid."""
        k = (self.B1 - self.B0) / self.L
        return self.B0 * self.L ** 3 / 3 + k * self.L ** 4 / 4 - self.area * self.ubar ** 2

    @property
    def It(self) -> float:
        """Second moment of area about the long axis."""
        if abs(self.B1 - self.B0) < 1e-9:
            return self.B0 ** 3 * self.L / 12
        return self.L * (self.B1 ** 4 - self.B0 ** 4) / (4 * (self.B1 - self.B0)) / 12

    @property
    def Bmax(self) -> float:
        return max(self.B0, self.B1)

    def poly(self):
        a, b = self.s0, self.s0 + self.L
        if self.axis == "x":
            return [[a, self.tc - self.B0 / 2], [b, self.tc - self.B1 / 2], [b, self.tc + self.B1 / 2], [a, self.tc + self.B0 / 2]]
        return [[self.tc - self.B0 / 2, a], [self.tc - self.B1 / 2, b], [self.tc + self.B1 / 2, b], [self.tc + self.B0 / 2, a]]

    def centroid_xy(self):
        c = self.cen
        return (c, self.tc) if self.axis == "x" else (self.tc, c)


# ------------------------------------------------------------------------------------------ load cases
def _patterns(n: int):
    if n <= ENUM_LIMIT:
        return list(itertools.product((1, -1), repeat=n))
    pats = {tuple([1] * n), tuple([-1] * n)}
    for k in range(1, n):
        pats.add(tuple([1] * k + [-1] * (n - k)))
        pats.add(tuple([-1] * k + [1] * (n - k)))
    return sorted(pats)


def _tag(base: str, pat) -> str:
    if all(p > 0 for p in pat):
        return f"{base}+E"
    if all(p < 0 for p in pat):
        return f"{base}-E"
    return f"{base}±E({''.join('+' if p > 0 else '-' for p in pat)})"


def _stack(cols):
    D = np.array([c.D for c in cols], float)
    L = np.array([c.L for c in cols], float)
    E = np.abs(np.array([c.E for c in cols], float))
    return D, L, E


def service_cases(cols):
    """DL+LL, then DL+LL and DL with the seismic axial force of every column up or down."""
    D, L, E = _stack(cols)
    g = D + L
    out = [{"name": "DL+LL", "P": g[:, 2].copy(), "Mx": np.abs(g[:, 3]), "My": np.abs(g[:, 4]), "inc": 1.0, "seis": False}]
    for pat in _patterns(len(cols)):
        s = np.array(pat, float)
        for base, nm in ((g, "DL+LL"), (D, "DL")):
            out.append({"name": _tag(nm, pat), "P": base[:, 2] + s * E[:, 2], "Mx": np.abs(base[:, 3]) + E[:, 3],
                        "My": np.abs(base[:, 4]) + E[:, 4], "inc": SEISMIC_INC, "seis": True})
    return out


def factored_cases(cols):
    """1.5(DL+LL), 1.2(DL+LL±E), 1.5(DL±E) as the pads, with every sign pattern of the seismic axial force."""
    D, L, E = _stack(cols)
    out = [{"name": "1.5(DL+LL)", "P": 1.5 * (D + L)[:, 2], "Mx": 1.5 * np.abs((D + L)[:, 3]), "My": 1.5 * np.abs((D + L)[:, 4])}]
    for pat in _patterns(len(cols)):
        s = np.array(pat, float)
        for nm, fg, fe, base in (("1.2(DL+LL", 1.2, 1.2, D + L), ("1.5(DL", 1.5, 1.5, D)):
            out.append({"name": _tag(nm, pat) + ")", "P": fg * base[:, 2] + s * fe * E[:, 2],
                        "Mx": fg * np.abs(base[:, 3]) + fe * E[:, 3], "My": fg * np.abs(base[:, 4]) + fe * E[:, 4]})
    return out


# ------------------------------------------------------------------------------------------ bearing
def _axes(cols, axis):
    """Positions along and across the axis, column sizes along and across, and which moment is which."""
    if axis == "x":
        return (np.array([c.x for c in cols]), np.array([c.y for c in cols]),
                np.array([c.b for c in cols]), np.array([c.d for c in cols]), "My", "Mx")
    return (np.array([c.y for c in cols]), np.array([c.x for c in cols]),
            np.array([c.d for c in cols]), np.array([c.b for c in cols]), "Mx", "My")


def _moments(plan: Strip, cols, case):
    """(P with self weight, M along, M across) about the footing centroid. The moments of the axial loads
    are exact; column base moments are added in the direction that hurts."""
    s, t, _, _, ma, mt = _axes(cols, plan.axis)
    P = case["P"]
    return (SELF_WEIGHT * P.sum(), abs(float((P * (s - plan.cen)).sum())) + float(case[ma].sum()),
            abs(float((P * (t - plan.tc)).sum())) + float(case[mt].sum()))


def _bearing_case(plan: Strip, cols, case, sbc: float) -> dict:
    P, Ma, Mt = _moments(plan, cols, case)
    inc = case["inc"]
    A, L = plan.area, plan.L
    out = {"P": P, "uplift": False, "bad": False, "qmax": 0.0, "qmin": 0.0}
    if not case["seis"]:
        ends = [(0.0, plan.B0), (L, plan.B1)]
        qa = P / A
        hi = max(qa + Ma * abs(u - plan.ubar) / plan.Ia + Mt * B / 2 / plan.It for u, B in ends)
        lo = min(qa - Ma * abs(u - plan.ubar) / plan.Ia - Mt * B / 2 / plan.It for u, B in ends)
        out.update(qmax=hi, qmin=lo, bad=lo < 0, uniform=qa)
    else:
        if P <= 0:
            out.update(uplift=True)
            return out
        beq = A / L
        ea, et = Ma / P, Mt / P
        out["bad"] = ea > L / 4 or et > beq / 4
        out["qmax"] = P / ((L - 2 * ea) * (beq - 2 * et)) if 2 * ea < L and 2 * et < beq else 0.0
    out["ratio"] = out["qmax"] / (sbc * inc)
    out["ok"] = out["qmax"] <= sbc * inc and not out["bad"] and out["qmax"] > 0
    return out


def _bearing(plan: Strip, cols, cases, sbc: float):
    """Worst ratio of pressure to allowable over the cases; whether all pass; whether any column group lifts."""
    worst, ok, uplift, ex = 0.0, True, False, None
    for c in cases:
        r = _bearing_case(plan, cols, c, sbc)
        if r["uplift"]:
            uplift = True
            continue
        worst = max(worst, r["ratio"])
        if not r["ok"]:
            ok = False
        if c["name"] == "DL+LL":
            ex = r
    return worst, ok, uplift, ex


# ------------------------------------------------------------------------------------------ strip forces
def _grid_beam(plan: Strip, s_loc, a_loc) -> np.ndarray:
    """The positions the forces of a footing on springs are read at: the finite element nodes and the column faces
    (the shear is interpolated between them, a straight line over 0.1 m)."""
    pts = np.concatenate([bm.mesh(plan.L, s_loc, BEF_ELEMENT), s_loc - a_loc / 2, s_loc + a_loc / 2])
    return np.unique(np.round(np.clip(pts, 0.0, plan.L), 6))


def _grid(plan: Strip, s_loc, a_loc) -> np.ndarray:
    n = max(int(math.ceil(plan.L / 0.02)), 50) + 1
    pts = [np.linspace(0.0, plan.L, n), s_loc, s_loc - a_loc / 2, s_loc + a_loc / 2]
    g = np.unique(np.round(np.clip(np.concatenate(pts), 0.0, plan.L), 6))
    return g


def _pressure(plan: Strip, grid, P: float, Mc: float):
    """Soil pressure q(u) kN/m2 for a net load P and moment Mc about the centroid (rigid footing); a triangle
    over the contact length when the linear pressure would pull. None when the resultant is outside."""
    q = P / plan.area + Mc * (grid - plan.ubar) / plan.Ia
    if q.min() >= -1e-9:
        return np.maximum(q, 0.0)
    e = Mc / P
    beq = plan.area / plan.L
    dist = (plan.L - plan.ubar) if e > 0 else plan.ubar     # centroid to the loaded end
    c = 3 * (dist - abs(e))
    if c <= 1e-6:
        return None
    peak = 2 * P / (beq * c)
    q = np.zeros_like(grid)
    if e > 0:
        m = grid >= plan.L - c
        q[m] = peak * (grid[m] - (plan.L - c)) / c
    else:
        m = grid <= c
        q[m] = peak * (c - grid[m]) / c
    return q


def _diagram(plan: Strip, grid, s_loc, Pu, couples):
    """V and M (sagging positive) along the footing for the column loads Pu (down) and couples (kNm, added to
    the moment of the loads about the centroid). Returns (V_before, V_after, M_before, M_after, q) or None."""
    P = float(Pu.sum())
    if P <= 1e-9:
        return None
    Mc = float((Pu * (s_loc - plan.ubar)).sum() + couples.sum())
    q = _pressure(plan, grid, P, Mc)
    if q is None:
        return None
    w = plan.width(grid) * q
    n = len(grid)
    W = np.concatenate([[0.0], np.cumsum(0.5 * (w[1:] + w[:-1]) * np.diff(grid))])
    jumpP = np.zeros(n)
    jumpM = np.zeros(n)
    for u, p, cp in zip(s_loc, Pu, couples):
        k = int(np.argmin(np.abs(grid - u)))
        jumpP[k] += p
        jumpM[k] += cp
    Vb = W - (np.cumsum(jumpP) - jumpP)
    Va = Vb - jumpP
    Mb = np.zeros(n)
    Ma = np.zeros(n)
    for k in range(1, n):
        Mb[k] = Ma[k - 1] + 0.5 * (Va[k - 1] + Vb[k]) * (grid[k] - grid[k - 1])
        Ma[k] = Mb[k] + jumpM[k]
    return Vb, Va, Mb, Ma, q


class Envelope:
    """Extremes of the strip's shear force and bending moment over every factored case."""

    def __init__(self, plan: Strip, cols, fcases, soil_beam: dict | None = None):
        """soil_beam {"EI": kN.m2, "ks": kN/m3} replaces the rigid-footing soil pressure by a beam on Winkler springs
        (strip footings): the forces then depend on the footing's own stiffness."""
        self.plan = plan
        s, _, a, c, ma, _ = _axes(cols, plan.axis)
        self.s_loc = s - plan.s0
        self.a = a
        self.c = c
        self.grid = g = _grid(plan, self.s_loc, a) if soil_beam is None else _grid_beam(plan, self.s_loc, a)
        n = len(g)
        self.Mpos = np.full(n, -np.inf)
        self.Mneg = np.full(n, np.inf)
        self.Pu_max = np.zeros(len(cols))
        self.qu = 0.0
        self.skipped = 0
        self.punch = [[] for _ in cols]       # (Pu, soil pressure at the column) over the cases
        self._V = []                          # (V before, V after) of every case, for the shear read at d
        self.lifted = 0
        if soil_beam is not None:
            self.beam = bm.BeamOnSprings(bm.mesh(plan.L, self.s_loc, BEF_ELEMENT), soil_beam["EI"], soil_beam["ks"] * plan.B0)
            self._ks = soil_beam["ks"]
            self._col_nodes = np.array([int(np.argmin(np.abs(self.beam.x - u))) for u in self.s_loc])
        for fc in fcases:
            Pu = fc["P"]
            if Pu.sum() <= 1e-9:
                continue
            for sg in (1.0, -1.0):
                if soil_beam is not None:
                    dg = self._diagram_beam(g, Pu, sg * fc[ma])
                else:
                    dg = _diagram(plan, g, self.s_loc, Pu, sg * fc[ma])
                if dg is None:
                    self.skipped += 1
                    continue
                Vb, Va, Mb, Ma, q = dg
                self.Mpos = np.maximum(self.Mpos, np.maximum(Mb, Ma))
                self.Mneg = np.minimum(self.Mneg, np.minimum(Mb, Ma))
                self._V.append(np.maximum(np.abs(Vb), np.abs(Va)))
                self.qu = max(self.qu, float(q.max()))
                for i, u in enumerate(self.s_loc):
                    self.punch[i].append((float(Pu[i]), float(np.interp(u, g, q))))
                    self.Pu_max[i] = max(self.Pu_max[i], float(Pu[i]))

    def _diagram_beam(self, g, Pu, couples):
        """The same (Vb, Va, Mb, Ma, q) as _diagram, from the beam on springs (the soil takes no tension)."""
        P = np.zeros(len(self.beam.x))
        C = np.zeros(len(self.beam.x))
        P[self._col_nodes] = Pu
        C[self._col_nodes] = couples
        sol = self.beam.solve(P, C)
        if sol["lifted"]:
            self.lifted += 1
        f = self.beam.field(sol, g)
        e = np.clip(np.searchsorted(self.beam.x, g, side="right") - 1, 0, self.beam.ne - 1)
        q = np.where(sol["on"][e] > 0, self._ks * np.maximum(f["w"], 0.0), 0.0)
        return f["V_before"], f["V_after"], f["M_before"], f["M_after"], q

    @property
    def sag(self) -> float:
        return max(float(self.Mpos.max()), 0.0)

    @property
    def hog(self) -> float:
        return max(-float(self.Mneg.min()), 0.0)

    def shear_at(self, d: float) -> tuple[float, float]:
        """Largest |V| at d from the faces of every column (cl 34.2.4.1(a)), and where (m from s0)."""
        pts = [pt for u, a in zip(self.s_loc, self.a) for pt in (u - a / 2 - d, u + a / 2 + d) if 0.0 < pt < self.plan.L]
        best, where = 0.0, 0.0
        for V in self._V:
            for pt in pts:
                v = float(np.interp(pt, self.grid, V))
                if v > best:
                    best, where = v, pt
        return best, where


# ------------------------------------------------------------------------------------------ section helpers
def _long_bars(ast: float, width_mm: float, cover: float):
    """(n, dia) of one layer for ast mm2 across width_mm; bigger bars are tried when they do not fit."""
    r = choose_bars(ast, width_mm, cover, 10, dias=(12, 16, 20, 25, 28, 32), nmin=2, nmax=80)
    if r is None:
        dia = 32
        return max(2, math.ceil(ast / BAR_AREA[dia])), dia, False
    return r[0], r[1], True


def _min_steel(fy: float, b: float, d: float, B_mm: float, D: float) -> float:
    return max(is456.ast_min_beam(fy, b, d), 0.0012 * B_mm * D)


def _punch(fck, Pu, q, a, c, d_mm, u, L, B, tc_off):
    """Punching shear stress at d/2 from the column faces, the perimeter cut short by the footing edges
    (cl 31.6.1): returns (tau_v, tau_perm)."""
    dm = d_mm / 1000
    ua0, ua1 = u - a / 2 - dm / 2, u + a / 2 + dm / 2
    tt0, tt1 = tc_off - c / 2 - dm / 2, tc_off + c / 2 + dm / 2
    cut_a0, cut_a1 = ua0 < 0, ua1 > L
    cut_t0, cut_t1 = tt0 < -B / 2, tt1 > B / 2
    a0, a1 = max(ua0, 0.0), min(ua1, L)
    t0, t1 = max(tt0, -B / 2), min(tt1, B / 2)
    la, lt = a1 - a0, t1 - t0
    b0 = ((0 if cut_a0 else lt) + (0 if cut_a1 else lt) + (0 if cut_t0 else la) + (0 if cut_t1 else la)) * 1000
    area = la * lt
    vp = (Pu - q * area) * 1e3
    tv = vp / (b0 * d_mm) if b0 > 0 else math.inf
    return tv, is456.punching_shear_strength(fck, a * 1000, c * 1000)


# ------------------------------------------------------------------------------------------ combined footings
def _collinear(cols, tol=COLLINEAR_TOL):
    """'x' (all columns on one y), 'y', or None."""
    ys = [c.y for c in cols]
    xs = [c.x for c in cols]
    if max(ys) - min(ys) <= tol and len(cols) > 1:
        return "x"
    if max(xs) - min(xs) <= tol and len(cols) > 1:
        return "y"
    return None


def plan_limits(plot, axis):
    """(lo, hi) of the plot along the axis and across it."""
    if plot is None:
        inf = math.inf
        return (-inf, inf), (-inf, inf)
    if axis == "x":
        return (plot.x0, plot.x1), (plot.y0, plot.y1)
    return (plot.y0, plot.y1), (plot.x0, plot.x1)


def rect_would_cross(cols, plot, axis=None) -> tuple[bool, float]:
    """Does the footing symmetric about the load resultant stand outside the plot? (and by how much, m)"""
    axis = axis or _collinear(cols)
    if axis is None or plot is None:
        return False, 0.0
    s, _, a, _, _, _ = _axes(cols, axis)
    P = np.array([float((c.D + c.L)[2]) for c in cols])
    sr = float((P * s).sum() / P.sum())
    h = float(max(abs(s - sr) + a / 2 + MIN_PROJ))
    (lo, hi), _ = plan_limits(plot, axis)
    over = max(lo - (sr - h), (sr + h) - hi, 0.0)
    return over > 1e-9, over


def design_combined(basis, cols, kind: str, fixed: dict, plot, ident: str, reason: str = "") -> dict:
    """Design a footing under the collinear columns `cols`: kind 'rect', 'trap', or 'strip' (a rectangle on a beam on Winkler
    springs instead of the rigid-footing statics). Returns the footing record (see design/footings.py for the keys)."""
    sbc, cover = basis.sbc, basis.cover_footing
    axis = _collinear(cols)
    if axis is None:
        return _not_designed(cols, ident, "the columns are not in one line: a combined footing under them "
                             "needs a raft (fdn.raft.flat); the figures shown are the pads")
    s = _axes(cols, axis)[0]
    order = np.argsort(s)
    cols = [cols[i] for i in order]
    s, t, a, c, _, _ = _axes(cols, axis)
    P1 = np.array([float((col.D + col.L)[2]) for col in cols])
    if (P1 <= 0).any():
        return _not_designed(cols, ident, "a column carries no gravity load")
    Pt = float(P1.sum())
    sr = float((P1 * s).sum() / Pt)
    tr = float((P1 * t).sum() / Pt)
    (lo, hi), (tlo, thi) = plan_limits(plot, axis)
    proj = float(fixed.get("proj", MIN_PROJ)) if kind == "strip" else MIN_PROJ
    h_req = float(max(abs(s - sr) + a / 2 + proj))
    fixed_L = fixed.get("Bx" if axis == "x" else "By")
    fixed_B = fixed.get("B") if kind == "strip" else fixed.get("By" if axis == "x" else "Bx")
    cmax = float(c.max())
    Bmin = max(cmax + 2 * MIN_PROJ, 0.6)

    def centre_t(B):
        if tlo > -math.inf and B <= thi - tlo:
            return min(max(tr, tlo + B / 2), thi - B / 2)
        return tr

    # ---- plan shape and size
    if kind in ("rect", "strip"):
        L = fixed_L if fixed_L else ceil_to(2 * h_req, 0.1)
        B = fixed_B if fixed_B else max(ceil_to(SELF_WEIGHT * Pt / (sbc * L), 0.1), Bmin)
        mk = lambda L_, B_: Strip(axis, sr - L_ / 2, L_, centre_t(B_), B_, B_)
        grow_B, grow_L = fixed_B is None, fixed_L is None
        plan = mk(L, B)
    else:
        grow_B, grow_L = True, False
        lo_end = max(float((s - a / 2).min()) - MIN_PROJ, lo)
        hi_end = min(float((s + a / 2).max()) + MIN_PROJ, hi)
        d_lo, d_hi = sr - lo_end, hi_end - sr
        wide_lo = d_lo <= d_hi
        dN = d_hi if wide_lo else d_lo                  # resultant to the narrow end
        dW0 = d_lo if wide_lo else d_hi                 # resultant to the wide end, as the columns need it
        W_room = (sr - lo) if wide_lo else (hi - sr)    # ... as far as the plot lets it go
        dW0 = max(dW0, dN / 2)                           # the centroid of a trapezoid is within a third of the length of the wide end
        if dW0 > W_room + 1e-9:
            return _not_designed(cols, ident, "the plot line leaves no room for a trapezoid whose centroid is under "
                                 "the load resultant: a strap footing is needed")
        dWmax = min(dN, W_room)
        i_n = int(np.argmin(np.abs(s - (sr + dN if not wide_lo else sr - dN))))
        Bn_min = float(c[i_n]) + 0.3                     # the narrow end holds its column with 150 mm to the edge

        def mk(A_):
            """The trapezoid of plan area A_ whose centroid is under the resultant, the wide end moved out until
            the narrow end is wide enough for its column."""
            ext, pick = 0.0, None
            while dW0 + ext <= dWmax + 1e-9:
                dw = dW0 + ext
                Lt = dN + dw
                Sw = 2 * A_ / Lt
                Bw, Bn = Sw * (2 - 3 * dw / Lt), Sw * (3 * dw / Lt - 1)
                pick = (Lt, Bw, Bn, dw)
                if Bn >= Bn_min - 1e-9 and Bw <= MAX_COMBINED_B + 1e-9:
                    break
                ext += 0.1
            Lt, Bw, Bn, dw = pick
            s_lo = sr - dw if wide_lo else sr - dN
            b0, b1 = (Bw, Bn) if wide_lo else (Bn, Bw)
            return Strip(axis, s_lo, Lt, centre_t(max(Bw, Bn)), b0, b1)
        A_need = SELF_WEIGHT * Pt / sbc
        A_cur = A_need
        plan = mk(A_cur)

    def valid(pl):
        if kind == "strip":
            return pl.Bmax <= MAX_COMBINED_B + 1e-9
        if kind != "trap":
            return True
        return min(pl.B0, pl.B1) >= Bn_min - 1e-9 and pl.Bmax <= MAX_COMBINED_B + 1e-9

    sc = service_cases(cols)
    unsized = False
    for it in range(120):
        worst, ok, uplift, ex = _bearing(plan, cols, sc, sbc)
        if (ok or uplift) and valid(plan):
            break
        if kind in ("rect", "strip"):
            Bn = plan.B0 + 0.1
            Ln = plan.L + 0.2
            can_B = grow_B and Bn <= MAX_COMBINED_B + 1e-9
            can_L = grow_L and Ln <= MAX_COMBINED_L + 1e-9
            if (it % 2 == 0 and can_B) or (not can_L and can_B):
                B = round(B + 0.1, 2)
            elif can_L:
                L = round(L + 0.2, 2)
            else:
                unsized = True
                break
            plan = mk(L, B)
        else:
            A_cur += 0.1 * plan.L
            if A_cur / plan.L > MAX_COMBINED_B + 1e-9:
                unsized = True
                break
            plan = mk(A_cur)
    worst, ok, uplift, _ = _bearing(plan, cols, sc, sbc)
    if not ok and not uplift:
        unsized = True
    crosses = False
    if plot is not None:
        bb = bbox([plan.poly()])
        crosses = bb[0] < plot.x0 - 1e-9 or bb[2] > plot.x1 + 1e-9 or bb[1] < plot.y0 - 1e-9 or bb[3] > plot.y1 + 1e-9

    # ---- factored forces
    fcs = factored_cases(cols)
    D0 = fixed.get("D", float(basis.footing_thickness_min * 1000))
    sb = None
    if kind == "strip":
        # a beam on Winkler springs: the forces depend on the footing's own stiffness, so the depth loop makes its own
        # envelope for every depth, and the width grows until the peak soil pressure of every service case is within the SBC
        Ec = is456.ec(basis.fck_footing) * 1e3
        spacing = float(np.diff(np.sort(s)).max()) if len(s) > 1 else 1.0

        def sbeam(pl, D_):
            return {"EI": Ec * pl.B0 * (D_ / 1000) ** 3 / 12, "ks": soil.ks_for(basis, pl.B0), "D": D_ / 1000}
        D_guess = float(fixed.get("D", min(max(D0, ceil_to(spacing * 200, 50)), 900.0)))   # about a fifth of the spacing, for the first bearing
        for _ in range(60):
            for _ in range(40):                      # the width: grow until the peak pressure of every service case is within the SBC
                sb = _bearing_beam(basis, plan, cols, sc, sbeam(plan, D_guess), sbc)
                if sb["ok"] or sb["uplift"] or not grow_B or plan.B0 + 0.1 > MAX_COMBINED_B + 1e-9:
                    break
                B = round(plan.B0 + 0.1, 2)
                plan = mk(L, B)
            fn = lambda D_, pl=plan: Envelope(pl, cols, fcs, sbeam(pl, D_))
            res = _strip_depth(basis, plan, cols, fn, D0, "D" in fixed)
            D = res["D"]
            sb = _bearing_beam(basis, plan, cols, sc, sbeam(plan, D), sbc)
            if sb["ok"] or sb["uplift"] or not grow_B or plan.B0 + 0.1 > MAX_COMBINED_B + 1e-9 or abs(D - D_guess) < 1e-9:
                break
            D_guess = D                              # the stiffness changed: bearing again at the depth the design found
        worst, ok, uplift = sb["worst"], sb["ok"], sb["uplift"]
        unsized = not ok and not uplift
        env = res["env"]
    else:
        env = Envelope(plan, cols, fcs)
        res = _strip_depth(basis, plan, cols, env, D0, "D" in fixed)
        D = res["D"]

    # ---- checks
    checks = []
    q_axial = SELF_WEIGHT * Pt / plan.area
    cx, cy = plan.centroid_xy()
    resultant = (sr, tr) if axis == "x" else (tr, sr)
    off = math.hypot(cx - resultant[0], cy - resultant[1])
    shape_txt = (f"rectangle {plan.L:.2f} x {plan.B0:.2f} m" if kind in ("rect", "strip")
                 else f"trapezoid {plan.L:.2f} m long, {plan.B0:.2f} to {plan.B1:.2f} m wide")
    uniform = off < 1e-6 and kind != "strip"
    if kind == "strip":
        checks += _soil_checks(basis, plan, cols, sb, worst, uplift, shape_txt, D, sbc)
    else:
        checks.append({"ok": worst <= 1.0 and not uplift, "text": f"max soil pressure {worst * 100:.0f} % of allowable (SBC {sbc:.0f} kN/m2; "
                       f"seismic +25 % on effective area; {len(cols)} columns {', '.join(col.id for col in cols)}; {shape_txt})"})
        checks.append({"ok": uniform, "text": f"soil pressure under DL+LL {q_axial:.0f} kN/m2, "
                       f"{'uniform: the load resultant is on the footing centroid' if uniform else f'not uniform: resultant {off * 1000:.0f} mm off the centroid'}"})
    checks += res["checks"]
    lam_chk = None if kind == "strip" else _rigid_check(basis, plan, cols, D, sbc)
    if lam_chk:
        checks.append(lam_chk)
    if crosses:
        checks.append({"ok": False, "text": "crosses the plot line: a trapezoidal or strap footing is needed"})
    if uplift:
        checks.append({"ok": False, "text": "uplift (tension) under a seismic combination (DL - E) even with the columns "
                                            "combined: ties or a heavier footing are required"})
    if unsized:
        checks.append({"ok": False, "text": f"bearing or eccentricity not met within a {MAX_COMBINED_B:.1f} m wide footing: "
                                            "a raft or piles are required (not designed yet)"})
    if env.skipped:
        checks.append({"ok": True, "warn": True, "text": f"{env.skipped} factored combination(s) have the load resultant "
                       "outside the footing and were left out of the force envelope"})
    status = "ok" if all(ch["ok"] or ch.get("warn") for ch in checks) else "fail"
    if uplift or unsized or crosses:
        status = "combine"

    poly = [[round(x, 4), round(y, 4)] for x, y in plan.poly()]
    bb = bbox([poly])
    Bx_, By_ = bb[2] - bb[0], bb[3] - bb[1]
    Pu = max(float(f["P"].sum()) for f in fcs)
    bars = res["bars"]
    long_txt = f"{bars['bottom']['n']}-{bars['bottom']['dia']} bot, {bars['top']['n']}-{bars['top']['dia']} top"
    cross_txt = f"{bars['bands'][0]['dia']} @ {bars['bands'][0]['spacing']:.0f} in column bands" if bars["bands"] else "-"
    legacy = _legacy_bars(plan, bars, basis.cover_footing)
    rec = {
        "id": ident, "column": cols[0].id, "columns": [col.id for col in cols],
        "type": "fdn.strip.column" if kind == "strip" else f"fdn.combined.{'rect' if kind == 'rect' else 'trapezoidal'}",
        "x": cx, "y": cy, "Bx": Bx_, "By": By_, "D": D, "P_service": Pt, "Pu": Pu, "qu": env.qu,
        "ast_x": res["ast_long"] if axis == "x" else res["ast_trans"], "ast_y": res["ast_trans"] if axis == "x" else res["ast_long"],
        "bars_x": long_txt if axis == "x" else cross_txt, "bars_y": cross_txt if axis == "x" else long_txt,
        "bars": legacy, "checks": checks, "status": status, "combined_with": [], "uplift": bool(uplift), "unsized": bool(unsized),
        "outlines": [poly], "strap": None,
        "pressure": ({"q_max": sb["q_max"], "q_min": sb["q_min"], "uniform": False, "combo": "DL+LL"} if kind == "strip" else
                     {"q_max": q_axial, "q_min": q_axial if uniform else _qmin_axial(plan, cols, P1), "uniform": uniform, "combo": "DL+LL"}),
        "reactions": {"columns": [{"id": col.id, "P_service": float(p)} for col, p in zip(cols, P1)], "resultant": list(resultant)},
        "detail": {"axis": axis, "length": plan.L, "B0": plan.B0, "B1": plan.B1, "bars": bars, "Mu_sag": env.sag, "Mu_hog": env.hog,
                   "d": res["d"], **({"method": "springs", "soil": sb["soil"], "proj": proj if "proj" in fixed else
                                                          round(max((plan.L - (float(s.max()) - float(s.min())) - float(a[0] + a[-1]) / 2) / 2, 0.0), 3)}
                                                         if kind == "strip" else {})},
        "quantities": _quantities([poly], D, None),
        "reason": reason, "kind": kind,
    }
    return rec


def _bearing_beam(basis, plan: Strip, cols, cases, sbeam: dict, sbc: float) -> dict:
    """Service cases on the beam on springs: the peak soil pressure against the allowable of each case (seismic +25 %), the
    settlement of DL+LL and its differential between adjacent columns. Self weight and backfill are the 1.10 on the column
    loads, as for the pads."""
    s_loc = _axes(cols, plan.axis)[0] - plan.s0
    ma = _axes(cols, plan.axis)[4]
    beam = bm.BeamOnSprings(bm.mesh(plan.L, s_loc, BEF_ELEMENT), sbeam["EI"], sbeam["ks"] * plan.B0)
    nodes = np.array([int(np.argmin(np.abs(beam.x - u))) for u in s_loc])
    ks = sbeam["ks"]
    worst, ok, uplift = 0.0, True, False
    out = {"q_max": 0.0, "q_min": 0.0, "w": None}
    for c in cases:
        P = SELF_WEIGHT * c["P"]
        if float(P.sum()) <= 0:
            uplift = True
            continue
        for sg in ((1.0,) if not c["seis"] and not np.any(c[ma]) else (1.0, -1.0)):
            Pn, Cn = np.zeros(len(beam.x)), np.zeros(len(beam.x))
            Pn[nodes] = P
            Cn[nodes] = sg * c[ma]
            sol = beam.solve(Pn, Cn)
            q = ks * np.maximum(sol["w"], 0.0)
            ratio = float(q.max()) / (sbc * c["inc"])
            worst = max(worst, ratio)
            if ratio > 1.0 + 1e-9:
                ok = False
            if c["name"] == "DL+LL" and sg == 1.0:
                out.update(q_max=float(q.max()), q_min=float(q.min()), w=sol["w"], lifted=sol["lifted"])
    w = out["w"]
    wc = w[nodes] if w is not None else np.zeros(len(nodes))
    order = np.argsort(s_loc)
    sp_ = np.diff(s_loc[order])
    diff = float(np.max(np.abs(np.diff(wc[order])) / np.maximum(sp_, 1e-9))) if len(wc) > 1 else 0.0
    Ec = is456.ec(basis.fck_footing) * 1e3
    out.update(worst=worst, ok=ok and worst > 0, uplift=uplift, soil={
        "ks": ks, "ks_plate": soil.plate_ks(basis)[0], "assumed": soil.plate_ks(basis)[1],
        "settlement_max": float(1000 * wc.max()) if len(wc) else 0.0, "settlement_min": float(1000 * wc.min()) if len(wc) else 0.0,
        "differential": diff, "lam": soil.lam(ks, Ec, sbeam["D"]),
        "spacing": float(np.diff(np.sort(s_loc)).max()) if len(s_loc) > 1 else 0.0})
    return out


def _soil_checks(basis, plan: Strip, cols, sb: dict, worst: float, uplift: bool, shape_txt: str, D: float, sbc: float) -> list:
    """The checks a footing on springs adds: peak pressure, settlement, differential settlement, assumed soil data and the
    relative stiffness (a short, stiff footing would have been rigid and the statics would have agreed)."""
    so = sb["soil"]
    lim = soil.limits(basis)
    out = [{"ok": worst <= 1.0 and not uplift, "text": f"max soil pressure {worst * 100:.0f} % of allowable (SBC {sbc:.0f} kN/m2; beam on Winkler springs, "
                                                       f"ks = {so['ks']:.0f} kN/m3 for {plan.B0:.1f} m wide, no tension in the soil; seismic +25 %; "
                                                       f"{len(cols)} columns {', '.join(col.id for col in cols)}; {shape_txt})"},
           {"ok": True, "text": f"soil pressure under DL+LL {sb['q_min']:.0f} to {sb['q_max']:.0f} kN/m2 (peaks under the columns)"},
           {"ok": so["settlement_max"] <= lim["max"], "text": f"settlement {so['settlement_max']:.0f} mm at the worst column (Winkler, from the beam on springs) "
                                                              f"vs {lim['max']:.0f} mm for {lim['label']} (IS 1904 Table 1, VERIFY)"},
           {"ok": so["differential"] <= lim["diff"], "text": f"differential settlement {so['differential'] * 1000:.2f} mm per m between adjacent columns vs "
                                                             f"{lim['diff'] * 1000:.2f} mm per m (IS 1904 Table 1, VERIFY)"}]
    if so["assumed"]:
        out.append({"ok": True, "warn": True, "text": f"assumed soil data: ks of a 300 mm plate taken as {so['ks_plate']:.0f} kN/m3 = {soil.KS_PER_SBC:g} x SBC; "
                                                    "give the plate-load value of the geotechnical report in the design basis (ks)"})
    sp_ = so["spacing"]
    lim_sp = RIGID_LAMBDA / so["lam"] if so["lam"] > 0 else math.inf
    out.append({"ok": True, "text": f"relative stiffness: lambda {so['lam']:.3f}/m, largest column spacing {sp_:.2f} m against 1.75/lambda = {lim_sp:.2f} m "
                                    f"({'the footing is rigid; the statics of a combined footing would agree' if sp_ <= lim_sp else 'flexible: the beam on springs governs'}; IS 2950 App. C)"})
    return out


def _qmin_axial(plan, cols, P1):
    return float(SELF_WEIGHT * P1.sum() / plan.area)


def _legacy_bars(plan: Strip, bars: dict, cover: float) -> dict:
    """The {"x": [dia, spacing], "y": [dia, spacing]} mesh older writers read: bars along X and along Y as
    an equivalent uniform spacing over the footing; the structured detail is under bars["detail"]."""
    out = {"x": None, "y": None}
    nb, db = bars["bottom"]["n"], bars["bottom"]["dia"]
    across = plan.Bmax * 1000 - 2 * cover
    sp_long = max(floor_to(across / max(nb - 1, 1), 5), 50.0)
    cols = bars["bands"]
    ntot = sum(b["count"] for b in cols) + bars["dist"]["count"]
    length = plan.L * 1000 - 2 * cover
    sp_tr = max(floor_to(length / max(ntot - 1, 1), 5), 50.0)
    dt = cols[0]["dia"] if cols else bars["dist"]["dia"]
    if plan.axis == "x":
        out["x"], out["y"] = [db, sp_long], [dt, sp_tr]
    else:
        out["y"], out["x"] = [db, sp_long], [dt, sp_tr]
    out["detail"] = bars
    return out


def _rigid_check(basis, plan: Strip, cols, D: float, sbc: float):
    """IS 2950 App. C: the rigid-footing statics hold when the column spacing is under 1.75 / lambda. ks is the plate value of
    the design basis scaled to the footing's width (design/soil.py), the same the strip footing and the raft use."""
    s, _, _, _, _, _ = _axes(cols, plan.axis)
    if len(s) < 2:
        return None
    sp = float(np.diff(np.sort(s)).max())
    Ec = is456.ec(basis.fck_footing) * 1e3            # kN/m2
    Bm = (plan.B0 + plan.B1) / 2
    ks = soil.ks_for(basis, Bm)
    lam = soil.lam(ks, Ec, D / 1000)
    lim = RIGID_LAMBDA / lam
    return {"ok": sp <= lim, "warn": sp > lim,
            "text": f"rigid footing assumed: column spacing {sp:.2f} m vs 1.75/lambda = {lim:.2f} m (ks = {ks:.0f} kN/m3 for {Bm:.1f} m wide, IS 2950 App. B, C)"
                    + ("" if sp <= lim else "; the footing is flexible: give these columns a strip footing on springs (fdn.strip.column) for forces "
                                            "that follow the soil's stiffness")}


def _quantities(polys, D, strap, gap=None):
    """Plan area, concrete, edge length and the PCC and excavation plan areas for the bill of quantities.

    A strap beam is counted once: over the clear length between the pads at its full depth, and inside the pads
    only for what hangs below the pad (the rest of it is already the pad's concrete)."""
    area = sum(polygon_area(p) for p in polys)
    per = sum(polygon_perimeter(p) for p in polys)
    conc = area * D / 1000
    form = per * D / 1000
    depth = D
    if strap:
        L = math.hypot(strap["x2"] - strap["x1"], strap["y2"] - strap["y1"])
        clear = L if gap is None else min(max(gap, 0.0), L)
        sD = strap["D"]
        run = clear * sD + (L - clear) * max(sD - D, 0.0)          # m x mm
        conc += strap["b"] * run / 1000
        form += 2 * run / 1000
        depth = max(D, sD)
    return {"plan_area": area, "concrete": conc, "formwork": form, "pcc_area": sum(offset_area(p, 0.15) for p in polys),
            "excavation_area": sum(offset_area(p, 0.30) for p in polys), "depth": depth}


def _not_designed(cols, ident, why):
    """A group the engine cannot design: not a bearing area or a forces envelope, only the reason."""
    return {"id": ident, "columns": [c.id for c in cols], "failed": why}


# ------------------------------------------------------------------------------------------ strip design (depth loop)
def _strip_depth(basis, plan: Strip, cols, env, D0: float, fixed_D: bool) -> dict:
    """The depth loop. `env` is the force Envelope, or a function of the depth D (mm) that returns one, for a footing on
    springs whose forces change with its stiffness; the Envelope used for the final D comes back in the result."""
    env_for = env if callable(env) else (lambda D_: env)
    env = env_for(D0)
    fck, fy, cover = basis.fck_footing, basis.fy, basis.cover_footing
    B = plan.Bmax
    Bm = (plan.B0 + plan.B1) / 2
    B_mm = B * 1000
    s_loc, a, c = env.s_loc, env.a, env.c
    t = _axes(cols, plan.axis)[1]
    t_off = t - plan.tc
    D = D0
    for _ in range(1 if fixed_D else 60):
        d = D - cover - 20
        dm = d / 1000
        env = env_for(D)
        checks = []
        # --- longitudinal flexure, as a beam of the footing width
        Mu_s, Mu_h = env.sag * 1e6, env.hog * 1e6
        mlim = is456.mu_lim(fck, fy, B_mm, d)
        mlim_ok = Mu_s <= mlim and Mu_h <= mlim
        ast_min = _min_steel(fy, B_mm, d, B_mm, D)
        ast_b = max(is456.ast_singly(min(Mu_s, 0.999 * mlim), fck, fy, B_mm, d), ast_min)
        ast_t = max(is456.ast_singly(min(Mu_h, 0.999 * mlim), fck, fy, B_mm, d), ast_min)
        # --- one-way shear at d from the column faces (cl 34.2.4.1(a)), stirrups when it exceeds tau_c
        V, where = env.shear_at(dm)
        tv = V * 1e3 / (B_mm * d)
        pt = 100 * min(ast_b, ast_t) / (B_mm * d)
        tcv = is456.tau_c(pt, fck)
        tcmax = is456.tau_c_max(fck)
        shear_ok = tv <= tcmax
        legs = max(2, 2 * math.ceil(Bm / 1.0))
        stir = None
        if tv > tcv and shear_ok:
            asv = legs * BAR_AREA[10]
            try:
                sp, _ = is456.stirrup_spacing(V * 1e3, fck, fy, B_mm, d, pt, asv)
                stir = {"dia": 10, "legs": legs, "spacing": max(floor_to(sp, 25), 75.0)}
            except ValueError:
                shear_ok = False
        elif shear_ok:
            asv = legs * BAR_AREA[10]
            sp = min(0.87 * is456.stirrup_fy(fy) * asv / (0.4 * B_mm), 0.75 * d, 300.0)
            stir = {"dia": 10, "legs": legs, "spacing": max(floor_to(sp, 25), 75.0), "nominal": True}
        # --- punching at every column (cl 31.6)
        pun_ok, pun_worst = True, (0.0, 0.0, "")
        for i, col in enumerate(cols):
            Bi = float(plan.width(s_loc[i]))
            best = (0.0, 1.0)
            for Pu, q in env.punch[i]:
                tvp, tper = _punch(fck, Pu, q, float(a[i]), float(c[i]), d, float(s_loc[i]), plan.L, Bi, float(t_off[i]))
                if tvp / tper > best[0] / best[1]:
                    best = (tvp, tper)
            if best[0] > best[1]:
                pun_ok = False
            if best[0] / best[1] >= pun_worst[0] / max(pun_worst[1], 1e-9):
                pun_worst = (best[0], best[1], col.id)
        # --- transverse bands under the columns
        d_t = d - 20.0
        bands, tr_ok, tr_vok, ast_tr_max = [], True, True, 0.0
        order = list(range(len(cols)))
        for i in order:
            Bi = float(plan.width(s_loc[i]))
            w = a[i] + 1.5 * dm
            lo = max(s_loc[i] - w / 2, 0.0)
            hi_ = min(s_loc[i] + w / 2, plan.L)
            if i > 0:
                lo = max(lo, (s_loc[i - 1] + s_loc[i]) / 2)
            if i < len(cols) - 1:
                hi_ = min(hi_, (s_loc[i] + s_loc[i + 1]) / 2)
            w = hi_ - lo
            proj = max((Bi - c[i]) / 2, 0.0)
            Pu = float(env.Pu_max[i])
            Mu = Pu * proj ** 2 / (2 * Bi) * 1e6
            mlim_t = is456.mu_lim(fck, fy, w * 1000, d_t)
            if Mu > mlim_t:
                tr_ok = False
            ast_i = max(is456.ast_singly(min(Mu, 0.999 * mlim_t), fck, fy, w * 1000, d_t), 0.0012 * w * 1000 * D)
            ast_tr_max = max(ast_tr_max, ast_i)
            Vt = Pu * max(proj - dm, 0.0) / Bi * 1e3
            tvt = Vt / (w * 1000 * d_t)
            tct = is456.tau_c(100 * ast_i / (w * 1000 * d_t), fck)
            if tvt > tct:
                tr_vok = False
            bs = slab_bars(ast_i / w, 200, dias=(12, 16, 20))
            dia, sp = (bs[0], bs[1]) if bs else (20, 75.0)
            bands.append({"column": cols[i].id, "width": w, "B": Bi, "dia": dia, "spacing": sp, "ast": ast_i,
                          "count": max(int(w * 1000 // sp) + 1, 1), "Mu": Mu / 1e6, "tau_v": tvt, "tau_c": tct})
        # --- bearing at the column bases (cl 34.4)
        brg_ok = True
        a1 = plan.area
        for i, col in enumerate(cols):
            a2 = col.b * col.d
            allow = 0.45 * fck * min(math.sqrt(a1 / a2), 2.0)
            sb = float(env.Pu_max[i]) * 1e3 / (a2 * 1e6)
            if sb > allow:
                brg_ok = False
        passed = mlim_ok and shear_ok and pun_ok and tr_ok and tr_vok and brg_ok
        if passed or fixed_D:
            break
        D += 50
    d = D - cover - 20
    dm = d / 1000
    nb, db, fitb = _long_bars(ast_b, B_mm, cover)
    nt, dt_, fitt = _long_bars(ast_t, B_mm, cover)
    ast_x_long = max(nb * BAR_AREA[db], ast_b)
    checks = [
        {"ok": mlim_ok, "text": f"longitudinal flexure: sagging {env.sag:.0f} kNm (bottom {ast_b:.0f} mm2), hogging {env.hog:.0f} kNm "
                                f"(top {ast_t:.0f} mm2); limit {mlim / 1e6:.0f} kNm at d = {d:.0f} mm (cl 38.1, Annex G)"},
        {"ok": shear_ok, "text": f"one-way shear {tv:.2f} N/mm2 at d from a column face"
                                 + (f", tau_c {tcv:.2f}: stirrups {stir['dia']} mm, {stir['legs']} legs @ {stir['spacing']:.0f}"
                                    if stir and not stir.get("nominal") else f" <= tau_c {tcv:.2f} N/mm2 (cl 34.2.4.1)")
                                 + f"; tau_c,max {tcmax:.2f} (cl 40.2.3)"},
        {"ok": pun_ok, "text": f"punching, worst at {pun_worst[2]}: {pun_worst[0]:.2f} <= ks 0.25 sqrt(fck) = {pun_worst[1]:.2f} N/mm2 (cl 31.6.3.1)"},
        {"ok": tr_ok and tr_vok, "text": f"transverse band bending and shear under each column: worst Mu "
                                         f"{max(b['Mu'] for b in bands):.0f} kNm, tau_v {max(b['tau_v'] for b in bands):.2f} N/mm2 (cl 34.2.3.2, 34.2.4.1)"},
        {"ok": brg_ok, "text": "bearing at the column bases (cl 34.4)"},
    ]
    if not fitb or not fitt:
        checks.append({"ok": True, "warn": True, "text": "longitudinal bars do not fit in one layer at the size chosen: two layers needed"})
    dist = {"dia": 10, "spacing": 200.0, "count": max(int(plan.L * 1000 // 200) + 1, 1) - sum(b["count"] for b in bands)}
    dist["count"] = max(dist["count"], 2)
    bars = {"bottom": {"n": nb, "dia": db, "ast": nb * BAR_AREA[db]}, "top": {"n": nt, "dia": dt_, "ast": nt * BAR_AREA[dt_]},
            "stirrups": stir, "bands": bands, "dist": dist}
    return {"D": D, "d": d, "checks": checks, "bars": bars, "ast_long": ast_x_long, "ast_trans": ast_tr_max, "env": env}


# ------------------------------------------------------------------------------------------ strap footings
def _pad_bearing(R: float, Mt: float, inc: float, Aplan: float, Bt: float, sbc: float, seis: bool):
    """A pad of plan area Aplan and width Bt across the strap under a reaction R and a moment Mt across the strap:
    (max pressure, ok). Gravity: linear pressure with no tension; seismic: Meyerhof effective area."""
    if R <= 0:
        return 0.0, False
    e = Mt / R
    if seis:
        if 2 * e >= Bt or e > Bt / 4:
            return 0.0, False
        q = R / ((Aplan / Bt) * (Bt - 2 * e))
        return q, q <= sbc * inc
    qa = R / Aplan
    q = qa * (1 + 6 * e / Bt)
    return q, q <= sbc * inc and e <= Bt / 6


def design_strap(basis, c1: Col, c2: Col, axis: str, fixed: dict, plot, ident: str, reason: str = "") -> dict:
    """Strap footing: c1 the exterior column that cannot be centred on its pad, c2 the interior one; the strap
    runs along `axis`. Pad 1 stands flush with the plot line behind c1."""
    sbc = basis.sbc
    cols = [c1, c2]
    if axis == "x":
        s1, s2, t1, t2, a1, a2, tw1, tw2 = c1.x, c2.x, c1.y, c2.y, c1.b, c2.b, c1.d, c2.d
    else:
        s1, s2, t1, t2, a1, a2, tw1, tw2 = c1.y, c2.y, c1.x, c2.x, c1.d, c2.d, c1.b, c2.b
    sign = 1.0 if s2 > s1 else -1.0           # towards the interior column
    l = abs(s2 - s1)
    (lo, hi), (tlo, thi) = plan_limits(plot, axis)
    edge = lo if sign > 0 else hi              # the plot edge behind column 1
    if not math.isfinite(edge):
        edge = s1 - sign * (a1 / 2 + MIN_PROJ)
    ce = abs(s1 - edge)                        # column 1 centre to the plot line
    if ce < a1 / 2 - 1e-9:
        return _not_designed(cols, ident, "column 1 stands outside the plot line")
    if math.isfinite(lo if sign > 0 else hi) and ce > STRAP_MAX_OFFSET:
        return _not_designed(cols, ident, f"the exterior column is {ce:.2f} m from the plot line: a strap footing is for a column "
                             f"at the plot line (within {STRAP_MAX_OFFSET:g} m), where its pad cannot be centred")
    ma = "My" if axis == "x" else "Mx"         # moment in the plane of the strap
    mt = "Mx" if axis == "x" else "My"         # moment across it
    sc = service_cases(cols)
    fcs = factored_cases(cols)
    P1s = float((c1.D + c1.L)[2])
    P2s = float((c2.D + c2.L)[2])
    max_pad = 3.0

    def pad1_geometry(P1a, P1t):
        t0 = min(max(t1 - P1t / 2, tlo), thi - P1t) if math.isfinite(tlo) else t1 - P1t / 2
        return t0, abs((t0 + P1t / 2) - t1)    # start across, eccentricity of the pad centre from the column

    def solve(case, e):
        """Reactions of one case with the column moments in the worst sense: (R1 high, R2 high, R1, R2 central)."""
        P1, P2 = float(case["P"][0]), float(case["P"][1])
        r1 = P1 * l / (l - e)
        extra = (float(case[ma][0]) + float(case[ma][1])) / (l - e)
        return r1 + extra, (P1 + P2) - (r1 - extra), r1, P1 + P2 - r1

    # ---- pad 1: the smallest length along the strap whose plan is at most STRAP_ASPECT times as long as it is wide
    P1a = ceil_to(max(2 * ce + 0.2, ce + a1 / 2 + MIN_PROJ), 0.1)
    unsized = False
    P1t = P1a
    for _ in range(40):
        e = P1a / 2 - ce
        if e >= 0.5 * l:
            unsized = True
            break
        P1t = max(ceil_to(SELF_WEIGHT * (P1s * l / (l - e)) / sbc / P1a, 0.1), tw1 + 2 * MIN_PROJ)
        if P1t <= STRAP_ASPECT * P1a + 1e-9 or P1a >= max_pad:
            break
        P1a = round(P1a + 0.1, 2)
    e = P1a / 2 - ce
    R2 = P1s + P2s - P1s * l / (l - e)
    if R2 <= 0:
        return _not_designed(cols, ident, "the interior column cannot balance the exterior one (R2 <= 0): combine them instead")
    # ---- pad 2 (interior), a pad under R2
    def pad2_size(R2_):
        A2 = SELF_WEIGHT * max(R2_, 1e-6) / sbc
        return (max(ceil_to(math.sqrt(A2) + (a2 - tw2) / 2, 0.1), a2 + 2 * MIN_PROJ),
                max(ceil_to(math.sqrt(A2) - (a2 - tw2) / 2, 0.1), tw2 + 2 * MIN_PROJ))
    P2a, P2t = pad2_size(R2)

    def bearing_pass(P1a, P1t, P2a, P2t):
        e = P1a / 2 - ce
        _, et0 = pad1_geometry(P1a, P1t)
        worst, ok, uplift = 0.0, True, False
        if e >= 0.9 * l:
            return 9.99, False, False
        for case in sc:
            r1hi, r2hi, r1c, r2c = solve(case, e)
            if case["seis"] and (r1c <= 0 or r2c <= 0):
                uplift = True
                continue
            q1, ok1 = _pad_bearing(r1hi * SELF_WEIGHT, float(case[mt][0]) + r1hi * et0, case["inc"], P1a * P1t, P1t, sbc, case["seis"])
            q2, ok2 = _pad_bearing(max(r2hi, 1e-9) * SELF_WEIGHT, float(case[mt][1]), case["inc"], P2a * P2t, P2t, sbc, case["seis"])
            worst = max(worst, q1 / (sbc * case["inc"]), q2 / (sbc * case["inc"]))
            ok = ok and ok1 and ok2
        return worst, ok, uplift

    for it in range(120):
        worst, ok, uplift = bearing_pass(P1a, P1t, P2a, P2t)
        if ok or uplift:
            break
        if it % 2 == 0 and P1t + 0.1 <= max_pad + 1e-9:
            P1t = round(P1t + 0.1, 2)
        elif P1a + 0.1 <= max_pad + 1e-9 and P1a / 2 - ce + 0.05 < 0.5 * l:
            P1a = round(P1a + 0.1, 2)
        elif P2a + 0.1 <= max_pad + 1e-9 and P2t + 0.1 <= max_pad + 1e-9:
            P2a, P2t = round(P2a + 0.1, 2), round(P2t + 0.1, 2)
        else:
            unsized = True
            break
        e = P1a / 2 - ce
        P2a, P2t = (max(u, v) for u, v in zip((P2a, P2t), pad2_size(P1s + P2s - P1s * l / (l - e))))
    worst, ok, uplift = bearing_pass(P1a, P1t, P2a, P2t)
    if not ok and not uplift:
        unsized = True
    e = P1a / 2 - ce
    R1 = P1s * l / (l - e)
    R2 = P1s + P2s - R1

    # ---- plan polygons
    t0, et0 = pad1_geometry(P1a, P1t)
    pad1_s = (edge, edge + sign * P1a)
    pad1_t = (t0, t0 + P1t)
    pad2_s = (s2 - P2a / 2, s2 + P2a / 2)
    pad2_t = (t2 - P2t / 2, t2 + P2t / 2)

    def rect(ss, tt):
        sa, sb_ = sorted(ss)
        ta, tb = sorted(tt)
        return rect_poly(sa, ta, sb_, tb) if axis == "x" else rect_poly(ta, sa, tb, sb_)

    poly1 = [[round(x, 4), round(y, 4)] for x, y in rect(pad1_s, pad1_t)]
    poly2 = [[round(x, 4), round(y, 4)] for x, y in rect(pad2_s, pad2_t)]
    gap = (min(pad2_s) - max(pad1_s)) if sign > 0 else (min(pad1_s) - max(pad2_s))

    # ---- sections: pads, strap
    strap_b = fixed.get("strap_b", max(STRAP_B_MIN, ceil_to(max(min(tw1, tw2), STRAP_B_MIN), 0.05)))
    strap_D0 = fixed.get("strap_D", ceil_to(l * 1000 / STRAP_D_RATIO, 50))
    D0 = fixed.get("D", float(basis.footing_thickness_min * 1000))
    res = _strap_sections(basis, c2, axis, l, e, P1a, P1t, P2a, P2t, strap_b, strap_D0, D0, fixed, fcs)
    D, strap_D = res["D"], res["strap_D"]

    A1_, A2_ = P1a * P1t, P2a * P2t
    p1 = (sum(p[0] for p in poly1) / 4, sum(p[1] for p in poly1) / 4)
    p2 = (sum(p[0] for p in poly2) / 4, sum(p[1] for p in poly2) / 4)
    cx = (p1[0] * A1_ + p2[0] * A2_) / (A1_ + A2_)
    cy = (p1[1] * A1_ + p2[1] * A2_) / (A1_ + A2_)
    bb = bbox([poly1, poly2])
    strap = {"x1": c1.x, "y1": c1.y, "x2": c2.x, "y2": c2.y, "b": strap_b, "D": strap_D}
    q1 = SELF_WEIGHT * R1 / A1_
    q2 = SELF_WEIGHT * R2 / A2_
    checks = [
        {"ok": ok and not uplift, "text": f"max soil pressure {worst * 100:.0f} % of allowable (SBC {sbc:.0f} kN/m2; seismic +25 % on effective area); "
                                          f"pad 1 {P1a:.2f} x {P1t:.2f} m flush with the plot line, pad 2 {P2a:.2f} x {P2t:.2f} m"},
        {"ok": True, "text": f"strap statics under DL+LL: e = {e:.2f} m, l = {l:.2f} m, R1 = P1 l / (l - e) = {R1:.0f} kN, "
                             f"R2 = P1 + P2 - R1 = {R2:.0f} kN (P1 = {P1s:.0f}, P2 = {P2s:.0f} kN); soil pressure {q1:.0f} and {q2:.0f} kN/m2"},
    ]
    checks += res["checks"]
    checks.append({"ok": True, "warn": True, "text": "IS 456 has no clause for strap footings: the pads follow cl 34 and the strap, a beam "
                   "that does not bear on the soil, cl 22-26 and 40; keep compressible fill under the strap"})
    if gap < STRAP_MIN_CLEAR - 1e-9:
        checks.append({"ok": False, "text": f"the pads leave {gap * 1000:.0f} mm between them, under {STRAP_MIN_CLEAR * 1000:.0f} mm: combine the columns instead"})
    if uplift:
        checks.append({"ok": False, "text": "uplift (tension) under one pad in a seismic combination (DL - E): ties or a heavier footing are required"})
    if unsized:
        checks.append({"ok": False, "text": f"bearing not met within {max_pad:.1f} m pads: a combined footing, raft or piles are required"})
    crosses = False
    if plot is not None:
        crosses = bb[0] < plot.x0 - 1e-9 or bb[2] > plot.x1 + 1e-9 or bb[1] < plot.y0 - 1e-9 or bb[3] > plot.y1 + 1e-9
        if crosses:
            checks.append({"ok": False, "text": "a pad crosses the plot line"})
    status = "ok" if all(ch["ok"] or ch.get("warn") for ch in checks) else "fail"
    if uplift or unsized:
        status = "combine"
    uniform = abs(q1 - q2) <= 0.02 * max(q1, q2)
    bars = res["bars"]
    rec = {
        "id": ident, "column": c1.id, "columns": [c1.id, c2.id], "type": "fdn.strap",
        "x": cx, "y": cy, "Bx": bb[2] - bb[0], "By": bb[3] - bb[1], "D": D, "P_service": P1s + P2s,
        "Pu": max(float(f["P"].sum()) for f in fcs), "qu": res["qu"],
        "ast_x": res["ast_pad"] if axis == "y" else res["ast_strap"], "ast_y": res["ast_strap"] if axis == "y" else res["ast_pad"],
        "bars_x": bars["strap_text"] if axis == "x" else bars["pad_text"], "bars_y": bars["pad_text"] if axis == "x" else bars["strap_text"],
        "bars": {"x": None, "y": None, "detail": bars},
        "checks": checks, "status": status, "combined_with": [], "uplift": bool(uplift), "unsized": bool(unsized),
        "outlines": [poly1, poly2], "strap": strap,
        "pressure": {"q_max": max(q1, q2), "q_min": min(q1, q2), "uniform": bool(uniform), "combo": "DL+LL"},
        "reactions": {"R1": R1, "R2": R2, "e": e, "l": l, "P1": P1s, "P2": P2s, "columns": [c1.id, c2.id], "eccentricity_across": et0},
        "detail": {"axis": axis, "pad1": [P1a, P1t], "pad2": [P2a, P2t], "gap": gap, "bars": bars, "strap_b": strap_b,
                   "strap_D": strap_D, "Mu_strap": res["Mu"], "Vu_strap": res["Vu"]},
        "quantities": _quantities([poly1, poly2], D, strap, gap),
        "reason": reason, "kind": "strap",
    }
    return rec


def _strap_sections(basis, c2, axis, l, e, P1a, P1t, P2a, P2t, strap_b, strap_D0, D0, fixed, fcs):
    """Pads and strap beam: factored reactions of every case, the pads' depth loop, then the strap."""
    fck, fy, cover = basis.fck_footing, basis.fy, basis.cover_footing
    fixed_D, fixed_sD = "D" in fixed, "strap_D" in fixed
    ma = "My" if axis == "x" else "Mx"
    cases = []
    for fc in fcs:
        P1u, P2u = float(fc["P"][0]), float(fc["P"][1])
        if P1u <= 0 or P1u + P2u <= 0:
            continue
        M1, M2 = float(fc[ma][0]), float(fc[ma][1])
        r1hi = (P1u * l + M1 + M2) / (l - e)
        r1lo = (P1u * l - M1 - M2) / (l - e)
        cases.append({"P1": P1u, "P2": P2u, "R1": r1hi, "R2": max(P1u + P2u - r1lo, 0.0), "M1": M1})
    if not cases:
        cases = [{"P1": 1.0, "P2": 1.0, "R1": 1.0, "R2": 1.0, "M1": 0.0}]
    qu1 = max(c["R1"] / (P1a * P1t) for c in cases)
    qu2 = max(c["R2"] / (P2a * P2t) for c in cases)
    Mu_strap = max(c["P1"] * e + c["M1"] for c in cases)        # hogging at the pad 1 centroid
    Vu_strap = max(c["R1"] - c["P1"] for c in cases)
    R2u = max(c["R2"] for c in cases)
    D = D0
    for _ in range(1 if fixed_D else 60):
        d = D - cover - 12
        dm = d / 1000
        # pad 1: a one-way strip cantilevering from the strap faces, per metre along the strap
        proj1 = max((P1t - strap_b) / 2, 0.0)
        Mp1 = qu1 * proj1 ** 2 / 2 * 1e6
        mlim1 = is456.mu_lim(fck, fy, 1000.0, d)
        ast1 = max(is456.ast_singly(min(Mp1, 0.999 * mlim1), fck, fy, 1000.0, d), 0.0012 * 1000 * D)
        tv1 = qu1 * max(proj1 - dm, 0.0) * 1e3 / (1000 * d)
        tc1 = is456.tau_c(100 * ast1 / (1000 * d), fck)
        # pad 2: a pad under R2, bending both ways, one-way shear, punching
        along, across = (c2.b, c2.d) if axis == "x" else (c2.d, c2.b)
        ax2, ay2 = max((P2a - along) / 2, 0.0), max((P2t - across) / 2, 0.0)
        mu2a, mu2t = qu2 * P2t * ax2 ** 2 / 2 * 1e6, qu2 * P2a * ay2 ** 2 / 2 * 1e6
        mlim2a, mlim2t = is456.mu_lim(fck, fy, P2t * 1000, d), is456.mu_lim(fck, fy, P2a * 1000, d - 12)
        ast2a = max(is456.ast_singly(min(mu2a, 0.999 * mlim2a), fck, fy, P2t * 1000, d), 0.0012 * P2t * 1000 * D)
        ast2t = max(is456.ast_singly(min(mu2t, 0.999 * mlim2t), fck, fy, P2a * 1000, d - 12), 0.0012 * P2a * 1000 * D)
        tv2a = qu2 * P2t * max(ax2 - dm, 0) * 1e3 / (P2t * 1000 * d)
        tv2t = qu2 * P2a * max(ay2 - dm, 0) * 1e3 / (P2a * 1000 * (d - 12))
        tc2a = is456.tau_c(100 * ast2a / (P2t * 1000 * d), fck)
        tc2t = is456.tau_c(100 * ast2t / (P2a * 1000 * (d - 12)), fck)
        b0 = 2 * ((along + dm) + (across + dm)) * 1000
        tp = (R2u - qu2 * (along + dm) * (across + dm)) * 1e3 / (b0 * d)
        tpc = is456.punching_shear_strength(fck, along * 1000, across * 1000)
        ok_pads = (Mp1 <= mlim1 and tv1 <= tc1 and mu2a <= mlim2a and mu2t <= mlim2t and tv2a <= tc2a
                   and tv2t <= tc2t and tp <= tpc)
        if ok_pads or fixed_D:
            break
        D += 50
    # the strap: top steel for the hogging moment, links for the shear; as deep as the footing at least
    sD = max(strap_D0, D)
    bm = strap_b * 1000
    for _ in range(1 if fixed_sD else 40):
        ds = sD - cover - 20
        mlim_s = is456.mu_lim(fck, fy, bm, ds)
        if Mu_strap * 1e6 <= mlim_s and Vu_strap * 1e3 / (bm * ds) <= is456.tau_c_max(fck):
            break
        sD += 50
    ds = sD - cover - 20
    mlim_s = is456.mu_lim(fck, fy, bm, ds)
    mu = Mu_strap * 1e6
    flex_ok = mu <= mlim_s
    ast_t = max(is456.ast_singly(min(mu, 0.999 * mlim_s), fck, fy, bm, ds), is456.ast_min_beam(fy, bm, ds))
    ast_b = is456.ast_min_beam(fy, bm, ds)
    tv = Vu_strap * 1e3 / (bm * ds)
    pt = 100 * min(ast_t, ast_b) / (bm * ds)
    tcmax = is456.tau_c_max(fck)
    shear_ok = tv <= tcmax
    stir = None
    if shear_ok:
        try:
            sp, _ = is456.stirrup_spacing(Vu_strap * 1e3, fck, fy, bm, ds, pt, 2 * BAR_AREA[10])
            stir = {"dia": 10, "legs": 2, "spacing": max(floor_to(sp, 25), 75.0)}
        except ValueError:
            shear_ok = False
    nt, dt_, fit_t = _long_bars(ast_t, bm, cover)
    nb, db, fit_b = _long_bars(ast_b, bm, cover)
    bs1 = slab_bars(ast1, 200, dias=(10, 12, 16, 20))
    bs2a = slab_bars(ast2a / P2t, 200, dias=(10, 12, 16))
    bs2t = slab_bars(ast2t / P2a, 200, dias=(10, 12, 16))
    pad_text = (f"pad 1 {bs1[0]} @ {bs1[1]:.0f} across the strap" if bs1 else "pad 1 -") + \
               (f"; pad 2 {bs2a[0]} @ {bs2a[1]:.0f} along, {bs2t[0]} @ {bs2t[1]:.0f} across" if bs2a and bs2t else "; pad 2 -")
    strap_text = f"{nt}-{dt_} top, {nb}-{db} bot" + (f", links {stir['dia']} @ {stir['spacing']:.0f}" if stir else "")
    checks = [
        {"ok": Mp1 <= mlim1 and tv1 <= tc1, "text": f"exterior pad as a one-way strip cantilevering {proj1:.2f} m from the strap: Mu {Mp1 / 1e6:.0f} kNm/m "
                                                    f"(Ast {ast1:.0f} mm2/m), shear {tv1:.2f} <= tau_c {tc1:.2f} N/mm2; column 1 bears on the strap and the pad "
                                                    "together (cl 34.2.3.2, 34.2.4.1)"},
        {"ok": mu2a <= mlim2a and mu2t <= mlim2t and tv2a <= tc2a and tv2t <= tc2t,
         "text": f"interior pad under R2: bending {max(mu2a, mu2t) / 1e6:.0f} kNm, one-way shear {max(tv2a, tv2t):.2f} <= "
                 f"tau_c {min(tc2a, tc2t):.2f} N/mm2 (cl 34.2.3.2, 34.2.4.1)"},
        {"ok": tp <= tpc, "text": f"interior pad punching {tp:.2f} <= ks 0.25 sqrt(fck) = {tpc:.2f} N/mm2 (cl 31.6.3.1)"},
        {"ok": flex_ok, "text": f"strap {strap_b * 1000:.0f} x {sD:.0f}: hogging Mu = P1 e + M1 = {Mu_strap:.0f} kNm, Ast top {ast_t:.0f} mm2 "
                                f"(limit {mlim_s / 1e6:.0f} kNm); free body of the strap from column 1 to column 2 (cl 22, 23, 38.1)"},
        {"ok": shear_ok, "text": f"strap shear V = R1 - P1 = {Vu_strap:.0f} kN, tau_v {tv:.2f} N/mm2"
                                 + (f", links {stir['dia']} mm @ {stir['spacing']:.0f}" if stir else "") + f" (tau_c,max {tcmax:.2f}, cl 40.2.3, 40.4)"},
    ]
    if not (fit_t and fit_b):
        checks.append({"ok": True, "warn": True, "text": "strap bars do not fit in one layer: two layers needed"})
    bars = {"strap_text": strap_text, "pad_text": pad_text,
            "strap": {"b": strap_b, "D": sD, "top": {"n": nt, "dia": dt_}, "bottom": {"n": nb, "dia": db}, "links": stir},
            "pad1": {"across": {"dia": bs1[0], "spacing": bs1[1]} if bs1 else None, "distribution": {"dia": 10, "spacing": 200.0}},
            "pad2": {"along": {"dia": bs2a[0], "spacing": bs2a[1]} if bs2a else None, "across": {"dia": bs2t[0], "spacing": bs2t[1]} if bs2t else None}}
    return {"D": D, "strap_D": sD, "checks": checks, "bars": bars, "ast_pad": max(ast2a, ast2t), "ast_strap": ast_t,
            "qu": max(qu1, qu2), "Mu": Mu_strap, "Vu": Vu_strap}
