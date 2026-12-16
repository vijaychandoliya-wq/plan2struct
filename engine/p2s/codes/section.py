"""IS 456:2000 strain-compatibility kernel for polygonal reinforced-concrete sections.

Axial load and biaxial bending capacity of any simple polygon (holes allowed) with point
bars: rectangles, circles (as n-gons), L and T shapes, hollow sections.  Units are N, mm,
N.mm like ``codes/is456.py``; compression is positive.  Pure Python + numpy, no scipy.

Clauses: cl 38.1 (parabola-rectangle block, peak 0.446 fck = ``is456.FCD_FACTOR * fck``,
eps_c2 = 0.002, eps_cu = 0.0035), cl 39.1 (the six strain fields, pivot at 3/7 of the
depth), Fig 23A (``is456.steel_stress``: fy <= 250 elastic-plastic, otherwise the
multilinear HYSD curve), cl 39.3 / 39.6 (``puz``).

Conventions
-----------
* Coordinates are absolute (x right, y up).  The kernel works about the gross-polygon
  centroid (outer minus holes; the bars are not counted in the centroid), and every
  moment is about the axes through that centroid.
* ``angle`` (radians, counter-clockwise from +x) is the outward normal of the compressed
  side: ``angle = 0`` puts the compressed fibre at +x (bending about the Y axis),
  ``angle = pi/2`` at +y (bending about the X axis).  The neutral axis is perpendicular to
  that direction.  ``angle`` and ``angle + pi`` mirror the compression and tension sides.
* ``Mx = sum(F y)`` and ``My = sum(F x)`` with F positive in compression.  So an axial
  load N (compression positive) acting at (ex, ey) from the centroid gives Mx = N ey,
  My = N ex: the same sign convention for load and capacity, and a load on the compressed
  side of the centroid is a positive moment of the capacity at that ``angle``.

Strain field (cl 39.1)
----------------------
Depth d is measured from the most compressed fibre along the neutral-axis normal and D is
the extent of the polygon along that normal.  The strain is eps(d) = eps_top - kappa d.
One parameter ``tau`` in (0, 2] sweeps the six fields in order of increasing axial load:

* tau <= 1: neutral-axis depth xu = tau D <= D, eps_top = 0.0035 (fields 1 to 4, up to
  the case of the neutral axis at the tension face).
* tau > 1: xu > D.  With e = 0.002 (tau - 1) the strain at the least compressed face and
  eps_top = 0.0035 - 0.75 e (cl 39.1(b)).  At depth 3D/7 the strain is then
  (4/7)(0.0035 - 0.75 e) + (3/7) e = 0.002, whatever e is: that is the pivot of the
  six-fields diagram.  e = 0.002 (tau = 2) is the uniform strain 0.002 (xu -> infinity).
  This is the same plane as eps = 0.002 (xu - d)/(xu - 3D/7).

Equilibrium
-----------
``N(tau)`` rises monotonically with tau, except in the last few per cent of the family
(tau > 1.9) for sections with bars in the top 3/7 of the depth, such as L and T shapes: there
the bars' strain falls from 0.0035 to 0.002 along the rising part of Fig 23A while the
concrete block is already on its plateau, so N peaks up to 2e-4 of the axial range above
N(tau = 2) (measured, tests/test_section.py).  Brent's method needs only a sign change, so
the solve is unaffected; ``n_range`` ends at N(tau = 2), the squash value of the family.  Bars
carry ``steel_stress(eps) - concrete_stress(eps)``: the concrete they displace is removed,
exactly as ``is456.interaction_curve`` does (checked against it in the tests).  Loads
outside [N(tau -> 0), N(tau = 2)] (that is about -0.87 fy Ast to the uniform-0.002
strength: 0.2-1.4 % above the cl 39.6 Puz for fy 415, 0.6-0.7 % below it for fy 500 on the
test sections) have no strain-compatible capacity and ``capacity`` returns (0, 0); ``utilisation`` returns 9.99.

Concrete integration (how to port to Rust)
------------------------------------------
For a polygon (outer ring counter-clockwise, holes clockwise) and a plane that varies only
along s = p . (cos a, sin a), with v = p . (-sin a, cos a) across it, Green's theorem gives
for any f(s):   int f(s) v^j dA = -(1/(j+1)) * sum over edges of int f(s) v^(j+1) ds.
Along an edge v is linear in s, so the line integral is a one-dimensional integral of
sigma(s) times a polynomial of degree <= 2 in s.  sigma is piecewise polynomial (zero for
eps <= 0, parabola up to eps = 0.002, then constant), so each edge is clipped to the two
strain zones and integrated by 3-point Gauss-Legendre, exact to degree 5 (the integrand is
degree 4).  There is no meshing and no width function to build: concave outlines and holes
come out of the signed edge sum (the tests check it against an independent width-function
quadrature to 1e-6).  Per plane the loop is:

    s_na, s_c2 = s_max - eps_top/kappa, s_max - (eps_top - 0.002)/kappa     # eps = 0, eps = 0.002
    for each edge (s0, v0) -> (s1, v1) of every ring, skipping s1 == s0:
        slope, sign = (v1 - v0)/(s1 - s0), sign(s1 - s0)
        for (a, b) in [clip(lo, s_na, s_c2) .. clip(hi, s_na, s_c2)], [max(lo, s_c2) .. max(hi, s_c2)]:
            for (x, w) in 3-point Gauss on [a, b]:                           # lo, hi = sorted s0, s1
                v = v0 + slope (x - s0);  sg = fcd (2 r - r^2), r = clip(eps(x)/0.002, 0, 1)
                N -= sign w sg v;  Ms -= sign w sg x v;  Mv -= sign w sg v^2/2
    Mx = sin(a) Ms + cos(a) Mv + sum F_bar y;   My = cos(a) Ms - sin(a) Mv + sum F_bar x

A Rust port is that loop (``_Rot`` holds the per-angle edge data, ``RcSection._eval`` is the
body); numpy only runs it over all edges at once.  The root find is Brent's method (``_brent``,
the textbook zbrent), also a few lines of scalar code.

Solver, tables
--------------
``capacity`` brackets tau in [1e-6, 2] and runs Brent's method on N(tau) - n (about ten
plane evaluations, 0.3-0.4 ms for a 180-gon with 12 bars).  ``surface`` sweeps 120 planes per
direction and resamples onto 160 cosine-spaced N levels, so a whole N-Mx-My table costs ~0.4 s
instead of thousands of solves.  ``utilisation`` uses a tabulated radial function of that
surface: at each N level the capacity contour is cut by 180 rays at uniform moment-plane
angles, the distance between two rays is the chord of the two boundary points (inverse radius
interpolated with the sine rule) and between two N levels the radius is interpolated linearly.
For a convex capacity body every one of those steps lies inside the true body, so the fast path
would never report less than ``utilisation(..., exact=True)``.  The L and T bodies are slightly
non-convex, so the radius also carries a safety factor ``TABLE_SAFETY`` = 0.995.  Measured over
1080 random loads on the 9 test sections (3-97 % of the axial range, 30-130 % of capacity):
table / exact utilisation lies in [1.003, 1.035], mean 1.007, i.e. conservative by 0.3-3.5 %.
Within the last N level at either end of the range an unsymmetric section can read 9.99 where
capacity exists (the origin leaves the contour there).  ``exact=True`` has no such error
(a point on the contour reads 1.000000) but costs ~70 ms.

Approximations: ``circle_polygon`` is an inscribed n-gon (area short by 2 pi^2 / (3 n^2)
of the circle: 0.0203 % at n = 180; Ixx short by twice that, 0.0406 %; the extreme-fibre depth
is short by at most R (1 - cos(pi/n)) = 1.5e-4 R); ``PolyProps.j`` is the Saint-Venant
estimate A^4 / (40 Ip), not an exact torsion constant.
"""
from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import dataclass, field
from typing import Sequence

