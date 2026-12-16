"""IS 456 flanged beams (codes/flange.py): effective width, Annex G-2.2 limiting moment, design and capacity.

The oracles are independent of the module under test: a fine numerical integration of the cl 38.1
parabola-rectangle block over the T polygon, and the polygon section kernel (codes/section.py).
"""
from __future__ import annotations

import math

import numpy as np
import pytest

from p2s.codes import flange, is456
from p2s.codes.section import Bar, RcSection, t_polygon

FCD = 0.67 / 1.5          # cl 38.1 design factor on fck, written out here rather than imported


# ---------------------------------------------------------------- independent oracle

def oracle_capacity(ast, fck, fy, bf, bw, Df, d, n=6000):
    """Sagging moment of a singly reinforced T section by integrating the cl 38.1 block, tension steel at
    0.87 fy (xu below the limiting depth, so the Fig 23 curve is on its plateau). Moment about the steel."""
    t = 0.87 * fy * ast

    def block(xu):
        y = (np.arange(n) + 0.5) * (xu / n)                    # depth below the compressed face, mid-points
        eps = 0.0035 * (xu - y) / xu
        r = np.minimum(eps / 0.002, 1.0)
        s = FCD * fck * (2 * r - r * r)
        width = np.where(y <= Df, bf, bw)
        dc = width * s * (xu / n)
        return dc.sum(), (dc * (d - y)).sum()

    lo, hi = 1e-3 * d, d
    for _ in range(70):
        mid = 0.5 * (lo + hi)
        if block(mid)[0] < t:
            lo = mid
        else:
            hi = mid
    xu = 0.5 * (lo + hi)
    return block(xu)[1], xu


def kernel_capacity(ast, asc, fck, fy, bf, bw, Df, d, dc, D):
    """The same section through the polygon kernel: flange on top (y = D), compression face at the top."""
    bars = [Bar(0.0, D - d, ast)]
    if asc > 0:
        bars.append(Bar(0.0, D - dc, asc))
    sec = RcSection(t_polygon(bf, Df, bw, D), bars, fck, fy)
    return sec.capacity(0.0, math.pi / 2)[0]


# the three flanged cases of Annex G-2.2 (fck 25), each with a tension steel that puts xu in that case
SECTIONS = {
    "in-flange": dict(bf=1000.0, bw=300.0, Df=150.0, d=500.0, ast=1500.0),        # xu ~ 72 < Df
    "thin Df/d=0.2": dict(bf=1000.0, bw=300.0, Df=100.0, d=500.0, ast=2500.0),   # yf = Df, xu ~ 111
    "thick Df/d=0.3": dict(bf=1000.0, bw=300.0, Df=150.0, d=500.0, ast=3300.0),  # yf = 0.15xu+0.65Df
}
FCK = 25.0


# ---------------------------------------------------------------- effective flange width, cl 23.1.2

def test_effective_flange_continuous_T_and_L():
    # l0/6 + bw + 6 Df and l0/12 + bw + 3 Df
    assert flange.effective_flange("T", 300, 120, 4200) == pytest.approx(700 + 300 + 720)
    assert flange.effective_flange("L", 300, 120, 4200) == pytest.approx(350 + 300 + 360)


def test_effective_flange_isolated():
    k = 3000 / (3000 / 300 + 4)                                   # 214.2857
    assert flange.effective_flange("T", 300, 120, 3000, isolated=True) == pytest.approx(k + 300)
    assert flange.effective_flange("L", 300, 120, 3000, isolated=True) == pytest.approx(0.5 * k + 300)


def test_effective_flange_half_clear_distance_cap():
    # no cap: 1720; cap = bw + (1000 + 1400)/2 = 1500
    assert flange.effective_flange("T", 300, 120, 4200, clear_left=1000, clear_right=1400) == pytest.approx(1500)
    # a wide spacing does not raise the width above the clause value
    assert flange.effective_flange("T", 300, 120, 4200, clear_left=9000, clear_right=9000) == pytest.approx(1720)
    # an L beam is capped by its one slab side: bw + 500/2
    assert flange.effective_flange("L", 300, 120, 4200, clear_left=500) == pytest.approx(550)
    assert flange.effective_flange("L", 300, 120, 4200, clear_right=500) == pytest.approx(550)
    # a missing neighbour adds no cap; a touching neighbour (clear 0) leaves just the web
    assert flange.effective_flange("L", 300, 120, 4200, clear_left=None) == pytest.approx(1010)
    assert flange.effective_flange("T", 300, 120, 4200, clear_left=0, clear_right=0) == pytest.approx(300)


