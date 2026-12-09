"""Code functions against values printed in the IS codes (tolerances cover table rounding)."""
import math

import pytest

from p2s.codes import is456, is1893, is13920


@pytest.mark.parametrize("pt,expected", [(0.15, 0.28), (0.5, 0.48), (1.0, 0.62), (2.0, 0.79), (3.0, 0.82)])
def test_tau_c_m20_table_19(pt, expected):
    assert is456.tau_c(pt, 20) == pytest.approx(expected, abs=0.011)


def test_tau_c_m25_row():
    assert is456.tau_c(1.0, 25) == pytest.approx(0.64, abs=0.011)


def test_xu_max_and_mu_lim_fe500():
    assert is456.xu_max_ratio(500) == pytest.approx(0.46, abs=0.006)
    assert is456.mu_lim(25, 500, 1.0, 1.0) / 25 == pytest.approx(0.133, abs=0.002)   # 0.133 fck b d^2


def test_development_length_fe500_m25():
    # tau_bd = 1.4 x 1.6 for deformed bars; Ld = 0.87 fy phi / (4 tau_bd)
    assert is456.development_length(12, 500, 25) == pytest.approx(0.87 * 500 * 12 / (4 * 2.24), rel=1e-3)
    assert is456.lap_length_tension(12, 500, 25) >= 30 * 12


@pytest.mark.parametrize("factor", [0.5, 0.9, 1.2, 1.45])
def test_moment_capacity_round_trips_design(factor):
    b, d, dc, fck, fy = 300.0, 500.0, 50.0, 25.0, 500.0
    mu = factor * is456.mu_lim(fck, fy, b, d)
    r = is456.design_flexure(mu, fck, fy, b, d, dc)
    # singly: IS 456 G-1.1(b) closed form vs the 0.36/0.42 stress block differ by < 0.5 %
    assert is456.moment_capacity(r.ast, r.asc, fck, fy, b, d, dc) == pytest.approx(mu, rel=5e-3)


def test_singly_capacity_matches_closed_form():
    assert is456.moment_capacity(800, 0, 25, 500, 250, 450, 50) == pytest.approx(
        is456.moment_capacity_singly(800, 25, 500, 250, 450), rel=1e-6)


@pytest.mark.parametrize("pt", [0.1, 0.3, 0.8, 1.5, 3.0])
@pytest.mark.parametrize("fs", [120, 190, 240, 290])
def test_kt_tension_positive_and_bounded(pt, fs):
    kt = is456.kt_tension(pt, fs)
    assert 0 < kt <= 2.0


def test_spectrum_type_ii():
    assert is1893.sa_by_g(0.3, 2) == pytest.approx(2.5)
    assert is1893.sa_by_g(1.0, 2) == pytest.approx(1.36, abs=0.01)
    assert is1893.sa_by_g(2.0, 2) == pytest.approx(1.36 / 2.0, abs=0.01)
    assert is1893.sa_by_g(5.0, 2) == pytest.approx(0.34, abs=0.005)        # constant beyond 4 s (2016 edition)


def test_ah_and_period():
    assert is1893.ah("III", 1.0, 5.0, 2.5) == pytest.approx(0.04)
    assert is1893.ta_empirical(15.0, 16.0, "infilled") == pytest.approx(0.09 * 15 / math.sqrt(16))


def test_is13920_beam_minimum_steel():
    assert is13920.beam_rho_min(25, 500) == pytest.approx(0.24 * 5 / 500)
    assert is13920.beam_end_hoop_spacing(450, 16) == pytest.approx(min(450 / 4, 6 * 16, 100))


def test_shear_links_are_capped_at_415_mpa():
    # cl 40.4: stirrup strength not taken above 415 N/mm2, so Fe 500 stirrups are designed at 415
    assert is456.stirrup_fy(500) == 415
    assert is456.stirrup_fy(415) == 415
    assert is456.stirrup_fy(250) == 250
    s500 = is456.stirrup_spacing(150e3, 25, 500, 230, 450, 0.5, 100.6)[0]
    s415 = is456.stirrup_spacing(150e3, 25, 415, 230, 450, 0.5, 100.6)[0]
    assert s500 == pytest.approx(s415)


def test_sway_effective_length_not_below_1_2():
    # cl E.1: for a column whose ends can sway, le/l is not taken below 1.2
    assert is456.effective_length_factor(0.05, 0.05, sway=True) == pytest.approx(1.2)
    assert is456.effective_length_factor(0.2, 0.2, sway=True) == pytest.approx(1.2)
    assert is456.effective_length_factor(0.8, 0.8, sway=True) > 1.2     # above the floor the closed form is kept
    # braced columns keep the closed form (no floor): fixed both ends, beams very stiff
    assert is456.effective_length_factor(0.0, 0.0, sway=False) == pytest.approx(0.5)


def test_slab_cover_is_moderate_exposure_table_16():
    from p2s.model import DesignBasis

    assert DesignBasis().cover_slab == 30.0
    assert DesignBasis().cover_beam == 30.0


def test_column_length_uses_shallower_beam_in_each_direction():
    # cl 25.1.3(b): clear height to the underside of the shallower beam framing in each direction
    from types import SimpleNamespace as NS

    from p2s.design.columns import _shallow_depth

    col = NS(x=0.0, y=0.0)
    levels = [NS(name="Plinth", kind="plinth"), NS(name="First", kind="floor")]
    beams = [
        NS(group="floor", horizontal=True, x1=0.0, y1=0.0, x2=4.0, y2=0.0, size=lambda lv: (0.23, 0.60)),
        NS(group="floor", horizontal=True, x1=-4.0, y1=0.0, x2=0.0, y2=0.0, size=lambda lv: (0.23, 0.45)),
        NS(group="floor", horizontal=False, x1=0.0, y1=0.0, x2=0.0, y2=4.0, size=lambda lv: (0.23, 0.50)),
    ]
    model = NS(levels=levels, scheme=NS(beams=beams))
    assert _shallow_depth(model, 0, col, "y") == pytest.approx(0.45)    # X-running beams set the Y-direction length
    assert _shallow_depth(model, 0, col, "x") == pytest.approx(0.50)    # Y-running beam sets the X-direction length
    assert _shallow_depth(model, 0, col) == pytest.approx(0.45)         # shallowest of all
    assert _shallow_depth(model, 0, NS(x=9.0, y=9.0)) is None           # no beam frames into this column
