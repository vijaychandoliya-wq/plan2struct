"""Punching shear geometry and stresses (design/punching.py, IS 456 cl 31.6), phase G4.

The critical section's properties are checked against the closed-form interior and edge column formulas (the ones ACI 318
and the textbooks give, which IS 456 cl 31.6.2 follows: a section d/2 from the column face, the moment shared between
flexure and eccentricity of shear by alpha = 1/(1 + 2/3 sqrt(a1/a2))); the strengths against cl 31.6.3.
"""
import math

import pytest

from p2s.design import punching as pn

ALL = {"NE": True, "NW": True, "SE": True, "SW": True}
C, D = 400.0, 200.0                   # column side and effective depth, mm
RECT = (-C / 2, -C / 2, C / 2, C / 2)


def _free(**kw):
    q = dict(ALL)
    for k, v in kw.items():
        q[k] = v
    return q


# the edge column sits on the free edge at x = -C/2, so the quadrants on its west side have no slab
EDGE = _free(NW=False, SW=False)
CORNER = _free(NW=False, SW=False, SE=False)


def test_an_interior_section_matches_the_closed_form_properties():
    segs = pn.critical_section(RECT, D, ALL)
    p = pn.properties(segs, D)
    c1 = C + D                          # side of the section, mm
    assert p["b0"] == pytest.approx(4 * c1)
    assert p["A"] == pytest.approx(4 * c1 * D)
    assert (p["xc"], p["yc"]) == (pytest.approx(0.0, abs=1e-6), pytest.approx(0.0, abs=1e-6))
    jx = D * c1 ** 3 / 6 + c1 * D ** 3 / 6 + D * c1 * c1 ** 2 / 2          # ACI R8.4.4.2.3
    assert p["Jx"] == pytest.approx(jx, rel=1e-9) and p["Jy"] == pytest.approx(jx, rel=1e-9)
    assert p["cx"] == pytest.approx(c1 / 2) and p["cy"] == pytest.approx(c1 / 2)


def test_an_edge_section_matches_the_closed_form_properties():
    segs = pn.critical_section(RECT, D, EDGE)
    p = pn.properties(segs, D)
    a, w = C + D / 2, C + D             # the two legs out from the free edge, and the side across them
    assert p["b0"] == pytest.approx(2 * a + w)
    xbar = a * a / (2 * a + w)          # centroid from the far leg (the side across the section), mm
    assert p["xc"] == pytest.approx(C / 2 + D / 2 - xbar)
    assert p["cx"] == pytest.approx(a - xbar) and p["cy"] == pytest.approx(w / 2)
    # Jc about the centroidal axis parallel to the free edge (ACI R8.4.4.2.3, edge column)
    jc = D * a ** 3 / 6 + a * D ** 3 / 6 + D * w * xbar ** 2 + 2 * D * a * (a / 2 - xbar) ** 2
    assert p["Jx"] == pytest.approx(jc, rel=1e-9)


def test_a_corner_section_has_two_legs_and_the_centroid_between_them():
    segs = pn.critical_section(RECT, D, CORNER)
    p = pn.properties(segs, D)
    a = C + D / 2
    assert p["b0"] == pytest.approx(2 * a)
    assert p["xc"] == pytest.approx(C / 2 + D / 2 - a / 4) and p["yc"] == pytest.approx(C / 2 + D / 2 - a / 4)


@pytest.mark.parametrize("a1, a2, want", [(1.0, 1.0, 0.6), (4.0, 1.0, 1 / (1 + 2 / 3 * 2)), (1.0, 4.0, 1 / (1 + 2 / 3 * 0.5))])
def test_the_flexural_share_of_the_moment(a1, a2, want):
    assert pn.alpha(a1, a2) == pytest.approx(want)               # cl 31.3.3