def test_effective_flange_relations_and_validation():
    for l0 in (1500, 3000, 6000):
        t = flange.effective_flange("T", 250, 100, l0)
        el = flange.effective_flange("L", 250, 100, l0)
        assert t > el > 250
        assert flange.effective_flange("T", 250, 100, l0, isolated=True) > flange.effective_flange(
            "L", 250, 100, l0, isolated=True) > 250
    with pytest.raises(ValueError):
        flange.effective_flange("Z", 300, 120, 4000)
    with pytest.raises(ValueError):
        flange.effective_flange("T", 300, 0, 4000)
    with pytest.raises(ValueError):
        flange.effective_flange("T", 300, 120, 4000, clear_left=-1)


# ---------------------------------------------------------------- limiting moment, Annex G-2.2

def test_mu_lim_flanged_rectangle_when_xumax_inside_flange():
    # Fe415: xu,max = 0.479 d = 239.6 mm; a 300 mm flange contains it
    got = flange.mu_lim_flanged(25, 415, 1000, 300, 300, 500)
    assert got == pytest.approx(is456.mu_lim(25, 415, 1000, 500), rel=1e-12)


def test_mu_lim_flanged_thin_flange_by_hand():
    fck, fy, bf, bw, Df, d = 25.0, 500.0, 1000.0, 300.0, 100.0, 500.0
    xm = 0.0035 / (0.0055 + 0.87 * fy / 200000) * d            # 228.0 mm
    want = 0.36 * fck * bw * xm * (d - 0.42 * xm) + 0.45 * fck * (bf - bw) * Df * (d - Df / 2)
    assert flange.mu_lim_flanged(fck, fy, bf, bw, Df, d) == pytest.approx(want, rel=1e-12)
    assert want == pytest.approx(603.24e6, rel=1e-4)            # hand figure, N.mm


def test_mu_lim_flanged_thick_flange_by_hand():
    fck, fy, bf, bw, Df, d = 25.0, 500.0, 1000.0, 300.0, 150.0, 500.0
    xm = 0.0035 / (0.0055 + 0.87 * fy / 200000) * d
    yf = min(0.15 * xm + 0.65 * Df, Df)                        # 131.7 mm
    want = 0.36 * fck * bw * xm * (d - 0.42 * xm) + 0.45 * fck * (bf - bw) * yf * (d - yf / 2)
    assert flange.mu_lim_flanged(fck, fy, bf, bw, Df, d) == pytest.approx(want, rel=1e-12)
    assert want == pytest.approx(699.14e6, rel=1e-4)


def test_mu_lim_flanged_between_web_and_full_width_rectangles():
    for fy in (415, 500):
        for name, s in SECTIONS.items():
            m = flange.mu_lim_flanged(FCK, fy, s["bf"], s["bw"], s["Df"], s["d"])
            assert is456.mu_lim(FCK, fy, s["bw"], s["d"]) < m <= is456.mu_lim(FCK, fy, s["bf"], s["d"])


def test_mu_lim_flanged_grows_with_flange_thickness():
    prev = 0.0
    for Df in (40, 60, 80, 100, 120, 150, 200, 260):
        m = flange.mu_lim_flanged(FCK, 500, 1000, 300, Df, 500)
        assert m > prev
        prev = m


# ---------------------------------------------------------------- hand-checked moments of resistance

HAND = {      # Annex G-2.2 by hand for fck 25, fy 500: (section, tension steel mm2, xu mm, moment N.mm)
    "in-flange": (1500.0, 72.5, 306.4e6),       # xu = 0.87 fy Ast/(0.36 fck bf); M = 0.87 fy Ast (d - 0.42 xu)
    "thin Df/d=0.2": (2500.0, 111.1, 490.4e6),  # (T - 0.45 fck (bf-bw) Df)/(0.36 fck bw) = 111.1
    "thick Df/d=0.3": (3300.0, 172.0, 624.3e6),
}


