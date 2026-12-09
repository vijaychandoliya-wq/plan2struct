"""IS 1893 (Part 1):2016 with Amendments 1-2 (the edition in force after the 2025 edition
was withdrawn on 3 Mar 2026). Units: s, m, kN. Table values marked VERIFY.
"""
from __future__ import annotations

import math

EDITION = "IS 1893 (Part 1):2016 + Amd 1, 2"

ZONE_FACTOR = {"II": 0.10, "III": 0.16, "IV": 0.24, "V": 0.36}          # Table 3 (VERIFY)
MIN_BASE_SHEAR_RATIO = {"II": 0.007, "III": 0.011, "IV": 0.016, "V": 0.024}  # Table 7 (VERIFY)
_SPECTRUM = {1: (0.40, 1.00, 0.25), 2: (0.55, 1.36, 0.34), 3: (0.67, 1.67, 0.42)}  # cl 6.4.2
SOIL_NAMES = {1: "Type I rock or hard soil", 2: "Type II medium soil", 3: "Type III soft soil"}
DRIFT_LIMIT = 0.004                       # cl 7.11.1.1, unfactored design lateral force
TORSION_TRIGGER, TORSION_REVISE = 1.5, 2.0   # Table 5 (i)
MASS_IRREGULAR = 1.5                      # Table 6 (iii)
SCWB_HEIGHT_LIMIT = 15.0


def sa_by_g(t: float, soil: int, method: str = "static") -> float:
    """Design acceleration coefficient, cl 6.4.2 (a) equivalent static, (b) response spectrum."""
    tc, k, floor = _SPECTRUM[soil]
    if method == "rsa" and t < 0.10:
        return 1.0 + 15.0 * t
    if t <= tc:
        return 2.5
    if t <= 4.0:
        return k / t
    return floor


def ah(zone: str, importance: float, r: float, sa_g: float) -> float:
    """Design horizontal acceleration coefficient, cl 6.4.2: Ah = (Z/2)(Sa/g)/(R/I)."""
    return ZONE_FACTOR[zone] / 2.0 * sa_g * importance / r


def ta_empirical(h: float, d_base: float, frame: str) -> float:
    """Approximate fundamental period, cl 7.6.2: (a) bare RC MRF 0.075 h^0.75;
    (c) other buildings incl. RC frames with masonry infill 0.09 h / sqrt(d)."""
    if frame == "bare":
        return 0.075 * h ** 0.75
    return 0.09 * h / math.sqrt(d_base)


def imposed_fraction(q: float, roof: bool) -> float:
    """Share of imposed load in seismic weight, Table 10 / cl 7.3.2 (roof imposed load excluded)."""
    if roof:
        return 0.0
    return 0.25 if q <= 3.0 else 0.50


def vertical_distribution(weights: list[float], heights: list[float], vb: float) -> list[float]:
    """Qi = VB * Wi hi^2 / sum(Wj hj^2), cl 7.6.3."""
    s = sum(w * h * h for w, h in zip(weights, heights))
    return [vb * w * h * h / s for w, h in zip(weights, heights)]


def dynamic_required(zone: str, h: float, regular: bool) -> bool:
    """cl 7.7.1: dynamic analysis for all buildings except regular buildings under 15 m in Zone II."""
    return not (zone == "II" and regular and h < 15.0)


def cqc_rho(wi: float, wj: float, zeta: float = 0.05) -> float:
    """CQC cross-modal coefficient, cl 7.7.5.4."""
    b = wj / wi
    return 8 * zeta ** 2 * (1 + b) * b ** 1.5 / ((1 - b * b) ** 2 + 4 * zeta ** 2 * b * (1 + b) ** 2)
