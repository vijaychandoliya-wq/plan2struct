"""Lintels over wall openings (phase F2): the load on a lintel, its design, and the sample's lintel schedule."""
import json
import math

import numpy as np
import pytest

from p2s.codes import is456
from p2s.design import lintels

UNIT, RCC = 20.0, 25.0
FCK, FY, COVER = 25.0, 500.0, 30.0
SQ3 = math.sqrt(3.0)


# ------------------------------------------------------------------------------------------ the load
def _masonry_area(span, h_m):
    """Area (m2) of the masonry inside the 60 degree triangle on the opening, clipped at height h_m."""
    peak = SQ3 / 2 * span
    if h_m >= peak:
        return span * peak / 2
    return h_m * (span - h_m / SQ3)


@pytest.mark.parametrize("span,h_m", [(1.5, 0.35), (1.5, 2.0), (1.0, 0.2), (3.0, 1.0), (3.0, 3.0)])
def test_the_masonry_load_is_the_clipped_triangle(span, h_m):
    b, D, bearing = 0.23, 0.15, 0.25
    s, w, L = lintels.load_profile(span, h_m, UNIT, b, D, bearing)
    masonry = np.trapezoid(w - RCC * b * D, s)
    assert masonry == pytest.approx(UNIT * b * _masonry_area(span, h_m), rel=2e-3)
    assert L == pytest.approx(span + bearing)
    # the self weight runs the full length between the support centres
    assert np.trapezoid(np.full_like(s, RCC * b * D), s) == pytest.approx(RCC * b * D * L)
    assert w[0] == pytest.approx(RCC * b * D) and w[-1] == pytest.approx(RCC * b * D)      # nothing over the bearings


def test_the_load_is_symmetric_about_the_middle():
    s, w, L = lintels.load_profile(2.0, 1.0, UNIT, 0.23, 0.2, 0.3)
    assert np.allclose(w, w[::-1], rtol=1e-9, atol=1e-9)


def test_moment_of_a_full_triangle_and_self_weight_by_closed_form():
    span, b, D, bearing = 1.5, 0.23, 0.15, 0.25
    h_m = 2.0                                               # above the triangle's apex (1.30 m): a full triangle
    s, w, L = lintels.load_profile(span, h_m, UNIT, b, D, bearing, n=2000)
    m, v, ra, total = lintels.forces(s, w, L, face=0.0)
    w_peak = UNIT * b * SQ3 / 2 * span
    tri = w_peak * span / 2                                  # kN
    # triangle: half of it each side, its centroid a/6 from the middle; self weight wL^2/8
    m_exact = (tri / 2) * (L / 2 - span / 6) + RCC * b * D * L ** 2 / 8
    assert m == pytest.approx(m_exact, rel=2e-4)
    assert ra == pytest.approx((tri + RCC * b * D * L) / 2, rel=1e-6)
    assert total == pytest.approx(tri + RCC * b * D * L, rel=1e-6)
    assert v == pytest.approx(ra, rel=1e-9)                  # shear at the support centre is the reaction


def test_the_moment_at_the_middle_is_the_first_moment_of_half_the_load():
    # for a symmetric load, M(mid) = integral over the left half of q(s) s ds
    s, w, L = lintels.load_profile(2.4, 0.6, UNIT, 0.23, 0.25, 0.3, n=4000)
    m, *_ = lintels.forces(s, w, L, face=0.0)
    half = s <= L / 2
    assert m == pytest.approx(np.trapezoid((w * s)[half], s[half]), rel=1e-3)


# ------------------------------------------------------------------------------------------ one lintel
def test_a_light_lintel_takes_the_smallest_section_and_passes():
    r = lintels.design_lintel(1.2, 0.23, 0.6, UNIT, FCK, FY, COVER)
    assert r["status"] == "ok" and r["D"] == 150.0 and r["b"] == 230.0
    assert r["ast_prov"] >= r["ast_req"] >= 0.85 * r["b"] * r["d"] / FY - 1e-9      # at least the minimum steel
    assert r["Mu"] <= r["mu_lim"]
    assert r["bottom"][0] >= 2
    assert r["defl"]["actual"] <= r["defl"]["allowed"]
    assert r["bearing_stress"] <= lintels.MASONRY_BEARING


def test_the_design_recomputes_from_its_own_numbers():
    r = lintels.design_lintel(2.4, 0.23, 1.2, UNIT, FCK, FY, COVER)
    assert r["status"] == "ok"
    b, d = r["b"], r["d"]
    assert r["ast_req"] == pytest.approx(max(is456.ast_singly(r["Mu"] * 1e6, FCK, FY, b, d), 0.85 * b * d / FY), rel=1e-9)
    n, dia = r["bottom"]
    assert r["ast_prov"] == pytest.approx(n * math.pi * dia ** 2 / 4)
    assert r["pt"] == pytest.approx(100 * r["ast_prov"] / (b * d))
    # shear: tau_v from the factored shear a distance d from the support face
    assert r["stirrup"]["tv"] == pytest.approx(r["Vu"] * 1e3 / (b * d), rel=1e-9)
    # factored moment is 1.5 times the service moment from the same load
    s, w, L = lintels.load_profile(r["span"] / 1000, r["h_masonry"] / 1000, UNIT, b / 1000, r["D"] / 1000, r["bearing"] / 1000)
    m, *_ = lintels.forces(s, w, L, 0.0)
    assert r["Mu"] == pytest.approx(1.5 * m, rel=1e-9)


