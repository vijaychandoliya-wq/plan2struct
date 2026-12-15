"""Bored pile capacity and shaft design (design/pile.py, IS 2911 Part 1/Sec 2:2010).

The closed forms below are worked by hand from Annex B and C; the factors read from the standard's figures (Nq, alpha,
the depth of fixity) are checked at the points they were read at and for their trend, not for the third digit.
"""
import math

import numpy as np
import pytest

from p2s.design import pile as pl

SAND = [{"t": 30, "kind": "granular", "phi": 30, "gamma": 10}]
CLAY = [{"t": 30, "kind": "cohesive", "c": 30, "gamma": 8}]


def _profile(raw):
    return pl.Profile(pl.parse_layers(raw))


# ------------------------------------------------------------------------------------------------ the soil data
@pytest.mark.parametrize("raw, why", [
    ([{"t": 3, "kind": "rock", "phi": 30, "gamma": 18}], "granular or cohesive"),
    ([{"t": 0, "kind": "granular", "phi": 30, "gamma": 18}], "thickness"),
    ([{"t": 3, "kind": "granular", "gamma": 18}], "phi"),
    ([{"t": 3, "kind": "granular", "phi": 55, "gamma": 18}], "phi"),
    ([{"t": 3, "kind": "cohesive", "gamma": 18}], "undrained"),
    ([{"t": 3, "kind": "cohesive", "c": 40, "gamma": 0}], "gamma"),
    ([{"t": "thick", "kind": "cohesive", "c": 40, "gamma": 18}], "not a number"),
    (["clay"], "not an object"),
])
def test_bad_soil_data_is_refused_saying_what_is_wrong(raw, why):
    with pytest.raises(ValueError, match=why):
        pl.parse_layers(raw)


def test_an_spt_value_stands_in_for_the_friction_angle():
    (ly,) = pl.parse_layers([{"t": 4, "kind": "granular", "N": 25, "gamma": 18}])
    assert ly.N == 25 and ly.kind == "granular"


def test_the_profile_finds_layers_and_effective_stress():
    p = _profile([{"t": 2, "kind": "cohesive", "c": 40, "gamma": 8}, {"t": 3, "kind": "granular", "phi": 32, "gamma": 10}])
    assert p.index(1.0) == 0 and p.index(2.0) == 1 and p.index(100.0) == 1            # the last layer runs on
    assert p.sigma(1.0) == pytest.approx(8.0)
    assert p.sigma(2.0) == pytest.approx(16.0)
    assert p.sigma(4.0) == pytest.approx(16.0 + 20.0)
    assert p.sigma(10.0) == pytest.approx(16.0 + 80.0)                                # the last layer runs on at its own weight


# ------------------------------------------------------------------------------------------------ figures and factors
def test_nq_is_the_figure_at_the_points_read_and_rises_with_phi():
    for phi, v in ((25, 10), (30, 19.5), (35, 50), (40, 120), (45, 345)):
        assert pl.nq(phi) == pytest.approx(v, rel=1e-6)
    vals = [pl.nq(p) for p in range(20, 46)]
    assert vals == sorted(vals) and pl.nq(20) >= 1.0
    assert pl.nq(50) == pl.nq(45)                                                       # not extrapolated


def test_n_gamma_is_vesic_with_the_value_checked_at_35_degrees():
    assert pl.n_gamma(35) == pytest.approx(48.03, abs=0.05)
    assert pl.n_gamma(30) == pytest.approx(22.40, abs=0.05)


def test_alpha_is_one_in_soft_clay_and_falls_with_cohesion():
    assert pl.alpha(0) == 1.0 and pl.alpha(40) == 1.0
    vals = [pl.alpha(c) for c in (50, 75, 100, 150, 200, 300)]
    assert vals == sorted(vals, reverse=True) and all(0.2 < v < 1.0 for v in vals)
    assert pl.alpha(60) == pytest.approx(0.724, abs=0.01)


def test_critical_depth_runs_from_15_to_20_diameters():
    assert pl.critical_factor(25) == 15 and pl.critical_factor(30) == 15
    assert pl.critical_factor(35) == pytest.approx(17.5) and pl.critical_factor(45) == 20


# ------------------------------------------------------------------------------------------------ capacity (Annex B)
def test_cohesive_capacity_is_annex_b2_by_hand():
    """Qu = Ap Nc cu + alpha cu As, alpha = 1 below 40 kPa."""
    Dp, L, cu = 0.5, 10.0, 30.0
    c = pl.static_capacity(_profile(CLAY), Dp, L)
    Ap = math.pi * Dp ** 2 / 4
    assert c["Qb"] == pytest.approx(Ap * 9.0 * cu, rel=1e-9)
    assert c["Qs"] == pytest.approx(1.0 * cu * math.pi * Dp * L, rel=1e-9)
    assert c["Qu"] == pytest.approx(c["Qb"] + c["Qs"]) and c["Qsafe"] == pytest.approx(c["Qu"] / 2.5)
    assert c["tip_basis"] == "B-2" and c["fos"] == 2.5


