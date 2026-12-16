"""IS 456:2000 (Amendments 1-6) limit-state functions.

Units: N, mm, N/mm^2 unless stated. Each function names the clause it implements.
Values transcribed from code tables are marked VERIFY: an engineer must check them
against the purchased BIS copy before release (BIS copyright: we implement equations
and parameters; we never reproduce clause text).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

ES = 200_000.0                       # cl 5.6.3
GAMMA_C, GAMMA_S = 1.5, 1.15         # cl 36.4.2
FCD_FACTOR = 0.67 / GAMMA_C          # 0.4467 fck, cl 38.1(c)


def ec(fck: float) -> float:
    """Short-term modulus of concrete, cl 6.2.3.1."""
    return 5000.0 * math.sqrt(fck)


def xu_max_ratio(fy: float) -> float:
    """Limiting neutral-axis depth ratio xu,max/d, cl 38.1(f)."""
    return 0.0035 / (0.0055 + 0.87 * fy / ES)


def steel_stress(strain: float | np.ndarray, fy: float):
    """Design stress for reinforcement, Fig 23 (HYSD bars) or elastic-plastic (mild steel).

    Works on scalars or numpy arrays; tension and compression are symmetric.
    """
    eps = np.abs(np.asarray(strain, dtype=float))
    sign = np.sign(strain)
    fyd = 0.87 * fy
    if fy <= 250:
        return sign * np.minimum(eps * ES, fyd)
    frac = np.array([0.80, 0.85, 0.90, 0.95, 0.975, 1.0])
    inel = np.array([0.0, 0.0001, 0.0003, 0.0007, 0.0010, 0.0020])
    s_pts = frac * fyd
    e_pts = s_pts / ES + inel
    stress = np.where(eps <= e_pts[0], eps * ES, np.interp(eps, e_pts, s_pts))
    return sign * stress


def concrete_stress(strain: np.ndarray, fck: float) -> np.ndarray:
    """Parabolic-rectangular design stress block, cl 38.1 / Fig 21. Compression positive."""
    e = np.clip(np.asarray(strain, dtype=float), 0.0, None)
    r = np.minimum(e / 0.002, 1.0)
    return FCD_FACTOR * fck * (2 * r - r * r)


# ---------------------------------------------------------------- flexure (cl 38, Annex G)

def mu_lim(fck: float, fy: float, b: float, d: float) -> float:
    """Limiting moment of resistance of a singly reinforced rectangular section, Annex G-1.1(c)."""
    xm = xu_max_ratio(fy) * d
    return 0.36 * fck * b * xm * (d - 0.42 * xm)


def ast_singly(mu: float, fck: float, fy: float, b: float, d: float) -> float:
    """Tension steel for a singly reinforced section, Annex G-1.1(b). mu in N.mm."""
    k = 4.6 * abs(mu) / (fck * b * d * d)
    if k >= 1.0:
        raise ValueError("section too small for singly reinforced design")
    return 0.5 * fck / fy * (1 - math.sqrt(1 - k)) * b * d


@dataclass
class FlexureResult:
    ast: float          # required tension steel, mm2
    asc: float          # required compression steel, mm2
    doubly: bool
    mu_lim: float


def design_flexure(mu: float, fck: float, fy: float, b: float, d: float, d_comp: float) -> FlexureResult:
    """Rectangular section flexural design, singly or doubly reinforced (cl 38.1, G-1.2)."""
    mu = abs(mu)
    mlim = mu_lim(fck, fy, b, d)
    if mu <= mlim:
        return FlexureResult(ast_singly(mu, fck, fy, b, d), 0.0, False, mlim)
    xm = xu_max_ratio(fy) * d
    esc = 0.0035 * (1 - d_comp / xm)
    fsc = float(steel_stress(esc, fy))
    fcc = FCD_FACTOR * fck
    asc = (mu - mlim) / ((fsc - fcc) * (d - d_comp))
    ast1 = 0.36 * fck * b * xm / (0.87 * fy)
    ast2 = asc * (fsc - fcc) / (0.87 * fy)
    return FlexureResult(ast1 + ast2, asc, True, mlim)


def moment_capacity_singly(ast: float, fck: float, fy: float, b: float, d: float) -> float:
    """Moment of resistance from provided tension steel, Annex G-1.1(b), capped at Mu,lim."""
    xu = 0.87 * fy * ast / (0.36 * fck * b)
    if xu > xu_max_ratio(fy) * d:
        return mu_lim(fck, fy, b, d)
    return 0.87 * fy * ast * (d - 0.42 * xu)


def moment_capacity(ast: float, asc: float, fck: float, fy: float, b: float, d: float, dc: float) -> float:
    """Moment of resistance of a rectangular section with tension steel ast and compression steel asc,
    by strain compatibility (cl 38.1 assumptions, G-1.2): neutral axis from force equilibrium."""
    if ast <= 0:
        return 0.0
    fcc = FCD_FACTOR * fck

    def forces(xu):
        est = 0.0035 * (d - xu) / xu
        esc = 0.0035 * (xu - dc) / xu
        fst = float(steel_stress(abs(est), fy)) * (1 if est >= 0 else -1)
        fsc = float(steel_stress(abs(esc), fy)) * (1 if esc >= 0 else -1)
        c = 0.36 * fck * b * xu + asc * ((fsc - fcc) if esc > 0 else fsc)
        return c - ast * fst, fst, fsc, esc

    lo, hi = 1e-3 * d, d
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if forces(mid)[0] > 0:
            hi = mid
        else:
            lo = mid
    xu = 0.5 * (lo + hi)
    _, fst, fsc, esc = forces(xu)
    m = 0.36 * fck * b * xu * (d - 0.42 * xu)
    if asc > 0:
        m += asc * ((fsc - fcc) if esc > 0 else fsc) * (d - dc)
    return m


def ast_min_beam(fy: float, b: float, d: float) -> float:
    """Minimum tension reinforcement, cl 26.5.1.1(a)."""
    return 0.85 * b * d / fy


# ---------------------------------------------------------------- shear (cl 40)

def tau_c(pt_percent: float, fck: float) -> float:
    """Design shear strength of concrete, Table 19 (closed form used to build the table)."""
    pt = min(max(pt_percent, 0.15), 3.0)
    f = min(fck, 40.0)
    beta = max(0.8 * f / (6.89 * pt), 1.0)
    return 0.85 * math.sqrt(0.8 * f) * (math.sqrt(1 + 5 * beta) - 1) / (6 * beta)


_TAU_C_MAX = {15: 2.5, 20: 2.8, 25: 3.1, 30: 3.5, 35: 3.7, 40: 4.0}  # Table 20 (VERIFY)


def tau_c_max(fck: float) -> float:
    """Maximum shear stress, Table 20 (interpolated, capped at M40)."""
    keys = sorted(_TAU_C_MAX)
    f = min(max(fck, keys[0]), keys[-1])
    return float(np.interp(f, keys, [_TAU_C_MAX[k] for k in keys]))


def slab_shear_k(depth: float) -> float:
    """Depth factor k for solid slabs, cl 40.2.1.1 (VERIFY)."""
    d_pts = [150, 175, 200, 225, 250, 275, 300]
    k_pts = [1.30, 1.25, 1.20, 1.15, 1.10, 1.05, 1.00]
    return float(np.interp(depth, d_pts, k_pts))


STIRRUP_FY_MAX = 415.0  # N/mm2, cl 40.4: characteristic strength of stirrups not taken above 415


def stirrup_fy(fy: float) -> float:
    """Yield strength used for shear links and ties: the basis fy, capped at 415 N/mm2 (cl 40.4)."""
    return min(fy, STIRRUP_FY_MAX)


def stirrup_spacing(vu: float, fck: float, fy: float, b: float, d: float, pt: float,
                    asv: float) -> tuple[float, float]:
    """Spacing of vertical stirrups, cl 40.4(a) and minimum cl 26.5.1.6.

    Returns (spacing_mm, tau_v). Raises if tau_v exceeds tau_c,max (section must grow).
    """
    fy = stirrup_fy(fy)
    tv = abs(vu) / (b * d)
    if tv > tau_c_max(fck):
        raise ValueError(f"tau_v {tv:.2f} exceeds tau_c,max {tau_c_max(fck):.2f}")
    vus = abs(vu) - tau_c(pt, fck) * b * d
    s_min_steel = 0.87 * fy * asv / (0.4 * b)                 # cl 26.5.1.6
    s_design = 0.87 * fy * asv * d / vus if vus > 0 else math.inf
    s_max = min(0.75 * d, 300.0)                                # cl 26.5.1.5
    return min(s_design, s_min_steel, s_max), tv


# ---------------------------------------------------------------- deflection (cl 23.2.1)

def kt_tension(pt_percent: float, fs: float) -> float:
    """Modification factor for tension reinforcement, Fig 4 (curve fit), capped at 2.0."""
    pt = min(max(pt_percent, 0.1), 3.0)
    fs = min(max(fs, 120.0), 290.0)                      # range plotted in Fig 4
    den = 0.225 + 0.00322 * fs - 0.625 * math.log10(1.0 / pt)
    return 2.0 if den <= 0.5 else min(1.0 / den, 2.0)


def kc_compression(pc_percent: float) -> float:
    """Modification factor for compression reinforcement, Fig 5, capped at 1.5."""
    return min(1 + pc_percent / (3 + pc_percent), 1.5)


BASIC_L_D = {"cantilever": 7.0, "simple": 20.0, "continuous": 26.0}   # cl 23.2.1(a)


def kf_flanged(bw: float, bf: float) -> float:
    """Modification factor for a flanged beam, cl 23.2.1(e) / Fig 6: 0.8 for bw/bf <= 0.3, rising linearly
    to 1.0 for a rectangle (VERIFY the end values against the printed figure)."""
    r = min(max(bw / bf, 0.0), 1.0)
    return 0.8 if r <= 0.3 else 0.8 + 0.2 * (r - 0.3) / 0.7


def span_depth_ok(span: float, d: float, support: str, pt: float, ast_req: float,
                  ast_prov: float, fy: float, pc: float = 0.0, kf: float = 1.0) -> tuple[bool, float, float]:
    """Span/effective-depth check, cl 23.2.1. Returns (ok, actual, allowed); kf is the flange factor
    (kf_flanged) for T and L beams, whose pt is taken on the web."""
    fs = 0.58 * fy * ast_req / max(ast_prov, 1e-9)
    allowed = BASIC_L_D[support]
    if span > 10_000 and support != "cantilever":
        allowed *= 10_000 / span                                # cl 23.2.1(b)
    allowed *= kt_tension(pt, fs) * kc_compression(pc) * kf
    actual = span / d
    return actual <= allowed, actual, allowed


# ---------------------------------------------------------------- bond (cl 26.2)

_TAU_BD_PLAIN = {20: 1.2, 25: 1.4, 30: 1.5, 35: 1.7, 40: 1.9}   # cl 26.2.1.1 (VERIFY)


def development_length(dia: float, fy: float, fck: float, compression: bool = False) -> float:
    """Ld = phi * sigma_s / (4 tau_bd) for deformed bars (+60%), cl 26.2.1."""
    keys = sorted(_TAU_BD_PLAIN)
    f = min(max(fck, keys[0]), keys[-1])
    tbd = float(np.interp(f, keys, [_TAU_BD_PLAIN[k] for k in keys])) * 1.6
    if compression:
        tbd *= 1.25
    return dia * 0.87 * fy / (4 * tbd)


def lap_length_tension(dia: float, fy: float, fck: float) -> float:
    """Flexural-tension lap, cl 26.2.5.1(c): max(Ld, 30 phi)."""
    return max(development_length(dia, fy, fck), 30 * dia)


# ---------------------------------------------------------------- columns (cl 25, 39)

def min_eccentricity(unsupported_len: float, dim: float) -> float:
    """cl 25.4: l/500 + D/30, not less than 20 mm."""
    return max(unsupported_len / 500 + dim / 30, 20.0)


def is_slender(le: float, dim: float) -> bool:
    """cl 25.1.2: short when le/D < 12."""
    return le / dim >= 12


def additional_moment(pu: float, le: float, dim: float) -> float:
    """Slender column additional moment, cl 39.7.1 (k = 1, conservative per 39.7.1.1)."""
    return pu * dim / 2000.0 * (le / dim) ** 2


def effective_length_factor(beta1: float, beta2: float, sway: bool = True) -> float:
    """Effective length ratio le/l from joint restraint factors (IS 456 Annex E charts; the
    closed forms are those given in IS 800:2007 Annex D). beta = sum Kc / (sum Kc + sum Kb)."""
    b1, b2 = min(max(beta1, 0.0), 1.0), min(max(beta2, 0.0), 1.0)
    if sway:
        num = 1 - 0.2 * (b1 + b2) - 0.12 * b1 * b2
        den = 1 - 0.8 * (b1 + b2) + 0.6 * b1 * b2
        k = math.sqrt(num / den) if den > 1e-6 else 5.0
        return max(k, 1.2)   # Annex E.1: for a column whose ends can sway, le/l is not taken below 1.2
    return (1 + 0.145 * (b1 + b2) - 0.265 * b1 * b2) / (2 - 0.364 * (b1 + b2) - 0.247 * b1 * b2)


def puz(fck: float, fy: float, ag: float, asc: float) -> float:
    """cl 39.6: Puz = 0.45 fck Ac + 0.75 fy Asc."""
    return 0.45 * fck * (ag - asc) + 0.75 * fy * asc


def alpha_n(pu: float, puz_: float) -> float:
    """Biaxial exponent, cl 39.6: 1.0 at Pu/Puz <= 0.2, 2.0 at >= 0.8, linear between."""
    r = pu / puz_
    return float(np.interp(r, [0.2, 0.8], [1.0, 2.0]))


def interaction_curve(fck: float, fy: float, width: float, depth: float,
                      bar_y: np.ndarray, bar_a: np.ndarray, n_strips: int = 60) -> tuple[np.ndarray, np.ndarray]:
    """P-M interaction for bending about one axis by strain compatibility (cl 38.1, 39.1).

    width: section dimension parallel to the neutral axis; depth: in the bending direction.
    bar_y: bar distances from the compression face; bar_a: bar areas.
    Returns (P, M) arrays (N, N.mm), P descending; M about the section centroid.
    """
    ys = (np.arange(n_strips) + 0.5) * depth / n_strips
    da = width * depth / n_strips
    xus = np.concatenate([np.linspace(0.04, 1.0, 40) * depth, depth * np.geomspace(1.02, 30, 30)])
    P, M = [], []
    for xu in xus:
        if xu <= depth:
            strain = lambda y: 0.0035 * (xu - y) / xu
        else:
            strain = lambda y, a=xu - 3 * depth / 7: 0.002 * (xu - y) / a
        ec_ = strain(ys)
        fc = concrete_stress(ec_, fck)
        es_ = strain(bar_y)
        fs = steel_stress(es_, fy) - concrete_stress(es_, fck)   # remove displaced concrete
        p = fc.sum() * da + (fs * bar_a).sum()
        m = (fc * da * (depth / 2 - ys)).sum() + (fs * bar_a * (depth / 2 - bar_y)).sum()
        P.append(p)
        M.append(m)
    P, M = np.array(P), np.array(M)
    order = np.argsort(-P)
    return P[order], M[order]


def moment_at(pu: float, curve: tuple[np.ndarray, np.ndarray]) -> float:
    """Uniaxial moment capacity at axial load pu from an interaction curve (0 beyond the curve)."""
    P, M = curve
    if pu > P[0]:
        return 0.0
    if pu < P[-1]:
        return float(M[-1])
    return float(np.interp(pu, P[::-1], M[::-1]))


def pu_max_axial(fck: float, fy: float, ag: float, asc: float) -> float:
    """cl 39.3 short axially loaded column with minimum eccentricity."""
    return 0.4 * fck * (ag - asc) + 0.67 * fy * asc


# ---------------------------------------------------------------- slabs (cl 24, Annex D)

# Annex D Table 26 bending moment coefficients for rectangular panels restrained at corners.
# Columns: ly/lx = 1.0 1.1 1.2 1.3 1.4 1.5 1.75 2.0 ; tuples (ax_neg, ax_pos, ay_neg, ay_pos).
# VERIFY every row against the purchased IS 456 copy before release.
_RATIOS = [1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.75, 2.0]
_TABLE26 = {
    1: ([0.032, 0.037, 0.043, 0.047, 0.051, 0.053, 0.060, 0.065],
        [0.024, 0.028, 0.032, 0.036, 0.039, 0.041, 0.045, 0.049], 0.032, 0.024),
    2: ([0.037, 0.043, 0.048, 0.051, 0.055, 0.057, 0.064, 0.068],
        [0.028, 0.032, 0.036, 0.039, 0.041, 0.044, 0.048, 0.052], 0.037, 0.028),
    3: ([0.037, 0.044, 0.052, 0.057, 0.063, 0.067, 0.077, 0.085],
        [0.028, 0.033, 0.039, 0.044, 0.047, 0.051, 0.059, 0.065], 0.037, 0.028),
    4: ([0.047, 0.053, 0.060, 0.065, 0.071, 0.075, 0.084, 0.091],
        [0.035, 0.040, 0.045, 0.049, 0.053, 0.056, 0.063, 0.069], 0.047, 0.035),
    5: ([0.045, 0.049, 0.052, 0.056, 0.059, 0.060, 0.065, 0.069],
        [0.035, 0.037, 0.040, 0.043, 0.044, 0.045, 0.049, 0.052], 0.0, 0.035),
    6: ([0.0] * 8,
        [0.035, 0.043, 0.051, 0.057, 0.063, 0.068, 0.080, 0.088], 0.045, 0.035),
    7: ([0.057, 0.064, 0.071, 0.076, 0.080, 0.084, 0.091, 0.097],
        [0.043, 0.048, 0.053, 0.057, 0.060, 0.064, 0.069, 0.073], 0.0, 0.043),
    8: ([0.0] * 8,
        [0.043, 0.051, 0.059, 0.065, 0.071, 0.076, 0.087, 0.096], 0.057, 0.043),
    9: ([0.0] * 8,
        [0.056, 0.064, 0.072, 0.079, 0.085, 0.089, 0.100, 0.107], 0.0, 0.056),
}
TABLE26_CASE_NAMES = {
    1: "interior panel", 2: "one short edge discontinuous", 3: "one long edge discontinuous",
    4: "two adjacent edges discontinuous", 5: "two short edges discontinuous",
    6: "two long edges discontinuous", 7: "three edges discontinuous (one long edge continuous)",
    8: "three edges discontinuous (one short edge continuous)", 9: "four edges discontinuous",
}


def table26_case(short_disc: int, long_disc: int, adjacent: bool) -> int:
    """Map counts of discontinuous short/long edges to the Annex D Table 26 case number."""
    n = short_disc + long_disc
    if n == 0:
        return 1
    if n == 1:
        return 2 if short_disc == 1 else 3
    if n == 2:
        if short_disc == 1 and long_disc == 1:
            return 4
        return 5 if short_disc == 2 else 6
    if n == 3:
        return 7 if long_disc == 1 else 8
    return 9


def two_way_coefficients(case: int, ratio: float) -> tuple[float, float, float, float]:
    """(ax_neg, ax_pos, ay_neg, ay_pos) for ly/lx in [1, 2], Annex D-1.1."""
    r = min(max(ratio, 1.0), 2.0)
    axn, axp, ayn, ayp = _TABLE26[case]
    return float(np.interp(r, _RATIOS, axn)), float(np.interp(r, _RATIOS, axp)), ayn, ayp


def slab_min_steel(fy: float, b: float, D: float) -> float:
    """cl 26.5.2.1: 0.12% of gross area for HYSD bars (0.15% for mild steel)."""
    return (0.0012 if fy > 250 else 0.0015) * b * D


# ---------------------------------------------------------------- footings (cl 34, 31.6)

def punching_shear_strength(fck: float, bc: float, dc: float) -> float:
    """cl 31.6.3.1: ks * 0.25 sqrt(fck), ks = 0.5 + beta_c <= 1."""
    beta_c = min(bc, dc) / max(bc, dc)
    return min(0.5 + beta_c, 1.0) * 0.25 * math.sqrt(fck)
