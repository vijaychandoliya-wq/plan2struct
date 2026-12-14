"""Circular column design: tied (hoops) and helical (spiral), IS 456:2000 and IS 13920:2016.

What differs from the rectangular column in design/columns.py, and where each rule comes from:

* Strength is the strain-compatibility surface of a circle with bars on a ring (codes/section.py), not
  the cl 39.6 exponent formula: a circle has nearly one capacity per axial load in every direction, so the
  biaxial check is the load's resultant moment against the smallest moment the ring can resist at that axial
  load (the inscribed circle of the capacity contour: never unconservative, at most a few per cent short of
  the exact contour). The ring repeats every 2 pi / n and mirrors about the X axis, so the smallest value is
  found in the sector 0 to pi / n and the table costs a few sweeps. The rectangle's minimum eccentricity
  (cl 25.4) is applied about one axis at a time, as columns.py does.
* A column whose loads are all within 0.05 D of the axis ("axial": cl 39.3 allows P = 0.4 fck Ac +
  0.67 fy Asc) is also held to that figure.
* At least 6 bars (cl 26.5.3.1(c)), spaced at most 300 mm round the ring (cl 26.5.3.1(g)), clear of each
  other by the larger of the bar diameter and 25 mm; 0.8 % to 4 % of the gross circle.
* Hoops and spiral to IS 13920 cl 7.6.1: Ash = 0.09 s Dk (fck/fy)(Ag/Ak - 1) (VERIFY the factor against
  the BIS copy), spacing <= D/4, 6 x the smallest bar and 100 mm over the confining length.
* Helical column (cl 39.4, 26.5.3.2(d)): one helix of constant pitch <= 75 mm and <= Dcore/6, >= 25 mm and
  >= 3 x the helix diameter. The strength is multiplied by 1.05 only when
  Vhelix/Vcore >= 0.36 (Ag/Ak - 1) fck/fy (fy of the helix at most 415), so the pitch is cut to that
  figure when the bars allow it; otherwise the factor is not taken, and the checks say so.

Units N, mm. Nothing here is Rust-backed yet: the section kernel is numpy (phase E1b ports it).
"""
from __future__ import annotations

import math
from functools import lru_cache

import numpy as np

from ..codes import is456, is13920
from ..codes.section import RcSection, circle_polygon, ring_bars
from .common import BAR_AREA, floor_to

MIN_BARS = 6                  # cl 26.5.3.1(c)
MAX_RING_PITCH = 300.0        # cl 26.5.3.1(g): bar spacing along the periphery
P_MIN, P_MAX = 0.008, 0.04    # cl 26.5.3.1(a), and the lap limit the rectangular columns use
AXIAL_E = 0.05                # cl 39.3 / 25.4: eccentricity up to 0.05 D counts as axial
HELIX_BONUS = 1.05            # cl 39.4
HELIX_FY_MAX = 415.0          # cl 39.4: the helix is taken at no more than this
PITCH_MAX = 75.0              # cl 26.5.3.2(d)
PITCH_MIN = 25.0
HOOP_SIZES = (8, 10, 12)
N_POLYGON = 180               # sides of the circle used for the kernel's integration (codes/section.py)


def area(D: float) -> float:
    return math.pi * D * D / 4.0


def layouts(D: float, cover: float):
    """Bar layouts sorted by steel area, as (n, dia, 0, 0): the last two entries are the intermediate bars of
    a rectangular layout and stay 0, so the tuples have the same shape as columns.layouts'."""
    ag = area(D)
    out = []
    for dia in (12, 16, 20, 25):
        rb = D / 2 - cover - dia / 2                      # radius of the ring of bar centres
        if rb <= 0:
            continue
        for n in range(MIN_BARS, 25, 2):
            a = n * BAR_AREA[dia]
            p = a / ag
            if p < P_MIN - 1e-9 or p > P_MAX:
                continue
            chord = 2 * rb * math.sin(math.pi / n)
            if chord - dia < max(dia, 25):                 # clear spacing
                continue
            if 2 * math.pi * rb / n > MAX_RING_PITCH:
                continue
            out.append((a, n, dia, 0, 0))
    out.sort()
    return [o[1:] for o in out]