def test_gravity_shear_alone_is_v_over_b0_d():
    segs = pn.critical_section(RECT, D, ALL)
    V = 600e3
    st = pn.stress(V, 0.0, 0.0, segs, D, (0.0, 0.0))
    assert st["tau"] == pytest.approx(V / (4 * (C + D) * D))
    assert st["tau_mx"] == 0 and st["tau_my"] == 0


def test_the_moment_adds_the_eccentric_shear_share_about_the_centroid():
    segs = pn.critical_section(RECT, D, ALL)
    V, M = 400e3, 150e6
    st = pn.stress(V, M, 0.0, segs, D, (0.0, 0.0))
    p = pn.properties(segs, D)
    want = V / p["A"] + (1 - pn.alpha(p["a1"], p["a2"])) * M * p["cx"] / p["Jx"]
    assert st["tau"] == pytest.approx(want)
    assert st["tau_mx"] > 0 and st["tau_my"] == 0


def test_at_an_edge_the_shear_acts_off_the_centroid_and_eats_into_a_hogging_moment():
    segs = pn.critical_section(RECT, D, EDGE)
    p = pn.properties(segs, D)
    e = abs(p["xc"])                    # the column centre is e from the centroid
    V = 200e3
    # a hogging moment of exactly V e is cancelled by the shear's own moment about the centroid
    st = pn.stress(V, V * e, 0.0, segs, D, (0.0, 0.0))
    assert st["Mx_c"] == pytest.approx(0.0, abs=1.0)
    st2 = pn.stress(V, 0.0, 0.0, segs, D, (0.0, 0.0))
    assert st2["Mx_c"] == pytest.approx(V * e) and st2["tau_mx"] > 0


def test_square_corner_column_with_equal_moments_is_symmetric():
    segs = pn.critical_section(RECT, D, CORNER)
    st = pn.stress(150e3, 60e6, 60e6, segs, D, (0.0, 0.0))
    assert st["tau_mx"] == pytest.approx(st["tau_my"], rel=1e-9)
    assert st["alpha_x"] == pytest.approx(st["alpha_y"])


@pytest.mark.parametrize("short, long, ks", [(400, 400, 1.0), (400, 800, 1.0), (300, 800, 0.5 + 0.375)])
def test_strength_is_ks_times_a_quarter_root_fck(short, long, ks):
    allowed, tc, tmax = pn.strength(25.0, short, long)
    assert tc == pytest.approx(0.25 * 5.0) and tmax == pytest.approx(1.5 * 1.25)
    assert allowed == pytest.approx(min(ks, 1.0) * tc)                       # cl 31.6.3.1


def test_shear_reinforcement_makes_up_what_the_concrete_cannot_carry():
    V = 800e3
    segs = pn.critical_section(RECT, D, ALL)
    st = pn.stress(V, 0.0, 0.0, segs, D, (0.0, 0.0))
    ks, tc, tmax = pn.strength(25.0, C, C)
    assert ks < st["tau"] < tmax                                              # between the two limits: reinforce
    links = pn.shear_links(V, RECT, D, ALL, 0.02, 25.0, 415.0, st["tau"])
    carry = (st["tau"] - 0.5 * tc) * st["b0"] * D                             # cl 31.6.3.2: the concrete takes 0.5 tau_c
    assert links["carry"] == pytest.approx(carry)
    assert links["Asv"] == pytest.approx(carry / (0.87 * 415.0))
    assert links["lines"] >= 1 and links["reach"] >= D / 2
    assert links["reach"] <= 12 * D                                           # reinforcement stops where the stress is within 0.5 tau_c


def test_the_area_inside_a_perimeter_shrinks_at_a_free_edge():
    full = pn._area_inside(RECT, D / 2, ALL)
    assert full == pytest.approx((C + D) ** 2)
    edge = pn._area_inside(RECT, D / 2, EDGE)
    assert edge == pytest.approx((C + D / 2) * (C + D))                       # only the east side has slab
    assert math.isclose(pn._area_inside(RECT, D / 2, CORNER), (C + D / 2) ** 2)