import numpy as np

from . import is456
from .is456 import FCD_FACTOR, steel_stress

EPS_C2 = 0.002           # cl 38.1: strain at the end of the parabola
EPS_CU = 0.0035          # cl 38.1: ultimate concrete strain
OUT_OF_RANGE = 9.99      # utilisation reported when the load has no strain-compatible capacity
TABLE_SAFETY = 0.995     # radius factor of the utilisation table (covers the slightly non-convex L and T bodies)

_BIG = 1.0e12            # mm; stands for "infinitely deep" zone limits when kappa = 0
_TAU_LO = 1.0e-6         # smallest tau used: xu = 1e-6 D (the section is in pure tension)
_GL_X = np.array([-math.sqrt(0.6), 0.0, math.sqrt(0.6)])   # Gauss-Legendre 3-point
_GL_W = np.array([5.0 / 9.0, 8.0 / 9.0, 5.0 / 9.0])


# ---------------------------------------------------------------- geometry

def _ring(pts, ccw: bool) -> np.ndarray:
    a = np.asarray(pts, dtype=float).reshape(-1, 2)
    if len(a) > 1 and np.allclose(a[0], a[-1]):
        a = a[:-1]                                  # drop an explicit closing vertex
    if len(a) < 3:
        raise ValueError("a polygon ring needs at least 3 vertices")
    x, y = a[:, 0], a[:, 1]
    area2 = float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))
    if area2 == 0.0:
        raise ValueError("degenerate polygon ring (zero area)")
    if (area2 > 0) != ccw:
        a = a[::-1]
    return np.ascontiguousarray(a)


@dataclass(frozen=True, eq=False)
class Polygon:
    """Simple polygon with optional holes. Rings are normalised: outer counter-clockwise,
    holes clockwise, no repeated closing vertex. Hole rings must lie inside ``outer`` and
    not overlap (not checked)."""
    outer: np.ndarray
    holes: tuple = ()

    def __post_init__(self):
        object.__setattr__(self, "outer", _ring(self.outer, True))
        object.__setattr__(self, "holes", tuple(_ring(h, False) for h in self.holes))

    def rings(self):
        return (self.outer, *self.holes)


@dataclass(frozen=True)
class Bar:
    """Point bar at absolute (x, y), cross-section area in mm^2."""
    x: float
    y: float
    area: float