N_SECTOR = 7                  # directions swept across the sector 0 .. pi / n
N_LEVELS = 100                # axial levels of the table


def _sides(n: int) -> int:
    """Polygon sides for the circle: at least N_POLYGON and a multiple of n, so the section has exactly the
    symmetry of its bar ring (rotation by 2 pi / n, mirror about X)."""
    return n * math.ceil(N_POLYGON / n)


@lru_cache(maxsize=256)
def section(D: float, cover: float, n: int, dia: int, fck: float, fy: float) -> RcSection:
    """The circle with n bars of diameter dia on a ring cover + dia/2 inside the face (as the rectangle's)."""
    return RcSection(circle_polygon(D, _sides(n)), ring_bars(D, cover + dia / 2, n, dia), fck, fy)


class RingTable:
    """Smallest resisting moment of a ring-reinforced circle at each axial load.

    r(N) is the distance from the origin of the (Mx, My) plane to the nearest point of the capacity contour
    at axial load N, found over the sector 0 .. pi / n of compression directions (the rest repeats). Between
    the tabulated loads r is linear, a chord under the concave curve, so it never exceeds the true value."""

    def __init__(self, sec: RcSection, n: int):
        lo, hi = sec.n_range
        self.levels = np.linspace(lo, hi, N_LEVELS)
        taus = np.concatenate([[1e-6], np.geomspace(0.01, 1.0, 30)[:-1], np.linspace(1.0, 2.0, 30)])
        radii = []
        for j in range(N_SECTOR):
            ang = (math.pi / n) * j / (N_SECTOR - 1)
            pts = np.array([sec.resultants(float(t), ang) for t in taus])
            nn = np.maximum.accumulate(pts[:, 0])
            radii.append(np.interp(self.levels, nn, np.hypot(pts[:, 1], pts[:, 2])))
        self.r = np.min(radii, axis=0)

    def radius(self, pu):
        """r at axial loads pu (array, N); 0 outside the table's range."""
        out = np.interp(pu, self.levels, self.r)
        return np.where((pu > self.levels[0]) & (pu < self.levels[-1]), out, 0.0)


@lru_cache(maxsize=256)
def table(D: float, cover: float, n: int, dia: int, fck: float, fy: float) -> RingTable:
    return RingTable(section(D, cover, n, dia, fck, fy), n)


def loading_class(pu: float, mux: float, muy: float, ex_min: float, ey_min: float, bx: float, by: float) -> dict:
    """axial / uniaxial / biaxial from the eccentricities against 0.05 of the dimension in each direction.

    mux is the moment about X (an eccentricity along Y), muy the moment about Y (along X); bx and by are the
    column's sizes along X and Y. Tension is its own class. Used for rectangular columns too."""
    if pu <= 0:
        return {"class": "tension", "ex": None, "ey": None}
    ex = max(muy / pu, ex_min)
    ey = max(mux / pu, ey_min)
    sig = (ex > AXIAL_E * bx + 1e-9, ey > AXIAL_E * by + 1e-9)
    cls = "biaxial" if all(sig) else ("uniaxial" if any(sig) else "axial")
    return {"class": cls, "ex": ex, "ey": ey, "ex_over_b": ex / bx, "ey_over_d": ey / by}


def helix_td(D: float, cover: float, fck: float, fy: float):
    """Smallest helix diameter that can earn the 1.05 factor (pitch within 25 mm / 3 phi), else None.

    The test depends only on the column's diameter, not on its steel, so it can be settled before the bar
    layout is chosen (the layout search then uses the factor or not)."""
    for td in HOOP_SIZES:
        s = _pitch_for_bonus(D, cover, td, fck, fy)
        if s is not None and s >= max(PITCH_MIN, 3 * td) - 1e-9:
            return td
    return None


def _core(D: float, cover: float, td: float):
    hc = cover - td                                         # clear cover to the hoop, as the rectangle's
    dk = D - 2 * hc                                         # to the outside of the hoop
    return dk, area(dk)