def test_granular_capacity_is_annex_b1_with_the_overburden_held_at_the_critical_depth():
    """Qu = Ap (0.5 D gamma Ngamma + PD Nq) + sum K PD tan(delta) As, PD constant below 15 D for phi 30."""
    Dp, L, phi, g = 0.45, 12.0, 30.0, 10.0
    c = pl.static_capacity(_profile(SAND), Dp, L)
    Ap, zc = math.pi * Dp ** 2 / 4, 15 * Dp
    tip = Ap * (0.5 * Dp * g * pl.n_gamma(phi) + g * min(L, zc) * pl.nq(phi))
    z = np.linspace(0, L, 24001)[:-1] + L / 48000
    friction = float(np.sum(g * np.minimum(z, zc)) * (L / 24000)) * pl.K_BORED * math.tan(math.radians(phi)) * math.pi * Dp
    assert c["Qb"] == pytest.approx(tip, rel=1e-9)
    assert c["Qs"] == pytest.approx(friction, rel=0.01)                                 # slices of 0.5 m against a fine integral
    assert c["tip_basis"] == "B-1" and c["Qsafe"] == pytest.approx(c["Qu"] / 2.5)


def test_capacity_grows_with_length_and_diameter():
    p = _profile(SAND)
    q = [pl.static_capacity(p, 0.45, L)["Qsafe"] for L in (6, 9, 12, 18, 24)]
    assert q == sorted(q)
    d = [pl.static_capacity(p, Dp, 12)["Qsafe"] for Dp in (0.4, 0.5, 0.6, 0.9)]
    assert d == sorted(d)


def test_uplift_is_the_friction_and_the_pile_weight_over_three_ignoring_the_tip():
    for raw in (SAND, CLAY):
        c = pl.static_capacity(_profile(raw), 0.45, 12.0)
        assert c["Tsafe"] == pytest.approx((c["Qs"] + c["W"]) / pl.FOS_UPLIFT)
        assert c["W"] == pytest.approx(pl.W_PILE * math.pi * 0.45 ** 2 / 4 * 12.0)


def test_a_tip_in_sand_under_soft_clay_needs_two_diameters_into_it():
    """B-1 note 6: the tip in granular soil below clay penetrates at least 2 D into the sand, else it does not count."""
    p = _profile([{"t": 10, "kind": "cohesive", "c": 25, "gamma": 8}, {"t": 20, "kind": "granular", "phi": 34, "gamma": 10}])
    short = pl.static_capacity(p, 0.5, 10.5)                                            # 0.5 m (one diameter) into the sand
    deep = pl.static_capacity(p, 0.5, 12.0)                                             # 2 m: four diameters
    assert short["tip_ok"] is False and short["tip_why"] and deep["tip_ok"] is True


def test_the_spt_method_uses_b4_and_caps_the_end_bearing():
    p = _profile([{"t": 30, "kind": "granular", "N": 30, "gamma": 10}])
    c = pl.static_capacity(p, 0.5, 15.0)
    Ap = math.pi * 0.25 / 4
    assert c["tip_basis"] == "B-4"
    assert c["Qb"] == pytest.approx(min(13 * 30 * (15.0 / 0.5), 130 * 30) * Ap, rel=1e-6)   # 13 N (L/B) Ap, at most 130 N Ap
    assert c["Qs"] == pytest.approx(30 * math.pi * 0.5 * 15.0 / 0.50, rel=1e-6)             # N-bar As / 0.50


# ------------------------------------------------------------------------------------------------ lateral load (Annex C)
def test_a_sand_pile_is_the_equivalent_cantilever_with_t_from_nh():
    lat = pl.lateral(_profile(SAND), 0.45, 12.0, 25.0, "fixed")
    EI = pl.pile_ei(0.45, 25.0)
    assert EI == pytest.approx(5000 * math.sqrt(25.0) * 1e3 * math.pi * 0.45 ** 4 / 64, rel=1e-9)
    assert lat["factor"] == "T" and lat["family"] == "sand"
    assert lat["stiffness"] == pytest.approx((EI / lat["nh"]) ** 0.2, rel=1e-9)
    assert lat["behaviour"] == "long"                                                   # 12 m against 4 T = 8.8 m
    # deflection y = H zf^3 / (12 EI) for a fixed head with the load at the ground: H for 5 mm follows
    assert lat["y_per_kN"] == pytest.approx(lat["zf"] ** 3 / (12 * EI) * 1e3, rel=1e-6)
    assert lat["H_allow"] == pytest.approx(pl.Y_ALLOW / lat["y_per_kN"], rel=1e-6)
    assert lat["moment_per_kN"] == pytest.approx(lat["zf"] / 2, rel=1e-6)              # fixed head: H zf / 2