@dataclass(frozen=True)
class PolyProps:
    """Gross section properties of a polygon (outer minus holes), mm units.

    ixx = int y^2 dA, iyy = int x^2 dA, ixy = int x y dA about the centroid (cx, cy).
    theta_p: angle from +x to the principal axis about which the second moment is largest,
    in (-pi/2, pi/2].  j: Saint-Venant estimate A^4 / (40 Ip), Ip = ixx + iyy; it is exact
    to ~1 % for a circle and ~7 % high for a square, and meaningless for thin or hollow
    sections (use the thin-walled formulas there)."""
    area: float
    cx: float
    cy: float
    ixx: float
    iyy: float
    ixy: float
    theta_p: float
    j: float


def polygon_properties(poly: Polygon) -> PolyProps:
    a = i_xx = i_yy = i_xy = sx = sy = 0.0
    for ring in poly.rings():
        x0, y0 = ring[:, 0], ring[:, 1]
        x1, y1 = np.roll(x0, -1), np.roll(y0, -1)
        cr = x0 * y1 - x1 * y0
        a += float(cr.sum()) / 2.0
        sx += float(((x0 + x1) * cr).sum()) / 6.0              # int x dA
        sy += float(((y0 + y1) * cr).sum()) / 6.0              # int y dA
        i_xx += float(((y0 * y0 + y0 * y1 + y1 * y1) * cr).sum()) / 12.0
        i_yy += float(((x0 * x0 + x0 * x1 + x1 * x1) * cr).sum()) / 12.0
        i_xy += float(((x0 * y1 + 2 * x0 * y0 + 2 * x1 * y1 + x1 * y0) * cr).sum()) / 24.0
    cx, cy = sx / a, sy / a
    ixx, iyy, ixy = i_xx - a * cy * cy, i_yy - a * cx * cx, i_xy - a * cx * cy
    theta = 0.5 * math.atan2(-2.0 * ixy, ixx - iyy) + 0.0       # + 0.0: no negative zero
    if theta <= -math.pi / 2 + 1e-15:
        theta = math.pi / 2                            # keep the range (-pi/2, pi/2]
    ip = ixx + iyy
    return PolyProps(a, cx, cy, ixx, iyy, ixy, theta, a ** 4 / (40.0 * ip))


def rect_polygon(b: float, d: float) -> Polygon:
    """b x d rectangle centred on the origin (b along x, d along y)."""
    return Polygon(np.array([[-b / 2, -d / 2], [b / 2, -d / 2], [b / 2, d / 2], [-b / 2, d / 2]]))


def circle_polygon(D: float, n: int = 180) -> Polygon:
    """Regular n-gon inscribed in a circle of diameter D, centred on the origin, vertices at
    angles 2 pi i / n (a vertex on +x; n divisible by 4 keeps both axes symmetric).

    Inscribed, so every property is short of the circle's: area by 1 - sin(2 pi/n)/(2 pi/n) =
    2 pi^2/(3 n^2) (n = 180: 2.03e-4; n = 360: 5.1e-5), Ixx = Iyy by twice that (n = 180: 4.06e-4,
    0.999594 of pi D^4/64) and the depth along any direction by at most 1 - cos(pi/n) (n = 180:
    1.5e-4 of R). Capacities follow (measured against the oracle on 720-gons, 3 circles x 108
    points): n = 180 is within 0.06 % where M >= 20 % of the section's peak moment and within
    0.35 % at the highest axial loads, where M is 10-20 % of the peak and N is near the squash
    load, so the small area deficit moves the equilibrium plane."""
    t = 2.0 * math.pi * np.arange(n) / n
    r = D / 2.0
    return Polygon(np.column_stack([r * np.cos(t), r * np.sin(t)]))


def ring_bars(D: float, cover_to_bar_centre: float, n: int, dia: float, phase: float = 0.0) -> list[Bar]:
    """n bars equally spaced on a circle of radius D/2 - cover_to_bar_centre, the first at
    angle ``phase`` (radians) from +x. ``dia`` fixes the bar area (pi dia^2 / 4)."""
    r = D / 2.0 - cover_to_bar_centre
    area = math.pi * dia * dia / 4.0
    return [Bar(r * math.cos(phase + 2 * math.pi * i / n), r * math.sin(phase + 2 * math.pi * i / n), area)
            for i in range(n)]


def rect_bars(b: float, d: float, cover: float, n: int, dia: float, kx: int, ky: int) -> list[Bar]:
    """Bars of ``design.columns.bar_xy`` (same order, same positions): the two faces parallel
    to X first (y = -yb then +yb, kx + 2 bars each), then the two faces parallel to Y without
    their corner bars (x = -xb then +xb, ky bars each). ``cover`` is the clear cover to the
    longitudinal bar, so the bar centres sit cover + dia/2 inside the faces. ``n`` is only
    for signature parity with bar_xy; the count is 4 + 2 (kx + ky)."""
    xb = b / 2 - cover - dia / 2
    yb = d / 2 - cover - dia / 2
    area = math.pi * dia * dia / 4.0
    out = [Bar(float(x), float(y), area) for y in (-yb, yb) for x in np.linspace(-xb, xb, kx + 2)]
    out += [Bar(float(x), float(y), area) for x in (-xb, xb) for y in np.linspace(-yb, yb, ky + 2)[1:-1]]
    return out