def test_more_masonry_makes_a_deeper_or_stronger_lintel():
    light = lintels.design_lintel(2.4, 0.23, 0.4, UNIT, FCK, FY, COVER)
    heavy = lintels.design_lintel(2.4, 0.23, 1.8, UNIT, FCK, FY, COVER)
    assert heavy["Mu"] > light["Mu"]
    assert heavy["ast_req"] >= light["ast_req"] and heavy["D"] >= light["D"]


def test_a_thin_wall_gets_a_thin_lintel_with_bars_that_fit():
    r = lintels.design_lintel(1.0, 0.115, 0.5, UNIT, FCK, FY, COVER)
    assert r["status"] == "ok" and r["b"] == 115.0
    n, dia = r["bottom"]
    assert n == 2                                             # two bars is all a 115 mm wall holds


def test_a_lintel_cannot_be_deeper_than_the_wall_above_the_opening():
    r = lintels.design_lintel(8.0, 0.23, 0.2, UNIT, FCK, FY, COVER)
    assert r["status"] == "fail" and r["D"] <= 200.0
    assert r["fail"]


def test_a_long_span_is_flagged_not_hidden():
    r = lintels.design_lintel(3.4, 0.23, 1.0, UNIT, FCK, FY, COVER)
    assert r["status"] == "ok"
    texts = [c["text"] for c in lintels._checks(r, FCK, FY) if c.get("warn")]
    assert texts and "long for a lintel" in texts[0]


# ------------------------------------------------------------------------------------------ the sample
@pytest.fixture(scope="module")
def job():
    from p2s.pipeline import run
    from pathlib import Path
    return run(str(Path(__file__).resolve().parents[2] / "samples" / "g4-residential"), log=lambda *a: None)


def test_every_opening_with_masonry_above_it_has_a_lintel(job):
    model = job.model
    expected = 0
    for li, lv in enumerate(model.levels):
        plan = job.project.plans.get(lv.sheet_above) if lv.sheet_above else None
        if plan is None or lv.kind == "roof":
            continue
        for w in plan.walls:
            horiz = w.horizontal
            coord = w.y1 if horiz else w.x1
            g0 = min(w.x1, w.x2) if horiz else min(w.y1, w.y2)
            for o in w.openings:
                if o.end - o.start <= 0.1:
                    continue
                above = lv.storey_height_above - lintels._depth_above(model, li, horiz, coord, g0 + (o.start + o.end) / 2) - o.head
                expected += above >= lintels.D_STEPS[0] - 1e-9
    assert expected > 0
    assert sum(len(l["levels"]) for l in job.lintels) == expected
    assert [l["id"] for l in job.lintels] == [f"L{i}" for i in range(1, len(job.lintels) + 1)]


def test_the_sample_lintels_pass_and_sit_on_their_walls(job):
    assert job.lintels and all(l["status"] == "ok" for l in job.lintels)
    for l in job.lintels:
        x0, y0, x1, y1 = l["line"]
        wx1, wy1, wx2, wy2 = l["wall"]
        assert math.hypot(x1 - x0, y1 - y0) == pytest.approx(l["span"] / 1000, abs=1e-9)
        assert min(wx1, wx2) - 1e-9 <= min(x0, x1) and max(x0, x1) <= max(wx1, wx2) + 1e-9
        assert min(wy1, wy2) - 1e-9 <= min(y0, y1) and max(y0, y1) <= max(wy1, wy2) + 1e-9
        assert l["b"] == max(l["wall_t"], 115.0)
        assert l["ast_prov"] >= l["ast_req"] and l["Mu"] <= l["mu_lim"] and l["levels"]
        assert all(c["ok"] for c in l["checks"] if not c.get("warn"))
        assert l["checks"][0]["text"].startswith("clear span")


def test_the_results_carry_the_lintels_and_count_them(job):
    from p2s.outputs import results_json
    r = json.loads(json.dumps(results_json.build(job)))
    assert len(r["lintels"]) == len(job.lintels)
    assert r["summary"]["counts"]["lintels"] == len(job.lintels)
    assert r["summary"]["fails"]["lintels"] == 0
    first = r["lintels"][0]
    assert {"id", "levels", "span", "b", "D", "text", "checks", "status", "Mu", "Vu", "line"} <= set(first)
