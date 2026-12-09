"""IS 13920:2016 with Amendments 1-2: ductile design and detailing rules for RC frames.
Units: N, mm. Clause numbers and limits marked VERIFY must be checked against the
purchased BIS copy before release.
"""
from __future__ import annotations

import math

EDITION = "IS 13920:2016 + Amd 1, 2"

MIN_BEAM_WIDTH = 200.0          # cl 6.1.2 (VERIFY)
MIN_COLUMN_DIM = 300.0          # cl 7.1.2 (VERIFY)
SCWB_FACTOR = 1.4               # cl 7.2.1
CAPACITY_SHEAR_FACTOR = 1.4     # cl 6.3.3
MIN_GRADE_ABOVE_15M = 25.0      # cl 5.2, Zones III-V


def beam_rho_min(fck: float, fy: float) -> float:
    """cl 6.2.1(b): minimum tension steel ratio on any face, 0.24 sqrt(fck)/fy."""
    return 0.24 * math.sqrt(fck) / fy


BEAM_RHO_MAX = 0.025            # cl 6.2.2


def beam_end_hoop_spacing(d: float, smallest_bar: float) -> float:
    """cl 6.3.5: hoops over 2d from each face at <= d/4, 6 x smallest bar, 100 mm (VERIFY)."""
    return min(d / 4.0, 6.0 * smallest_bar, 100.0)


def beam_mid_hoop_spacing(d: float) -> float:
    """cl 6.3.5: elsewhere <= d/2."""
    return d / 2.0


def capacity_shear(v_gravity: float, m_hog_left: float, m_sag_right: float,
                   m_sag_left: float, m_hog_right: float, span: float) -> float:
    """cl 6.3.3: shear from plastic hinges at both ends (sway either way) plus 1.2(D+L) shear."""
    sway = CAPACITY_SHEAR_FACTOR * max(m_hog_left + m_sag_right, m_sag_left + m_hog_right) / span
    return abs(v_gravity) + sway


def confining_length(dim_max: float, clear_height: float) -> float:
    """cl 7.6.1(a): lo >= larger column dimension, 1/6 clear span, 450 mm."""
    return max(dim_max, clear_height / 6.0, 450.0)


def confining_spacing(dim_min: float, smallest_bar: float) -> float:
    """cl 7.6.1(b): <= 1/4 minimum dimension, 6 x smallest longitudinal bar, 100 mm."""
    return min(dim_min / 4.0, 6.0 * smallest_bar, 100.0)


def ash_required(s: float, h: float, fck: float, fy: float, ag: float, ak: float) -> float:
    """cl 7.6.1(c): area of one hoop leg, max of 0.18 s h fck/fy (Ag/Ak - 1) and 0.05 s h fck/fy.
    h = longer dimension of the rectangular confining link (or crosstie spacing), mm (VERIFY)."""
    return max(0.18 * s * h * fck / fy * (ag / ak - 1.0), 0.05 * s * h * fck / fy)