def l_polygon(b: float, d: float, tx: float, ty: float) -> Polygon:
    """L section with its outer corner at the origin: leg 1 along +x of length b and thickness
    ty (in y), leg 2 along +y of length d and thickness tx (in x). The re-entrant corner is
    at (tx, ty)."""
    if not (0 < tx < b and 0 < ty < d):
        raise ValueError("l_polygon: thicknesses must be smaller than the legs")
    return Polygon(np.array([[0, 0], [b, 0], [b, ty], [tx, ty], [tx, d], [0, d]], dtype=float))


def t_polygon(bf: float, tf: float, tw: float, d: float) -> Polygon:
    """T section, overall depth d, flange bf x tf at the top (y from d - tf to d), stem tw wide
    below it; symmetric about x = 0 with the stem bottom on y = 0."""
    if not (0 < tw < bf and 0 < tf < d):
        raise ValueError("t_polygon: need tw < bf and tf < d")
    return Polygon(np.array([[-tw / 2, 0], [tw / 2, 0], [tw / 2, d - tf], [bf / 2, d - tf], [bf / 2, d],
                             [-bf / 2, d], [-bf / 2, d - tf], [-tw / 2, d - tf]], dtype=float))


def _inside(ring: np.ndarray, x: float, y: float) -> bool:
    x0, y0 = ring[:, 0], ring[:, 1]
    x1, y1 = np.roll(x0, -1), np.roll(y0, -1)
    hit = ((y0 > y) != (y1 > y)) & (x < (x1 - x0) * (y - y0) / np.where(y1 == y0, 1.0, y1 - y0) + x0)
    return bool(hit.sum() % 2)


# ---------------------------------------------------------------- the section

class _Rot:
    """Edge data of the outline in the frame (s, v) of one compression direction."""
    __slots__ = ("c", "s", "s0", "v0", "lo", "hi", "sign", "slope", "s_max", "depth", "bar_s")

    def __init__(self, sec: "RcSection", angle: float):
        c, s = math.cos(angle), math.sin(angle)
        self.c, self.s = c, s
        ex0, ey0, ex1, ey1 = sec._edges
        self.s0 = ex0 * c + ey0 * s
        self.v0 = -ex0 * s + ey0 * c
        s1 = ex1 * c + ey1 * s
        v1 = -ex1 * s + ey1 * c
        ds = s1 - self.s0
        self.lo = np.minimum(self.s0, s1)
        self.hi = np.maximum(self.s0, s1)
        self.sign = np.sign(ds)
        self.slope = np.where(ds == 0.0, 0.0, (v1 - self.v0) / np.where(ds == 0.0, 1.0, ds))
        sv = sec._outer_s(c, s)
        self.s_max = float(sv.max())
        self.depth = float(sv.max() - sv.min())
        self.bar_s = sec._bar_x * c + sec._bar_y * s


@dataclass(frozen=True)
class Solution:
    """Ultimate state found by ``RcSection.solve``: tau (plane parameter), n (the equilibrated axial
    force N(tau), N), mx/my (N.mm), depth (extent of the outline along the compression normal, mm),
    xu (neutral-axis depth from the compressed face, mm; inf at tau = 2), eps_top (strain at the
    compressed face) and kappa (strain gradient per mm: eps(d) = eps_top - kappa d)."""
    tau: float
    n: float
    mx: float
    my: float
    depth: float
    xu: float
    eps_top: float
    kappa: float