@pytest.mark.parametrize("name", list(SECTIONS))
def test_capacity_by_hand_and_by_numerical_integration(name):
    s = SECTIONS[name]
    ast, xu_hand, m_hand = HAND[name]
    assert ast == s["ast"]
    m = flange.moment_capacity_flanged(ast, 0.0, FCK, 500, s["bf"], s["bw"], s["Df"], s["d"], 50.0)
    assert m == pytest.approx(m_hand, rel=3e-3)                 # the hand figures are to 4 digits
    m_num, xu_num = oracle_capacity(ast, FCK, 500, s["bf"], s["bw"], s["Df"], s["d"])
    # block integration vs the Annex G block: the neutral axis moves by up to ~16 % in the thin-flange step
    # (the code's outstand is a plateau 0.45 fck deep over all of Df), the moment by under 1 %
    assert xu_num == pytest.approx(xu_hand, rel=0.20)
    assert m == pytest.approx(m_num, rel=0.01)                  # measured 0.05-0.2 %


@pytest.mark.parametrize("fy", [415, 500])
def test_capacity_against_integration_grid(fy):
    worst = 0.0
    xm_ratio = is456.xu_max_ratio(fy)
    for name, s in SECTIONS.items():
        for frac in np.linspace(0.12, 0.95, 12):
            # tension steel that puts the Annex G neutral axis at frac * xu,max (rectangle rule, always valid)
            ast = 0.36 * FCK * s["bf"] * frac * xm_ratio * s["d"] / (0.87 * fy) * 0.8
            m = flange.moment_capacity_flanged(ast, 0.0, FCK, fy, s["bf"], s["bw"], s["Df"], s["d"], 50.0)
            m_num, xu = oracle_capacity(ast, FCK, fy, s["bf"], s["bw"], s["Df"], s["d"])
            if xu > xm_ratio * s["d"]:
                continue
            worst = max(worst, abs(m / m_num - 1))
    assert worst < 0.01                                       # measured 0.34 % (fy 415, in-flange, xu near Df)


def test_capacity_edge_cases():
    s = SECTIONS["thin Df/d=0.2"]
    assert flange.moment_capacity_flanged(0.0, 0.0, FCK, 500, s["bf"], s["bw"], s["Df"], s["d"], 50) == 0.0
    # a rectangle (bf = bw, or a flange as deep as the beam) is the rectangular capacity
    assert flange.moment_capacity_flanged(1200, 0, FCK, 500, 300, 300, 100, 500, 50) == pytest.approx(
        is456.moment_capacity(1200, 0, FCK, 500, 300, 500, 50), rel=1e-12)
    assert flange.moment_capacity_flanged(1200, 300, FCK, 500, 800, 300, 520, 500, 50) == pytest.approx(
        is456.moment_capacity(1200, 300, FCK, 500, 800, 500, 50), rel=1e-12)


def test_capacity_monotonic_and_continuous_in_steel():
    """Through the in-flange / step / web transitions the capacity never falls and never jumps: the elasticity
    (relative change of moment over relative change of steel) stays near 1 (it would be huge at a jump)."""
    for name, s in SECTIONS.items():
        prev = None
        top = 0.0
        for ast in np.linspace(200, 3600, 341):
            m = flange.moment_capacity_flanged(ast, 0.0, FCK, 500, s["bf"], s["bw"], s["Df"], s["d"], 50.0)
            if prev is not None:
                assert m >= prev[1] - 1.0, (name, ast)
                top = max(top, (m / prev[1] - 1) / (ast / prev[0] - 1))
            prev = (ast, m)
        assert top < 3.0, (name, top)


# ---------------------------------------------------------------- design

@pytest.mark.parametrize("fy", [415, 500])
def test_design_inside_flange_equals_rectangle_at_flange_width(fy):
    s = SECTIONS["in-flange"]
    m_flange_limit = 0.36 * FCK * s["bf"] * s["Df"] * (s["d"] - 0.42 * s["Df"])
    for mu in np.linspace(0.05, 0.98, 12) * m_flange_limit:
        r = flange.design_flexure_flanged(mu, FCK, fy, s["bf"], s["bw"], s["Df"], s["d"], 50.0)
        ref = is456.design_flexure(mu, FCK, fy, s["bf"], s["d"], 50.0)
        assert r.ast == pytest.approx(ref.ast, rel=1e-12)
        assert r.asc == 0.0 and not r.doubly


def test_design_xu_max_inside_flange_is_the_rectangle():
    r = flange.design_flexure_flanged(500e6, 25, 415, 1000, 300, 300, 500, 50)
    ref = is456.design_flexure(500e6, 25, 415, 1000, 500, 50)
    assert (r.ast, r.asc, r.doubly) == pytest.approx((ref.ast, ref.asc, ref.doubly))
    assert r.mu_lim == pytest.approx(is456.mu_lim(25, 415, 1000, 500))


