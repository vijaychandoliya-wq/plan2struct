"""Bored cast in-situ piles: capacity from the soil profile, lateral stiffness, and the shaft.

IS 2911 (Part 1/Sec 2):2010. The clause numbers below are from that edition; every number read from one of its
figures is marked VERIFY (the figures are scanned curves, read to about 5 %), and so is every practice value.

  capacity   Annex B. Granular soil, B-1: Qu = Ap (D g Ng / 2 + PD Nq) + sum Ki PDi tan(di) Asi, with Nq the bored-pile
             curve of Fig. 1, Ng as IS 6403 (Vesic), di = phi (note 4), the overburden limited to the critical depth
             (note 5: 15 D up to phi 30, rising to 20 D at phi 40). Cohesive soil, B-2: Qu = Ap Nc cp + sum ai ci Asi,
             Nc = 9, ai from Fig. 2. A granular layer with an SPT value and no phi uses B-4 (Meyerhof): 13 N (L/B) Ap
             at the tip (at most 130 N Ap) and N As / 0.5 on the shaft. The safe load is Qu / 2.5 (6.8.2, B-5).
             Rock (B-7, B-8) is not designed.
  uplift     6.3.2: friction plus the weight of the pile, ignoring the tip, over 3.0.
  lateral    Annex C: T = (EI / nh)^(1/5) for granular soil, R = (EI / K B)^(1/4) for clay with K from k1 (Tables 3,
             4); the depth to fixity from Fig. 4; deflection y = H (e + zf)^3 / (3 or 12 EI) for a free or fixed
             head (C-4.2); a group of three or more piles under a rigid cap is fixed, a pair free (6.5.2.1).
  shaft      0.4 % steel at least, 6 bars of 12 mm at least, 50 mm cover, links of 8 mm at 150 mm or more (6.11);
             M25 at least (7.3.3); working stress at most 0.25 fck (7.3.5); axial load and moment from the strain
             compatibility of the ring of bars (codes/section.py, as the circular columns).

The soil profile is the basis field `pile_layers`, top down from the pile cut-off level. Effective stresses start at
zero there (the soil above the cap is ignored: conservative). Units: kN, m, kPa unless a name says mm.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from ..codes import is456
from . import circular
from .common import BAR_AREA

FOS_STATIC = 2.5          # 6.8.2 and B-5: the least factor on the static formula
FOS_UPLIFT = 3.0          # 6.3.2: without a pull-out test
NC = 9.0                  # B-2
W_PILE = 15.0             # kN/m3: reinforced concrete 25, less water 10 (buoyant: conservative in dry soil). VERIFY
K_BORED = 1.0             # B-1 note 3 gives 1 to 1.5 for driven piles; the lower end for a bored pile. VERIFY
SLICE = 0.5               # m: the shaft is cut into slices for the skin friction (the critical depth is a cap on stress)
L_MIN, L_MAX, L_STEP = 6.0, 40.0, 0.5
Y_ALLOW = 5.0             # mm: allowable lateral deflection of the pile head (practice; this edition refers to a load test). VERIFY
SPACING_FACTOR = 3.0      # 6.6.2: friction piles at least 3 D apart; kept for every pile (2.5 D end bearing is not taken)
COVER = 50.0              # mm to the main bars: 6.11.4
LINK_DIA, LINK_PITCH = 8, 150          # 6.11.4: at least 8 mm links, spacing not less than 150 mm
MIN_STEEL = 0.004         # 6.11.1
MAX_STEEL = 0.04
MIN_BARS, MIN_BAR_DIA = 6, 12          # 6.11.4
MIN_CLEAR = 100.0         # mm between vertical bars (4 x the aggregate, 6.11.4, with 25 mm stone)
AXIAL_E = 0.05            # IS 456 cl 25.4: a load within 0.05 D of the axis
DIAMETERS = (400, 450, 500, 600, 750, 900, 1000, 1200)   # mm, the bored sizes tried

# Fig. 1, bored piles: Nq against phi, read at 5 degree marks. VERIFY (+- 5 %).
NQ_FIG1 = ((25.0, 10.0), (30.0, 19.5), (35.0, 50.0), (40.0, 120.0), (45.0, 345.0))
# Fig. 2: adhesion factor against cu (kPa); 1 below 40 kPa. VERIFY (+- 0.03).
ALPHA_FIG2 = ((0.0, 1.0), (43.0, 1.0), (52.0, 0.80), (73.0, 0.60), (80.0, 0.555), (99.0, 0.447), (119.0, 0.37),
              (139.0, 0.32), (159.0, 0.287), (178.0, 0.27), (200.0, 0.27))
# Table 3: nh (kN/m3), lower end of the range for each N, dry and submerged. The standard allows interpolation. The
# lower end is conservative; a submerged value is the default (the effective unit weight is the one asked for).
NH_DRY = ((0.0, 200.0), (4.0, 400.0), (10.0, 2500.0), (35.0, 7500.0), (60.0, 20000.0))
NH_SUB = ((0.0, 100.0), (4.0, 200.0), (10.0, 1400.0), (35.0, 5000.0), (60.0, 12000.0))
QU_MIN = 25.0             # kPa: below this unconfined strength Table 4 gives no k1 (no lateral resistance counted)
K1_PER_QU = 180.0         # Table 4: k1 = 4.5e3 at qu 25, 9e3 at 50, 18e3 at 100, 36e3 at 200, 72e3 at 400: 180 qu (lower ends)
# Fig. 4: depth of fixity zf / T (granular, normally loaded clay) or zf / R (preloaded clay) against e / T; read from
# the curves. VERIFY (+- 0.1).
FIX_E = (0.0, 0.5, 1.0, 2.0, 4.0, 6.0, 10.0)
FIX = {("sand", "free"): (1.90, 1.82, 1.79, 1.77, 1.76, 1.75, 1.75),
       ("sand", "fixed"): (2.30, 2.10, 1.98, 1.90, 1.86, 1.85, 1.85),
       ("clay", "free"): (1.90, 1.65, 1.52, 1.42, 1.35, 1.32, 1.30),
       ("clay", "fixed"): (1.90, 1.75, 1.66, 1.58, 1.52, 1.50, 1.48)}


# ------------------------------------------------------------------------------------------ soil profile
@dataclass
class Layer:
    t: float                  # m
    kind: str                 # granular | cohesive
    c: float = 0.0            # undrained shear strength cu, kPa (cohesive)
    phi: float = 0.0          # degrees (granular)
    gamma: float = 18.0       # effective unit weight, kN/m3
    N: float | None = None    # SPT blows/300 mm (granular without phi: B-4)
    K: float | None = None    # earth pressure coefficient of B-1, else K_BORED
    nh: float | None = None   # kN/m3, Annex C Table 3, else from N or phi
    k1: float | None = None   # kN/m3, Annex C Table 4, else from cu
    silt: bool = False        # B-4: non-plastic silt or very fine sand (eq. 4)
    dry: bool = False         # Table 3: dry, not submerged


def _num(d: dict, key: str, default=None):
    v = d.get(key, default)
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        raise ValueError(f"pile_layers: {key} = {v!r} is not a number")


def parse_layers(raw) -> list[Layer]:
    """Layers from the basis field, checked. Raises ValueError saying what is wrong."""
    out: list[Layer] = []
    for i, d in enumerate(raw or [], 1):
        if not isinstance(d, dict):
            raise ValueError(f"pile_layers[{i}] is not an object")
        kind = str(d.get("kind", "")).lower()
        if kind not in ("granular", "cohesive"):
            raise ValueError(f"pile_layers[{i}]: kind must be granular or cohesive")
        t = _num(d, "t")
        if t is None or t <= 0:
            raise ValueError(f"pile_layers[{i}]: t (thickness, m) must be positive")
        ly = Layer(t=t, kind=kind, c=_num(d, "c", 0.0), phi=_num(d, "phi", 0.0), gamma=_num(d, "gamma", 18.0),
                   N=_num(d, "N"), K=_num(d, "K"), nh=_num(d, "nh"), k1=_num(d, "k1"),
                   silt=bool(d.get("silt", False)), dry=bool(d.get("dry", False)))
        if ly.gamma <= 0:
            raise ValueError(f"pile_layers[{i}]: gamma (effective unit weight, kN/m3) must be positive")
        if kind == "cohesive" and ly.c <= 0:
            raise ValueError(f"pile_layers[{i}]: a cohesive layer needs c (undrained shear strength, kPa)")
        if kind == "granular" and not (20.0 <= ly.phi <= 50.0) and not (ly.N and ly.N > 0):
            raise ValueError(f"pile_layers[{i}]: a granular layer needs phi (20 to 50 degrees) or an SPT value N")
        out.append(ly)
    return out


class Profile:
    """Layers from the cut-off level down; the last one runs on."""

    def __init__(self, layers: list[Layer]):
        self.layers = layers
        self.top = [0.0]
        for ly in layers:
            self.top.append(self.top[-1] + ly.t)

    def index(self, z: float) -> int:
        for i in range(len(self.layers)):
            if z < self.top[i + 1] - 1e-9:
                return i
        return len(self.layers) - 1

    def sigma(self, z: float) -> float:
        """Effective vertical stress (kPa) at depth z."""
        s = 0.0
        for i, ly in enumerate(self.layers):
            lo, hi = self.top[i], self.top[i + 1] if i < len(self.layers) - 1 else math.inf
            if z <= lo:
                break
            s += ly.gamma * (min(z, hi) - lo)
        return s


# ------------------------------------------------------------------------------------------ factors
def _interp(table, x: float) -> float:
    xs, ys = zip(*table)
    return float(np.interp(x, xs, ys))


def nq(phi: float) -> float:
    """Fig. 1 (bored piles): log-linear between the read points, extended below 25 degrees at the 25 to 30 slope."""
    phi = min(phi, 45.0)
    if phi >= NQ_FIG1[0][0]:
        xs, ys = zip(*NQ_FIG1)
        return float(math.exp(np.interp(phi, xs, np.log(ys))))
    (x0, y0), (x1, y1) = NQ_FIG1[0], NQ_FIG1[1]
    return max(math.exp(math.log(y0) + (phi - x0) * (math.log(y1) - math.log(y0)) / (x1 - x0)), 1.0)


def n_gamma(phi: float) -> float:
    """IS 6403 general shear (Vesic): 2 (Nq + 1) tan(phi), Nq = exp(pi tan phi) tan^2(45 + phi / 2)."""
    r = math.radians(phi)
    q = math.exp(math.pi * math.tan(r)) * math.tan(math.pi / 4 + r / 2) ** 2
    return 2.0 * (q + 1.0) * math.tan(r)


def alpha(cu: float) -> float:
    """Fig. 2."""
    return _interp(ALPHA_FIG2, cu)


def critical_factor(phi: float) -> float:
    """B-1 note 5: the overburden stops growing at 15 D (phi <= 30) to 20 D (phi >= 40)."""
    return float(np.interp(phi, (30.0, 40.0), (15.0, 20.0)))


# ------------------------------------------------------------------------------------------ capacity
def static_capacity(profile: Profile, Dp: float, L: float) -> dict:
    """Ultimate and safe vertical capacity of one pile of diameter Dp (m) and length L (m).

    Returns Qb, Qs, Qu, Qsafe (Qu / 2.5), Tsafe (uplift), the shaft friction by slice, and tip_ok: B-1 note 6 asks at
    least 2 D of penetration into a granular stratum under clay."""
    Ap = math.pi * Dp * Dp / 4.0
    Qs, rows = 0.0, []
    z = 0.0
    while z < L - 1e-9:
        dz = min(SLICE, L - z)
        zm = z + dz / 2
        ly = profile.layers[profile.index(zm)]
        area = math.pi * Dp * dz
        if ly.kind == "cohesive":
            fs = alpha(ly.c) * ly.c
        elif ly.phi >= 20.0:
            zc = critical_factor(ly.phi) * Dp
            fs = (ly.K if ly.K else K_BORED) * profile.sigma(min(zm, zc)) * math.tan(math.radians(ly.phi))
        else:                                                    # B-4
            fs = float(ly.N) / (0.60 if ly.silt else 0.50)
        Qs += fs * area
        rows.append((z, z + dz, fs))
        z += dz
    tip = profile.layers[profile.index(L - 1e-9)]
    t_i = profile.index(L - 1e-9)
    pen = L - profile.top[t_i]                                   # penetration into the tip layer
    tip_ok, tip_why = True, ""
    if tip.kind == "cohesive":
        Qb = Ap * NC * tip.c
        basis = "B-2"
    elif tip.phi >= 20.0:
        zc = critical_factor(tip.phi) * Dp
        Qb = Ap * (0.5 * Dp * tip.gamma * n_gamma(tip.phi) + profile.sigma(min(L, zc)) * nq(tip.phi))
        basis = "B-1"
        if t_i > 0 and profile.layers[t_i - 1].kind == "cohesive" and pen < 2 * Dp - 1e-9:
            tip_ok, tip_why = False, f"the tip is {pen:.1f} m into the granular stratum under clay: at least 2 D = {2 * Dp:.1f} m (B-1 note 6)"
    else:
        n = float(tip.N)                                         # B-4 eq. 3 and 4: at most 130 N Ap
        Qb = min((10.0 if tip.silt else 13.0) * n * pen / Dp, 130.0 * n) * Ap
        basis = "B-4"
    Qu = Qb + Qs
    W = W_PILE * Ap * L
    return {"Qb": Qb, "Qs": Qs, "Qu": Qu, "Qsafe": Qu / FOS_STATIC, "Tsafe": (Qs + W) / FOS_UPLIFT, "W": W,
            "friction_share": Qs / Qu if Qu > 0 else 0.0, "tip_ok": tip_ok, "tip_why": tip_why, "tip_basis": basis,
            "slices": rows, "fos": FOS_STATIC}


def block_capacity(profile: Profile, Bg: float, Lg: float, L: float) -> float:
    """6.7.3, block failure of a group of friction piles in clay: the cohesion along the perimeter of the block of
    plan Bg x Lg (m, outside the piles) plus Nc cu at its base; ultimate, kN."""
    perim = 2.0 * (Bg + Lg)
    Q, z = 0.0, 0.0
    while z < L - 1e-9:
        dz = min(SLICE, L - z)
        ly = profile.layers[profile.index(z + dz / 2)]
        if ly.kind == "cohesive":
            Q += ly.c * perim * dz
        z += dz
    tip = profile.layers[profile.index(L - 1e-9)]
    if tip.kind == "cohesive":
        Q += NC * tip.c * Bg * Lg
    return Q


# ------------------------------------------------------------------------------------------ lateral load
def pile_ei(Dp: float, fck: float) -> float:
    """E I of the gross circle, kN.m2 (E = 5000 sqrt(fck) N/mm2)."""
    return is456.ec(fck) * 1e3 * math.pi * Dp ** 4 / 64.0


def _nh_of(ly: Layer) -> float:
    if ly.nh:
        return ly.nh
    n = ly.N if ly.N else max(4.0 * (ly.phi - 28.0), 0.0)      # N from phi, N = 4 (phi - 28) (Peck's trend). VERIFY
    return _interp(NH_DRY if ly.dry else NH_SUB, n)


def lateral(profile: Profile, Dp: float, L: float, fck: float, head: str, e: float = 0.0) -> dict:
    """Annex C for a vertical pile: stiffness factor, behaviour, depth to fixity and the deflection per kN.

    The top layer governs and its modulus is taken constant. Returns ok False with `why` when the soil gives no
    lateral resistance or the pile is short (L < 2 T: the equivalent cantilever does not apply)."""
    ly = profile.layers[0]
    EI = pile_ei(Dp, fck)
    out = {"head": head, "e": e, "EI": EI}
    if ly.kind == "granular":
        nh = _nh_of(ly)
        T = (EI / nh) ** 0.2
        out.update({"family": "sand", "modulus": nh, "stiffness": T, "factor": "T", "nh": nh})
    else:
        k1 = ly.k1 if ly.k1 else (K1_PER_QU * 2.0 * ly.c if 2.0 * ly.c >= QU_MIN else 0.0)
        if k1 <= 0:
            return {**out, "ok": False, "why": "the top clay is too soft for lateral resistance (qu < 25 kN/m2, Annex C Table 4)"}
        K = (k1 / 1.5) * (0.3 / Dp)
        R = (EI / (K * Dp)) ** 0.25
        out.update({"family": "clay", "modulus": K, "stiffness": R, "factor": "R", "k1": k1, "K": K})
    S = out["stiffness"]
    zf = S * float(np.interp(e / S, FIX_E, FIX[(out["family"], head)]))
    k = 12.0 if head == "fixed" else 3.0
    out.update({"zf": zf, "behaviour": "short" if L <= 2 * S else ("long" if L >= 4 * S else "intermediate"),
                "y_per_kN": (e + zf) ** 3 / (k * EI) * 1e3,        # mm per kN (C-4.2)
                "moment_per_kN": (e + zf) / (1.0 if head == "free" else 2.0),   # M_F per kN; the reduction m of Fig. 5 is taken as 1
                "ok": True, "why": ""})
    out["H_allow"] = Y_ALLOW / out["y_per_kN"]
    if out["behaviour"] == "short":
        out["ok"], out["why"] = False, f"the pile is short (L = {L:.1f} m <= 2 {out['factor']} = {2 * S:.1f} m): Annex C does not apply; check by a load test"
    return out


# ------------------------------------------------------------------------------------------ shaft
def fck_pile(basis) -> float:
    return max(25.0, float(basis.fck_footing))       # 7.3.3


def layouts(Dp_mm: float):
    """Bar layouts (n, dia) for a pile of this diameter, by steel area: 0.4 to 4 %, at least 6 bars of 12 mm."""
    ag = math.pi * Dp_mm ** 2 / 4.0
    out = []
    for dia in (12, 16, 20, 25, 32):
        rb = Dp_mm / 2 - COVER - dia / 2
        if rb <= 0:
            continue
        for n in range(MIN_BARS, 41, 2):                       # even counts: fewer tables, and the ring repeats every 2 pi / n
            a = n * BAR_AREA[dia]
            if a < MIN_STEEL * ag - 1e-9 or a > MAX_STEEL * ag:
                continue
            if 2 * rb * math.sin(math.pi / n) - dia < MIN_CLEAR:
                continue
            out.append((a, n, dia))
    out.sort()
    return [(n, d) for _, n, d in out]


def shaft_capacity(Dp_mm: float, n: int, dia: int, fck: float, fy: float, pu: np.ndarray, mu: np.ndarray) -> float:
    """Worst utilisation of the ring of bars over the load points (pu in kN, positive compression; mu in kN.m).

    A point in tension is held to the bars' yield strength; one in compression to the interaction radius of the
    ring at that axial load (the smallest moment the ring resists) and, within 0.05 D of the axis, to 0.4 fck Ac +
    0.67 fy Asc (IS 456 cl 39.3)."""
    tab = circular.table(Dp_mm, COVER, n, dia, fck, fy)
    asc = n * BAR_AREA[dia]
    ag = math.pi * Dp_mm ** 2 / 4.0
    pn = np.asarray(pu, float) * 1e3
    mn = np.maximum(np.asarray(mu, float) * 1e6, np.abs(pn) * AXIAL_E * Dp_mm)
    r = tab.radius(pn)
    with np.errstate(divide="ignore", invalid="ignore"):
        u = np.where(r > 0, mn / r, 9.99)
    ten = pn < 0
    u = np.where(ten, np.maximum(-pn / (0.87 * fy * asc), 0.0), u)
    pmax = is456.pu_max_axial(fck, fy, ag, asc)
    ecc = (np.abs(mu) * 1e6 <= np.abs(pn) * AXIAL_E * Dp_mm + 1e-9) & (pn > 0)
    u = np.where(ecc, np.maximum(u, pn / pmax), u)
    return float(min(np.max(u), 9.99)) if u.size else 0.0


def design_shaft(Dp_mm: float, fck: float, fy: float, pu: np.ndarray, mu: np.ndarray) -> dict | None:
    """The lightest layout whose interaction check passes, or None. Links are 8 mm at 150 mm (6.11.4)."""
    for n, dia in layouts(Dp_mm):
        u = shaft_capacity(Dp_mm, n, dia, fck, fy, pu, mu)
        if u <= 1.0:
            asc = n * BAR_AREA[dia]
            return {"n": n, "dia": dia, "asc": asc, "p": asc / (math.pi * Dp_mm ** 2 / 4.0), "util": u,
                    "links": {"dia": LINK_DIA, "pitch": LINK_PITCH}}
    return None