@dataclass(frozen=True, eq=False)
class RcSection:
    """Polygon of concrete with point bars. fck, fy in N/mm^2; areas in mm^2.

    Treat as immutable: the edge arrays and the tabulated surface are cached on first use."""
    concrete: Polygon
    bars: Sequence[Bar]
    fck: float
    fy: float
    _cache: dict = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self):
        props = polygon_properties(self.concrete)
        object.__setattr__(self, "bars", tuple(self.bars))
        cx, cy = props.cx, props.cy
        x0, y0, x1, y1 = [], [], [], []
        for ring in self.concrete.rings():
            r = ring - (cx, cy)
            nxt = np.roll(r, -1, axis=0)
            x0.append(r[:, 0]); y0.append(r[:, 1]); x1.append(nxt[:, 0]); y1.append(nxt[:, 1])
        edges = tuple(np.concatenate(v) for v in (x0, y0, x1, y1))
        outer = self.concrete.outer - (cx, cy)
        bx = np.array([b.x - cx for b in self.bars], dtype=float)
        by = np.array([b.y - cy for b in self.bars], dtype=float)
        ba = np.array([b.area for b in self.bars], dtype=float)
        for b in self.bars:
            if not _inside(self.concrete.outer, b.x, b.y):
                raise ValueError(f"bar at ({b.x:g}, {b.y:g}) lies outside the concrete outline")
        object.__setattr__(self, "_props", props)
        object.__setattr__(self, "_edges", edges)
        object.__setattr__(self, "_outer", outer)
        object.__setattr__(self, "_bar_x", bx)
        object.__setattr__(self, "_bar_y", by)
        object.__setattr__(self, "_bar_a", ba)
        object.__setattr__(self, "_fcd", FCD_FACTOR * self.fck)
        # axial range of the strain-compatible family: tau -> 0 (all bars yield in tension,
        # the concrete does nothing) to tau = 2 (uniform 0.002)
        n_lo = float(np.sum(ba * steel_stress(-1.0, self.fy)))
        n_hi = self._eval(_Rot(self, 0.0), 2.0, moments=False)[0]
        object.__setattr__(self, "_n_range", (n_lo, n_hi))

    # --- basic properties
    @property
    def props(self) -> PolyProps:
        return self._props

    @property
    def centroid(self) -> tuple[float, float]:
        return self._props.cx, self._props.cy

    @property
    def area(self) -> float:
        return self._props.area

    @property
    def asc(self) -> float:
        """Total bar area, mm^2."""
        return float(self._bar_a.sum())

    @property
    def n_range(self) -> tuple[float, float]:
        """(N at pure bar tension, N at uniform strain 0.002); loads outside have no capacity."""
        return self._n_range

    def _outer_s(self, c: float, s: float) -> np.ndarray:
        return self._outer[:, 0] * c + self._outer[:, 1] * s

    # --- strain plane and resultants
    @staticmethod
    def plane(tau: float, depth: float) -> tuple[float, float]:
        """(eps_top, kappa) of the ultimate plane for parameter tau in (0, 2] and extent
        ``depth`` along the normal: eps(d) = eps_top - kappa d."""
        if tau <= 1.0:
            return EPS_CU, EPS_CU / (tau * depth)
        e = EPS_C2 * (tau - 1.0)                       # strain at the least compressed face
        return EPS_CU - 0.75 * e, max(EPS_CU - 1.75 * e, 0.0) / depth

    def _eval(self, rot: _Rot, tau: float, moments: bool = True):
        """(N, Mx, My) at the ultimate plane tau for the direction in ``rot``."""
        eps_top, kappa = self.plane(tau, rot.depth)
        fcd = self._fcd
        if kappa * rot.depth > 1e-12:
            d2 = (eps_top - EPS_C2) / kappa            # depth where eps = 0.002
            d0 = eps_top / kappa                       # depth of the neutral axis
        else:
            d2 = d0 = _BIG
        s_c2 = rot.s_max - d2
        s_na = rot.s_max - d0
        # two strain zones along s: parabola [s_na, s_c2], plateau [s_c2, s_max]
        lo = np.stack([np.clip(rot.lo, s_na, s_c2), np.maximum(rot.lo, s_c2)])
        hi = np.stack([np.clip(rot.hi, s_na, s_c2), np.maximum(rot.hi, s_c2)])
        half = (hi - lo) * 0.5
        sk = (lo + half)[..., None] + half[..., None] * _GL_X          # (2, E, 3)
        r = np.clip((eps_top - kappa * (rot.s_max - sk)) / EPS_C2, 0.0, 1.0)
        sig = fcd * (2.0 * r - r * r)
        w = half[..., None] * _GL_W * rot.sign[None, :, None]
        v = rot.v0[None, :, None] + rot.slope[None, :, None] * (sk - rot.s0[None, :, None])
        sv = sig * v * w
        n_c = -float(sv.sum())
        if moments:
            m_s = -float((sv * sk).sum())                # int sigma s dA
            m_v = -0.5 * float((sv * v).sum())           # int sigma v dA
        # bars: steel less the concrete they displace (as is456.interaction_curve)
        if len(self._bar_a):
            eb = eps_top - kappa * (rot.s_max - rot.bar_s)
            rb = np.clip(eb / EPS_C2, 0.0, 1.0)
            fb = (steel_stress(eb, self.fy) - fcd * (2.0 * rb - rb * rb)) * self._bar_a
            n_c += float(fb.sum())
        if not moments:
            return n_c, 0.0, 0.0
        mx = rot.s * m_s + rot.c * m_v
        my = rot.c * m_s - rot.s * m_v
        if len(self._bar_a):
            mx += float((fb * self._bar_y).sum())
            my += float((fb * self._bar_x).sum())
        return n_c, mx, my

    # --- capacity
    def _solve_tau(self, rot: _Rot, n: float):
        lo_n = self._eval(rot, _TAU_LO, moments=False)[0]
        hi_n = self._n_range[1]
        if n < lo_n or n > hi_n:
            return None
        return _brent(lambda t: self._eval(rot, t, moments=False)[0] - n, _TAU_LO, 2.0,
                      lo_n - n, hi_n - n, tol_f=1e-10 * max(abs(hi_n), abs(lo_n), 1.0))

    def resultants(self, tau: float, angle: float) -> tuple[float, float, float]:
        """(N, Mx, My) of the ultimate plane ``tau`` in (0, 2] for the compression direction
        ``angle``: the concrete block and the bars at that plane. ``capacity`` is the point of this
        family whose N equals the load."""
        return self._eval(_Rot(self, angle), tau)

    def solve(self, n: float, angle: float) -> "Solution | None":
        """The ultimate plane in equilibrium with axial load n (N, compression positive) for the
        compression direction ``angle``, by a bracketed monotone solve (Brent) of N(tau) = n on
        tau in [1e-6, 2]: |N(tau) - n| <= 1e-10 max(|n_range|), about ten plane evaluations.
        None when n lies outside ``n_range`` (no strain-compatible plane exists)."""
        rot = _Rot(self, angle)
        tau = self._solve_tau(rot, n)
        if tau is None:
            return None
        nn, mx, my = self._eval(rot, tau)
        top, kap = self.plane(tau, rot.depth)
        xu = top / kap if kap * rot.depth > 1e-12 else math.inf
        return Solution(tau, nn, mx, my, rot.depth, xu, top, kap)

    def capacity(self, n: float, angle: float) -> tuple[float, float]:
        """(Mx, My) in N.mm about the centroid at axial load n (N, compression positive) with
        the compressed side facing ``angle`` (see ``solve``).

        n outside ``n_range`` (tension beyond the bars' yield, or compression beyond the
        uniform-0.002 strength) has no strain-compatible plane: returns (0.0, 0.0)."""
        sol = self.solve(n, angle)
        return (0.0, 0.0) if sol is None else (sol.mx, sol.my)

    def contour(self, n: float, n_angles: int = 72) -> np.ndarray:
        """Capacity curve at axial load n in the moment plane: array (n_angles, 2) of (Mx, My),
        one row per compression direction 2 pi k / n_angles. Zeros if n is out of range."""
        out = np.zeros((n_angles, 2))
        for k in range(n_angles):
            out[k] = self.capacity(n, 2.0 * math.pi * k / n_angles)
        return out

    # --- tabulated surface
    def _sweep(self, angle: float, n_planes: int) -> np.ndarray:
        """(N, Mx, My) along the family at one angle, N ascending: shape (P, 3). ``n_planes``
        planes: half on xu = 0.01 D .. D (geometric), half on tau in [1, 2], plus xu -> 0."""
        rot = _Rot(self, angle)
        k = max(n_planes // 2, 4)
        taus = np.concatenate([[_TAU_LO], np.geomspace(0.01, 1.0, k)[:-1], np.linspace(1.0, 2.0, k)])
        pts = np.array([self._eval(rot, float(t)) for t in taus])
        pts[:, 0] = np.maximum.accumulate(pts[:, 0])
        return pts

    def surface(self, n_steps: int = 160, a_steps: int = 72, n_planes: int = 120) -> "Surface":
        """N-Mx-My table: ``n_steps`` axial levels from ``n_range[0]`` to ``n_range[1]`` (cosine
        spaced: closest where the contour shrinks to a point at both ends) and ``a_steps``
        compression directions 2 pi k / a_steps. Each direction is one sweep of
        ``n_planes`` ultimate planes resampled linearly in N: a chord between two points of the
        capacity surface, so inside the body where it is convex. Cost: a_steps x n_planes plane
        evaluations (about 0.1 ms each for a 180-gon: 0.5 s at the defaults)."""
        u = np.linspace(0.0, 1.0, n_steps)
        levels = self._n_range[0] + (self._n_range[1] - self._n_range[0]) * 0.5 * (1.0 - np.cos(math.pi * u))
        angles = 2.0 * math.pi * np.arange(a_steps) / a_steps
        mx = np.zeros((n_steps, a_steps))
        my = np.zeros((n_steps, a_steps))
        for k, a in enumerate(angles):
            pts = self._sweep(float(a), n_planes)
            mx[:, k] = np.interp(levels, pts[:, 0], pts[:, 1])
            my[:, k] = np.interp(levels, pts[:, 0], pts[:, 2])
        return Surface(levels, angles, mx, my)

    def tabulate(self, n_steps: int = 160, a_steps: int = 72, n_rays: int = 180, n_planes: int = 120) -> "UtilTable":
        """Build (and cache for ``utilisation``) the radial-capacity table."""
        tab = UtilTable(self.surface(n_steps, a_steps, n_planes), n_rays)
        self._cache["table"] = tab
        return tab

    def utilisation(self, pu: float, mux: float, muy: float, exact: bool = False) -> float:
        """Demand over capacity along the ray from the origin of the (Mx, My) plane to the load
        point (mux, muy), on the capacity contour at axial load pu (same sign convention as
        ``capacity``): |M| / (distance to the contour). <= 1 passes. 9.99 when pu is outside
        ``n_range`` or no capacity exists at that load (the contour does not contain the
        origin: possible for unsymmetric sections near the squash load).

        Default path: cached table (``tabulate()``, built on first use at 160 levels x 72 directions
        x 180 rays); never below the exact value (see module docstring) and about a microsecond
        per call.
        ``exact=True`` solves the boundary point on the ray directly with ``capacity``."""
        lo, hi = self._n_range
        if not (lo < pu < hi):
            return OUT_OF_RANGE
        if exact:
            return self._util_exact(pu, mux, muy)
        tab = self._cache.get("table") or self.tabulate()
        return tab.utilisation(pu, mux, muy)

    def _util_exact(self, pu: float, mux: float, muy: float) -> float:
        m = math.hypot(mux, muy)
        cont = self.contour(pu, 120)
        if not _origin_inside(cont):
            return OUT_OF_RANGE
        if m < 1e-9:
            return 0.0
        phi = math.atan2(muy, mux)
        ux, uy = math.cos(phi), math.sin(phi)
        cr = cont[:, 0] * uy - cont[:, 1] * ux               # signed distance from the ray's line
        k = len(cont)
        for i in range(k):
            j = (i + 1) % k
            if (cr[i] <= 0.0 < cr[j]) or (cr[i] >= 0.0 > cr[j]):
                lam = cr[i] / (cr[i] - cr[j])
                if ((1 - lam) * cont[i] + lam * cont[j]) @ (ux, uy) <= 0.0:
                    continue                                   # the opposite side of the contour
                a_lo, a_hi = 2.0 * math.pi * i / k, 2.0 * math.pi * (i + 1) / k
                f_lo = cr[i]
                for _ in range(50):
                    a_mid = 0.5 * (a_lo + a_hi)
                    mx, my = self.capacity(pu, a_mid)
                    c_mid = mx * uy - my * ux
                    if (c_mid > 0) == (f_lo > 0):
                        a_lo, f_lo = a_mid, c_mid
                    else:
                        a_hi = a_mid
                    if a_hi - a_lo < 1e-12:
                        break
                mx, my = self.capacity(pu, 0.5 * (a_lo + a_hi))
                cap = mx * ux + my * uy
                return OUT_OF_RANGE if cap <= 0.0 else m / cap
        return OUT_OF_RANGE

    # --- axial limits
    def puz(self, cap: str = "39.6") -> float:
        """Squash load of the clause named by ``cap``:
        "39.6": 0.45 fck Ac + 0.75 fy Asc (biaxial alpha_n, Puz);
        "39.3": 0.4 fck Ac + 0.67 fy Asc (short column with minimum eccentricity).
        Ac = gross concrete area less the bars."""
        ag, asc = self.area, self.asc
        if cap in ("39.6", "cl39.6", "puz"):
            return is456.puz(self.fck, self.fy, ag, asc)
        if cap in ("39.3", "cl39.3"):
            return is456.pu_max_axial(self.fck, self.fy, ag, asc)
        raise ValueError(f"puz cap must be '39.6' or '39.3', got {cap!r}")


def _origin_inside(cont: np.ndarray) -> bool:
    """Winding test of the origin against the closed polygon through the contour points."""
    x0, y0 = cont[:, 0], cont[:, 1]
    x1, y1 = np.roll(x0, -1), np.roll(y0, -1)
    if not np.any(np.abs(cont) > 0):
        return False
    hit = ((y0 > 0.0) != (y1 > 0.0)) & (0.0 < (x1 - x0) * (0.0 - y0) / np.where(y1 == y0, 1.0, y1 - y0) + x0)
    return bool(hit.sum() % 2)


def _brent(f, a: float, b: float, fa: float, fb: float, tol_f: float, tol_x: float = 1e-14, max_iter: int = 80) -> float:
    """Root of f in [a, b] with f(a) <= 0 <= f(b) (Brent's method)."""
    if abs(fa) <= tol_f:
        return a
    if abs(fb) <= tol_f:
        return b
    c, fc = a, fa
    d = e = b - a
    for _ in range(max_iter):
        if (fb > 0) == (fc > 0):
            c, fc = a, fa
            d = e = b - a
        if abs(fc) < abs(fb):
            a, b, c = b, c, b
            fa, fb, fc = fb, fc, fb
        tol = 2.0 * 2.2e-16 * abs(b) + 0.5 * tol_x
        m = 0.5 * (c - b)
        if abs(m) <= tol or abs(fb) <= tol_f:
            return b
        if abs(e) >= tol and abs(fa) > abs(fb):
            s = fb / fa
            if a == c:
                p, q = 2.0 * m * s, 1.0 - s
            else:
                q, r = fa / fc, fb / fc
                p = s * (2.0 * m * q * (q - r) - (b - a) * (r - 1.0))
                q = (q - 1.0) * (r - 1.0) * (s - 1.0)
            if p > 0:
                q = -q
            p = abs(p)
            if 2.0 * p < min(3.0 * m * q - abs(tol * q), abs(e * q)):
                e, d = d, p / q
            else:
                d = e = m
        else:
            d = e = m
        a, fa = b, fb
        b += d if abs(d) > tol else math.copysign(tol, m)
        fb = f(b)
    return b


# ---------------------------------------------------------------- tabulated surface

@dataclass(frozen=True, eq=False)
class Surface:
    """N-Mx-My capacity table: ``mx[i, k], my[i, k]`` at axial load ``n[i]`` (N) and compression
    direction ``angle[k]`` (rad)."""
    n: np.ndarray
    angle: np.ndarray
    mx: np.ndarray
    my: np.ndarray

    def contour_at(self, n: float) -> np.ndarray:
        """Contour (a_steps, 2) at axial load n: linear in N between the two levels around it."""
        i = int(np.clip(np.searchsorted(self.n, n) - 1, 0, len(self.n) - 2))
        t = (n - self.n[i]) / (self.n[i + 1] - self.n[i])
        return np.column_stack([(1 - t) * self.mx[i] + t * self.mx[i + 1],
                                (1 - t) * self.my[i] + t * self.my[i + 1]])


class UtilTable:
    """Radial capacity function rho(N, phi) of a ``Surface``: the distance from the origin of the
    moment plane to the capacity contour along the ray at angle phi = atan2(My, Mx). Rays are
    cut against the chords between the contour points, so rho is the radius of an inscribed
    polygon: a lower bound when the capacity body is convex.

    ``utilisation`` interpolates 1/rho between rays by the chord (sine) rule, which is exactly
    the chord of the two ray hits, and rho linearly between N levels (a point of the Minkowski
    combination of the two contours, hence inside the body). Levels where the origin is outside
    the contour (or on it) have rho = 0 and report 9.99."""

    def __init__(self, surf: Surface, n_rays: int = 180):
        self.levels = [float(v) for v in surf.n]
        self.n_levels = len(surf.n)
        self.n_rays = n_rays
        self.dphi = 2.0 * math.pi / n_rays
        self.sin_dphi = math.sin(self.dphi)
        ang = np.arange(n_rays) * self.dphi
        dirs = np.column_stack([np.cos(ang), np.sin(ang)])
        scale = max(float(np.abs(surf.mx).max()), float(np.abs(surf.my).max()), 1e-300)
        q, valid, point = [], [], []
        for i in range(self.n_levels):
            cont = np.column_stack([surf.mx[i], surf.my[i]])
            if float(np.abs(cont).max()) <= 1e-9 * scale:
                valid.append(False); point.append(True); q.append([0.0] * n_rays)   # a point at the origin
                continue
            rho = _ray_radii(cont, dirs)
            ok = bool(np.all(rho > 0.0))
            valid.append(ok); point.append(False)
            q.append((1.0 / rho).tolist() if ok else [0.0] * n_rays)
        # q: 1 / rho per ray; valid: the level's contour contains the origin; point: the contour is
        # the origin itself (the squash and pure-tension ends of a section with symmetric bars),
        # where rho = 0 is exact and the blend with its neighbour is a straight cone to the origin.
        self.q, self.valid, self.point = q, valid, point

    def radius(self, pu: float, phi: float) -> float:
        """Table radius at axial load pu in direction phi (0.0 when there is no capacity)."""
        i = min(max(bisect_right(self.levels, pu) - 1, 0), self.n_levels - 2)
        t = (pu - self.levels[i]) / (self.levels[i + 1] - self.levels[i])
        if phi < 0.0:
            phi += 2.0 * math.pi
        kf = phi / self.dphi
        k = min(int(kf), self.n_rays - 1)
        k1 = k + 1 if k + 1 < self.n_rays else 0
        f = (kf - k) * self.dphi                                   # angle past ray k
        w1 = math.sin(f) / self.sin_dphi
        w0 = math.sin(self.dphi - f) / self.sin_dphi
        rho = 0.0
        for lvl, wt in ((i, 1.0 - t), (i + 1, t)):
            if wt <= 0.0 or self.point[lvl]:
                continue
            if not self.valid[lvl]:
                return 0.0
            ql = self.q[lvl]
            rho += wt / (w0 * ql[k] + w1 * ql[k1])
        return rho * TABLE_SAFETY

    def utilisation(self, pu: float, mux: float, muy: float) -> float:
        if not (self.levels[0] < pu < self.levels[-1]):
            return OUT_OF_RANGE
        m = math.hypot(mux, muy)
        phi = math.atan2(muy, mux) if m > 0.0 else 0.0
        rho = self.radius(pu, phi)
        if rho <= 0.0:
            return OUT_OF_RANGE
        return m / rho


def _ray_radii(cont: np.ndarray, dirs: np.ndarray) -> np.ndarray:
    """Distance from the origin to the closed polygon ``cont`` along each unit ray in ``dirs``
    (nearest crossing); zeros when the origin is not inside the polygon (no capacity)."""
    if not _origin_inside(cont):
        return np.zeros(len(dirs))
    p0, p1 = cont, np.roll(cont, -1, axis=0)
    e = p1 - p0
    # ray r(t) = t d, segment p0 + u e: t = cross(p0, e)/cross(d, e), u = cross(p0, d)/cross(d, e)
    dx, dy = dirs[:, 0:1], dirs[:, 1:2]
    den = dx * e[:, 1] - dy * e[:, 0]
    with np.errstate(divide="ignore", invalid="ignore"):
        t = (p0[:, 0] * e[:, 1] - p0[:, 1] * e[:, 0]) / den
        u = (p0[:, 0] * dy - p0[:, 1] * dx) / den
    ok = (np.abs(den) > 1e-300) & (t > 0.0) & (u >= -1e-12) & (u <= 1.0 + 1e-12)
    r = np.where(ok, t, np.inf).min(axis=1)
    return np.where(np.isfinite(r), r, 0.0)