def test_design_degenerate_rectangles():
    ref = is456.design_flexure(120e6, 25, 500, 300, 500, 50)
    for bf, Df in ((300.0, 100.0), (200.0, 100.0), (900.0, 500.0)):   # bf <= bw (clamped to bw), or Df >= d
        bw = 300.0
        want = is456.design_flexure(120e6, 25, 500, max(bf, bw), 500, 50)
        got = flange.design_flexure_flanged(120e6, 25, 500, bf, bw, Df, 500, 50)
        assert got.ast == pytest.approx(want.ast, rel=1e-12)
    assert flange.design_flexure_flanged(120e6, 25, 500, 300, 300, 100, 500, 50).ast == pytest.approx(ref.ast)


@pytest.mark.parametrize("fy", [415, 500])
def test_design_round_trip_over_the_whole_range(fy):
    """Capacity of the designed steel is Mu (to the 0.2 % of the code's own closed form for Ast in
    is456.ast_singly) up to 1 % over, from tiny moments through the step and into doubly reinforced."""
    lo_all, hi_all = 0.0, 0.0
    for name, s in SECTIONS.items():
        mlim = flange.mu_lim_flanged(FCK, fy, s["bf"], s["bw"], s["Df"], s["d"])
        for mu in np.linspace(0.03, 1.45, 90) * mlim:
            r = flange.design_flexure_flanged(mu, FCK, fy, s["bf"], s["bw"], s["Df"], s["d"], 50.0)
            cap = flange.moment_capacity_flanged(r.ast, r.asc, FCK, fy, s["bf"], s["bw"], s["Df"], s["d"], 50.0)
            lo_all, hi_all = min(lo_all, cap / mu - 1), max(hi_all, cap / mu - 1)
            assert -0.003 <= cap / mu - 1 <= 0.01, (name, fy, mu / mlim, cap / mu - 1)
    assert lo_all > -0.003 and hi_all < 0.01


def test_design_beyond_limit_is_doubly_reinforced_at_the_flanged_limit():
    for name, s in SECTIONS.items():
        mlim = flange.mu_lim_flanged(FCK, 500, s["bf"], s["bw"], s["Df"], s["d"])
        below = flange.design_flexure_flanged(0.999 * mlim, FCK, 500, s["bf"], s["bw"], s["Df"], s["d"], 50.0)
        above = flange.design_flexure_flanged(1.2 * mlim, FCK, 500, s["bf"], s["bw"], s["Df"], s["d"], 50.0)
        assert not below.doubly and below.asc == 0.0
        assert above.doubly and above.asc > 0.0 and above.mu_lim == pytest.approx(mlim)
        assert above.ast > below.ast


def test_design_steel_is_continuous_and_increasing_in_moment():
    for name, s in SECTIONS.items():
        mlim = flange.mu_lim_flanged(FCK, 500, s["bf"], s["bw"], s["Df"], s["d"])
        prev, top = None, 0.0
        for mu in np.linspace(0.05, 1.6, 801) * mlim:
            r = flange.design_flexure_flanged(mu, FCK, 500, s["bf"], s["bw"], s["Df"], s["d"], 50.0)
            if prev is not None:
                assert r.ast >= prev[1] - 1e-6, (name, mu / mlim)
                top = max(top, (r.ast / prev[1] - 1) / (mu / prev[0] - 1))
            prev = (mu, r.ast)
        assert top < 3.0, (name, top)      # a jump in steel would show as an elasticity of tens


def test_design_against_integration_oracle():
    """Steel designed for the moment that numerical integration gives for a known Ast comes back within 3 %."""
    worst = 0.0
    for name, s in SECTIONS.items():
        for ast in (s["ast"] * f for f in (0.6, 0.8, 1.0, 1.1)):
            m_num, xu = oracle_capacity(ast, FCK, 500, s["bf"], s["bw"], s["Df"], s["d"])
            if xu > is456.xu_max_ratio(500) * s["d"]:
                continue
            r = flange.design_flexure_flanged(m_num, FCK, 500, s["bf"], s["bw"], s["Df"], s["d"], 50.0)
            worst = max(worst, abs(r.ast / ast - 1))
    assert worst < 0.03