def _pitch_for_bonus(D: float, cover: float, td: float, fck: float, fy: float) -> float | None:
    """Largest pitch at which Vhelix / Vcore >= 0.36 (Ag/Ak - 1) fck / fy (cl 39.4)."""
    dk, ak = _core(D, cover, td)
    ag = area(D)
    if ak >= ag:
        return None
    need = 0.36 * (ag / ak - 1) * fck / min(fy, HELIX_FY_MAX)
    # Vhelix per mm of column = pi (dk - td) a1 / s ; Vcore per mm = pi dk^2 / 4
    return 4 * (dk - td) * BAR_AREA[td] / (dk * dk * need) if need > 0 else None


def hoop_design(cd: dict, n: int, dia: int, vu: float, fck: float, fy: float, cover: float):
    """Hoops (tied) or helix (helical) for one storey: (tie dict, checks, failed, tv, tc).

    vu is the design shear in N. The tie dict has the keys the rectangular columns' have (dia, s_lo, s_out,
    lo) plus kind ("hoop" or "helix"), Dk, Ash and, for a helix, bonus (whether the 1.05 was earned)."""
    D, h, l0 = cd["b"], cd["h"], cd["l0"]
    helical = cd["helical"]
    ag = area(D)
    asc = n * BAR_AREA[dia]
    checks, failed = [], False
    p_min = min(p[0] for p in cd["points"]) * 1e3
    delta = min(1 + 3 * max(p_min, 0) / (ag * fck), 1.5)                         # IS 456 cl 40.2.2
    # shear: the shear area of a solid circle is taken as D x 0.8 D, the usual rectangle-equivalent
    # (VERIFY: IS 456 gives no rule for circles)
    bw, deff = D, 0.8 * D
    tv = vu / (bw * deff)
    tc = delta * is456.tau_c(100 * asc / 2 / ag, fck)
    if tv > is456.tau_c_max(fck):
        failed = True
        checks.append({"ok": False, "text": f"shear stress {tv:.2f} > tau_c,max"})
    lo = is13920.confining_length(D, l0)
    s_conf = is13920.confining_spacing(D, dia)
    tie = None
    first = cd.get("bonus_td") or HOOP_SIZES[0]
    for td in HOOP_SIZES:
        if td < first:
            continue
        dk, ak = _core(D, cover, td)
        a1 = BAR_AREA[td]
        fyh = min(fy, HELIX_FY_MAX) if helical else fy
        ash_k = 0.09 * dk * fck / fy * (ag / ak - 1) if ak < ag else 0.0
        s_ash = a1 / ash_k if ash_k > 0 else math.inf
        vus = max(vu - tc * bw * deff, 0)
        s_v = 0.87 * is456.stirrup_fy(fyh) * 2 * a1 * deff / vus if vus > 0 else math.inf     # cl 40.4
        if helical:
            s_b = _pitch_for_bonus(D, cover, td, fck, fy) if cd.get("bonus_td") else math.inf
            pitch = floor_to(min(PITCH_MAX, dk / 6, s_conf, s_ash, s_v, s_b if s_b else math.inf), 5)
            if pitch >= max(PITCH_MIN, 3 * td) - 1e-9:
                tie = {"kind": "helix", "dia": td, "s_lo": pitch, "s_out": pitch, "lo": lo, "Dk": dk,
                       "Ash": ash_k * pitch, "bonus": bool(cd.get("bonus_td")), "legs_long": 2, "legs_short": 2}
                break
            continue
        s_lo = floor_to(min(s_conf, s_ash, s_v), 5)
        s_out = floor_to(min(D / 2, 16 * dia, 300, s_v, 48 * td), 5)
        if s_lo >= 65:
            tie = {"kind": "hoop", "dia": td, "s_lo": s_lo, "s_out": max(s_out, s_lo), "lo": lo, "Dk": dk,
                   "Ash": ash_k * s_lo, "legs_long": 2, "legs_short": 2}
            break
    if tie is None:
        failed = True
        checks.append({"ok": False, "text": ("helix pitch under 25 mm (or 3 phi) required" if helical
                                             else "confining hoops closer than 65 mm required")})
        tie = {"kind": "helix" if helical else "hoop", "dia": 12, "s_lo": 65 if not helical else 25,
               "s_out": 150 if not helical else 25, "lo": lo, "Dk": _core(D, cover, 12)[0], "legs_long": 2,
               "legs_short": 2, "bonus": False}
    return tie, checks, failed, tv, tc