def test_a_free_head_deflects_four_times_as_much_and_carries_twice_the_moment():
    p = _profile(SAND)
    fixed = pl.lateral(p, 0.45, 12.0, 25.0, "fixed")
    free = pl.lateral(p, 0.45, 12.0, 25.0, "free")
    EI = pl.pile_ei(0.45, 25.0)
    assert free["y_per_kN"] == pytest.approx(free["zf"] ** 3 / (3 * EI) * 1e3, rel=1e-6)
    assert free["moment_per_kN"] == pytest.approx(free["zf"], rel=1e-6)
    assert free["H_allow"] < fixed["H_allow"]


def test_a_clay_pile_uses_r_from_the_modulus_of_the_soil_and_stiff_clay_resists_more():
    soft = pl.lateral(_profile([{"t": 30, "kind": "cohesive", "c": 30, "gamma": 8}]), 0.45, 12.0, 25.0, "fixed")
    stiff = pl.lateral(_profile([{"t": 30, "kind": "cohesive", "c": 100, "gamma": 9}]), 0.45, 12.0, 25.0, "fixed")
    assert soft["family"] == "clay" and soft["factor"] == "R"
    EI = pl.pile_ei(0.45, 25.0)
    assert stiff["stiffness"] == pytest.approx((EI / (stiff["K"] * 0.45)) ** 0.25, rel=1e-6)          # R = (EI / K B)^(1/4)
    assert stiff["K"] == pytest.approx(180.0 * 200.0 / 1.5 * 0.3 / 0.45, rel=1e-9)                     # K = (k1 / 1.5) (0.3 / B), k1 = 180 qu
    assert stiff["K"] > soft["K"] and stiff["H_allow"] > soft["H_allow"]


def test_clay_too_soft_for_the_table_gives_no_lateral_resistance():
    lat = pl.lateral(_profile([{"t": 30, "kind": "cohesive", "c": 10, "gamma": 8}]), 0.45, 12.0, 25.0, "fixed")
    assert lat["ok"] is False and lat["why"]                                            # qu < 25 kPa: Table 4 gives none


def test_a_short_stiff_pile_is_called_short():
    lat = pl.lateral(_profile(SAND), 0.9, 3.0, 25.0, "fixed")
    assert lat["behaviour"] == "short"


# ------------------------------------------------------------------------------------------------ the shaft
def test_layouts_are_even_bar_counts_of_six_or_more_within_the_steel_limits():
    got = list(pl.layouts(450))
    assert got and all(n >= 6 and n % 2 == 0 for n, _ in got)
    area = math.pi * 450 ** 2 / 4
    bars = {12: 113.1, 16: 201.1, 20: 314.2, 25: 490.9, 32: 804.2}
    for n, dia in got:
        assert pl.MIN_STEEL * area - 1 <= n * bars[dia] <= pl.MAX_STEEL * area + 1      # 0.4 to 4 % (6.11.1)
        gap = (math.pi * (450 - 2 * (pl.COVER + 8 + dia / 2)) / n) - dia
        assert gap >= pl.MIN_CLEAR - 1e-6
    sizes = [n * bars[dia] for n, dia in got]
    assert sizes == sorted(sizes)                                                       # lightest first


def test_a_light_load_takes_the_minimum_steel():
    s = pl.design_shaft(450, 25.0, 500.0, np.array([900.0, 400.0]), np.array([30.0, 10.0]))
    assert (s["n"], s["dia"]) == (6, 12) and s["p"] >= pl.MIN_STEEL and s["util"] < 1.0
    assert s["links"] == {"dia": 8, "pitch": 150}                                       # 6.11.4


def test_a_heavier_load_takes_more_steel_and_an_impossible_one_none():
    light = pl.design_shaft(450, 25.0, 500.0, np.array([900.0]), np.array([30.0]))
    heavy = pl.design_shaft(450, 25.0, 500.0, np.array([2600.0]), np.array([120.0]))
    assert heavy is not None and heavy["asc"] > light["asc"] and heavy["util"] <= 1.0
    assert pl.design_shaft(450, 25.0, 500.0, np.array([9000.0]), np.array([30.0])) is None


def test_the_pile_concrete_is_at_least_m25_and_the_footing_grade_when_that_is_higher():
    class B:
        fck_footing = 30.0
    assert pl.fck_pile(B) == 30.0

    class C:
        fck_footing = 20.0
    assert pl.fck_pile(C) == 25.0                                                       # 7.3.3