def test_flanged_steel_never_more_than_rectangle_of_web_width():
    """The flange can only help: tension steel is below the bw-wide rectangle's wherever that rectangle is
    singly reinforced, and the total steel (tension + compression) is below it everywhere. Above its limit the
    doubly reinforced rectangle's *tension* steel can be 1-3 % lower (its compression steel sits higher
    than the flange's centroid, a longer lever arm), see the module docstring."""
    worst_tension = 0.0
    for fy in (415, 500):
        for name, s in SECTIONS.items():
            mlim_w = is456.mu_lim(FCK, fy, s["bw"], s["d"])
            mlim_f = flange.mu_lim_flanged(FCK, fy, s["bf"], s["bw"], s["Df"], s["d"])
            for mu in np.linspace(0.02, 1.6, 200) * mlim_f:
                f = flange.design_flexure_flanged(mu, FCK, fy, s["bf"], s["bw"], s["Df"], s["d"], 50.0)
                r = is456.design_flexure(mu, FCK, fy, s["bw"], s["d"], 50.0)
                assert f.ast + f.asc <= r.ast + r.asc + 1e-6, (name, fy, mu)
                if mu <= mlim_w:
                    assert f.ast <= r.ast + 1e-6, (name, fy, mu)
                else:
                    worst_tension = max(worst_tension, f.ast / r.ast - 1)
                # and no less than the rectangle that is as wide as the flange (is456.ast_singly's closed
                # form drops the 1.015 of the lever arm, so it can read up to ~0.3 % low itself)
                if mu <= mlim_f:
                    ref = is456.design_flexure(mu, FCK, fy, s["bf"], s["d"], 50.0)
                    assert f.ast >= ref.ast * 0.995 - 1e-6
    assert worst_tension < 0.03


# ---------------------------------------------------------------- against the polygon section kernel

def test_formula_against_kernel_over_a_grid():
    """Annex G capacity vs strain compatibility on the T polygon, 3 sections x 2 steels x singly and doubly
    reinforced. Measured maximum gap is recorded in the assertion bound's comment."""
    worst, where = 0.0, None
    for fy in (415, 500):
        for name, s in SECTIONS.items():
            D = s["d"] + 50.0
            mlim = flange.mu_lim_flanged(FCK, fy, s["bf"], s["bw"], s["Df"], s["d"])
            for frac in (0.15, 0.4, 0.7, 0.9, 1.0, 1.2, 1.45):
                mu = frac * mlim
                r = flange.design_flexure_flanged(mu, FCK, fy, s["bf"], s["bw"], s["Df"], s["d"], 50.0)
                m = flange.moment_capacity_flanged(r.ast, r.asc, FCK, fy, s["bf"], s["bw"], s["Df"], s["d"], 50.0)
                mk = kernel_capacity(r.ast, r.asc, FCK, fy, s["bf"], s["bw"], s["Df"], s["d"], 50.0, D)
                gap = m / mk - 1
                if abs(gap) > abs(worst):
                    worst, where = gap, (name, fy, frac)
    assert abs(worst) < 0.015, (worst, where)             # measured 0.56 % over 1392 designs (fck 20-40, fy 415/500)


def test_kernel_agrees_inside_the_flange_step():
    """The thin-flange step (xu just over Df) is where the two formulas differ most: stays within 1 % (0.13 %)."""
    s = SECTIONS["thin Df/d=0.2"]
    D = s["d"] + 50
    worst = 0.0
    for ast in np.linspace(1700, 2400, 29):
        m = flange.moment_capacity_flanged(ast, 0.0, FCK, 500, s["bf"], s["bw"], s["Df"], s["d"], 50.0)
        mk = kernel_capacity(ast, 0.0, FCK, 500, s["bf"], s["bw"], s["Df"], s["d"], 50.0, D)
        worst = max(worst, abs(m / mk - 1))
    assert worst < 0.01


def test_capacity_with_compression_steel_matches_kernel():
    s = SECTIONS["thick Df/d=0.3"]
    D = s["d"] + 50
    for asc in (300.0, 900.0):
        m = flange.moment_capacity_flanged(3900.0, asc, FCK, 500, s["bf"], s["bw"], s["Df"], s["d"], 50.0)
        mk = kernel_capacity(3900.0, asc, FCK, 500, s["bf"], s["bw"], s["Df"], s["d"], 50.0, D)
        assert m == pytest.approx(mk, rel=0.03)