def _demand(cd: dict, pu: float, mux: float, muy: float):
    """(mux, muy) pairs checked for one load point: minimum eccentricity about X, then about Y."""
    return ((max(mux, abs(pu) * cd["ex_min"]), muy), (mux, max(muy, abs(pu) * cd["ey_min"])))


def _arrays(cd: dict):
    """The storey's load points as arrays, built once."""
    if "_arr" not in cd:
        pts = cd["points"]
        cd["_arr"] = tuple(np.array([p[i] for p in pts], dtype=float) for i in range(3))
    return cd["_arr"]


def evaluate(cd: dict, k: int, fck: float, fy: float, cover: float):
    """(worst utilisation, governing point) of layout k of cd["options"] over the storey's load points."""
    n, dia, _, _ = cd["options"][k]
    D = cd["b"]
    tab = table(D, cover, n, dia, fck, fy)
    asc = n * BAR_AREA[dia]
    pz = is456.puz(fck, fy, area(D), asc)
    p39_3 = is456.pu_max_axial(fck, fy, area(D), asc)
    bonus = HELIX_BONUS if cd.get("bonus_td") else 1.0
    pu, mux, muy = _arrays(cd)
    if pu.size == 0:
        return 0.0, None
    r = tab.radius(pu / bonus)
    with np.errstate(divide="ignore", invalid="ignore"):
        # minimum eccentricity (cl 25.4) about X, then about Y, one at a time
        mx1, my1 = np.maximum(mux, np.abs(pu) * cd["ex_min"]), muy
        mx2, my2 = mux, np.maximum(muy, np.abs(pu) * cd["ey_min"])
        m = np.maximum(np.hypot(mx1, my1), np.hypot(mx2, my2)) / bonus
        u = np.where(r > 0, m / r, 9.99)
        u = np.minimum(u, 9.99)
        # a load within 0.05 D of the axis in both directions is also held to cl 39.3
        ex = np.maximum(muy / pu, cd["ex_min"])
        ey = np.maximum(mux / pu, cd["ey_min"])
        axial = (pu > 0) & (ex <= AXIAL_E * D + 1e-9) & (ey <= AXIAL_E * D + 1e-9)
        u = np.where(axial, np.maximum(u, pu / (p39_3 * bonus)), u)
    u = np.where(pu >= pz * bonus, 9.99, u)
    i = int(np.argmax(u))
    if u[i] <= 0:
        return 0.0, None
    name, end = cd["points"][i][3], cd["points"][i][4]
    return float(u[i]), (pu[i] / 1e3, mux[i] / 1e6, muy[i] / 1e6, name, end)


def mcap(cd: dict, k: int, axis: str, fck: float, fy: float, cover: float) -> float:
    """Smallest moment capacity (N.mm) about X ("x") or Y ("y") over the storey's seismic axial loads.

    The moment-axial curve of a section rises to the balance point and falls to the squash load, so the
    smallest value over a set of loads sits at one end or the other; the extremes plus up to six loads in
    between are evaluated, which also covers any wobble from the bar pattern."""
    cache = cd.setdefault("_mcap", {})
    if (k, axis) in cache:
        return cache[(k, axis)]
    n, dia, _, _ = cd["options"][k]
    sec = section(cd["b"], cover, n, dia, fck, fy)
    ps = sorted({p[0] for p in cd["points"] if p[5]} or {p[0] for p in cd["points"]})
    if len(ps) > 8:
        ps = [ps[round(i * (len(ps) - 1) / 7)] for i in range(8)]
    bonus = HELIX_BONUS if cd.get("bonus_td") else 1.0
    ang = math.pi / 2 if axis == "x" else 0.0
    vals = []
    for p in ps:
        mx, my = sec.capacity(p / bonus, ang)
        vals.append(bonus * abs(mx if axis == "x" else my))
    cache[(k, axis)] = min(vals)
    return cache[(k, axis)]
