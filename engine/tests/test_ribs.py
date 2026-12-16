"""Ribbed (joist) and waffle slabs (design/ribs.py, IS 456 cl 30 and 31.1), phase G5.

The rib formulas are checked against hand calculations (weights by the closed forms, the T section against the rectangular
block formula, shear against tau_v = V / (b d), the solid band against the moment equation it solves); the whole thing
through the pipeline on synthetic buildings (the sample has no ribbed panel), with both solvers and the outputs that follow."""
import json
import math
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from p2s.codes import is456
from p2s.design import ribs
from p2s.doc import ProjectDoc
from p2s.frame import check, errors
from p2s.types import REGISTRY, check_defaults

SAMPLE_DOC = Path(__file__).resolve().parents[2] / "viewer" / "public" / "sample" / "project.json"
BASIS = SimpleNamespace(fck_slab=25.0, fy=500.0, cover_slab=30.0)
RIB = ribs.from_params("oneway", {"bw": 150, "s": 600, "Df": 60})


# ------------------------------------------------------------------------------------------------ the rib itself
def test_defaults_and_the_users_values():
    r = ribs.from_params("oneway", None)
    assert (r["bw"], r["s"], r["df"], r["block"], r["head"]) == (150.0, 600.0, 60.0, 0.0, None)
    w = ribs.from_params("waffle", {"bw": 120, "s": 1000, "Df": "auto", "head": 2400})
    assert (w["bw"], w["s"], w["df"], w["head"]) == (120.0, 1000.0, 75.0, 2400.0)      # "auto" keeps the default


def test_the_rules_of_cl_30_5():
    def bad(D=300.0, **kw):
        return [t for ok, t in ribs.geometry({**RIB, **kw}, D) if not ok]
    assert bad() == []
    assert any("rib width" in t for t in bad(bw=60.0))                                  # at least 65 mm
    assert any("rib spacing" in t for t in bad(s=1600.0))                               # at most 1.5 m
    assert any("rib depth" in t for t in bad(D=360.0, bw=65.0))                         # 300 mm under the topping > 4 x 65 = 260 mm
    assert not any("rib depth" in t for t in bad(D=300.0, bw=65.0))                     # 240 mm is within it
    assert any("topping" in t for t in bad(df=40.0))                                    # at least 50 mm
    assert any("topping" in t for t in bad(s=1200.0, df=60.0))                          # a tenth of the clear spacing: 105 mm


def test_the_rib_depth_rule_is_four_times_the_width():
    rib = {**RIB, "bw": 100.0}
    ok = [ok for ok, t in ribs.geometry(rib, 60.0 + 400.0) if t.startswith("rib depth")]
    assert ok == [True]                                                                  # 400 = 4 x 100, exactly
    ok = [ok for ok, t in ribs.geometry(rib, 60.0 + 401.0) if t.startswith("rib depth")]
    assert ok == [False]
    assert ribs.can_deepen(rib, 60 + 375) and not ribs.can_deepen(rib, 60 + 380)


def test_one_way_weight_by_the_closed_form():
    # topping 60 + ribs 150/600 of (300 - 60): 60 + 240 x 0.25 = 120 mm of concrete
    assert ribs.void_fraction(RIB) == pytest.approx(0.75)
    assert ribs.equiv_depth(RIB, 300.0) == pytest.approx(120.0)
    assert ribs.self_weight(RIB, 300.0) == pytest.approx(25.0 * 0.120)
    assert ribs.self_weight(RIB, 300.0) < 25.0 * 0.300                                  # lighter than the solid slab


def test_filler_blocks_add_their_weight_to_the_pockets_only():
    blocked = {**RIB, "block": 8.0}
    assert ribs.self_weight(blocked, 300.0) == pytest.approx(25.0 * 0.120 + 8.0 * 0.240 * 0.75)


def test_waffle_weight_has_square_pockets():
    w = ribs.from_params("waffle", {"bw": 150, "s": 900, "Df": 75})
    void = (750 / 900) ** 2
    assert ribs.void_fraction(w) == pytest.approx(void)
    assert ribs.equiv_depth(w, 300.0) == pytest.approx(75 + 225 * (1 - void))
    # a one-way slab at the same dimensions has fewer ribs than a grid
    assert ribs.equiv_depth(w, 300.0) > ribs.equiv_depth({**w, "kind": "oneway"}, 300.0)


def test_solid_heads_of_a_waffle_on_columns_weigh_what_the_pockets_would_have_been():
    w = ribs.from_params("waffle", {})
    area, head = 7.5 * 7.5, 2.5                                                          # m2, m: one head's worth per panel
    extra = ribs.head_weight(w, 400.0, area, head, 25.0)
    assert extra == pytest.approx(25.0 * 0.325 * ((750 / 900) ** 2) * head * head / area)
    assert ribs.head_weight(w, 400.0, area, 0.0) == 0.0


def test_stiffness_depth_is_the_depth_when_the_ribs_fill_the_width():
    solid = {**RIB, "bw": 600.0}
    assert ribs.stiff_depth(solid, 300.0) == pytest.approx(300.0, rel=1e-9)
    t = ribs.stiff_depth(RIB, 300.0)
    assert 150.0 < t < 300.0                                                             # a T rib stands between the topping and the solid slab
    # the gross inertia of the tee about its own centroid by the parallel-axis theorem
    a1, a2 = 600 * 60, 150 * 240
    yc = (a1 * 30 + a2 * 180) / (a1 + a2)
    i = 600 * 60 ** 3 / 12 + a1 * (30 - yc) ** 2 + 150 * 240 ** 3 / 12 + a2 * (180 - yc) ** 2
    assert t == pytest.approx((12 * i / 600) ** (1 / 3))                                 # the solid slab of width 600 with that inertia


def test_default_solid_head_is_a_third_of_the_short_span():
    assert ribs.default_head(7.5) == pytest.approx(2.5)
    assert ribs.default_head(6.0) == pytest.approx(2.0)
    assert ribs.default_head(7.0) == pytest.approx(2.4)                                  # 2.333 rounds up to 100 mm


# ------------------------------------------------------------------------------------------------ bending
def test_sagging_bars_of_a_t_rib_with_the_neutral_axis_in_the_flange():
    D, bf, M = 300.0, 600.0, 40e6
    r = ribs.sagging_bars(RIB, D, M, bf, 25.0, 500.0, 30.0)
    b, d = r["bottom"], r["d"]
    assert r["error"] is None and d == pytest.approx(D - 30 - 6 - b["dia"] / 2)
    # the neutral axis is inside the 60 mm flange, so the rib is a rectangle bf wide: Annex G-1.1(b)
    k = 4.6 * M / (25.0 * bf * d * d)
    ast = 0.5 * 25.0 / 500.0 * (1 - math.sqrt(1 - k)) * bf * d
    assert b["req"] == pytest.approx(ast, rel=1e-6)
    assert b["area"] >= ast and b["n"] >= 2
    assert 0.36 * 25 * bf * 60 * (d - 0.42 * 60) > M                                    # and that really is the case


def test_a_rib_never_has_less_than_the_beam_minimum_steel():
    r = ribs.sagging_bars(RIB, 300.0, 1e6, 600.0, 25.0, 500.0, 30.0)
    assert r["bottom"]["req"] == pytest.approx(0.85 * 150 * r["d"] / 500.0)


def test_bars_that_do_not_fit_the_rib_are_reported():
    narrow = {**RIB, "bw": 70.0}
    r = ribs.sagging_bars(narrow, 300.0, 60e6, 600.0, 25.0, 500.0, 30.0)
    assert r["bottom"] is None and "does not fit" in r["error"]


def test_a_moment_over_what_the_tee_carries_asks_for_compression_steel_and_says_so():
    r = ribs.sagging_bars({**RIB, "bw": 150.0}, 200.0, 140e6, 600.0, 25.0, 500.0, 30.0)
    assert r["error"] and "compression steel" in r["error"]


def _dir(**kw):
    args = dict(rib=RIB, D=300.0, span=5000.0, support="continuous", m_mid=20e6, m_sup=30e6, v=14e3, w=0.0125,
                fck=25.0, fy=500.0, cover=30.0)
    args.update(kw)
    return ribs.design_direction(**args)


def test_per_rib_moments_are_the_per_metre_moments_times_the_spacing():
    d = _dir()
    assert d["Mu_mid"] == pytest.approx(20e6 * 0.6) and d["Mu_sup"] == pytest.approx(30e6 * 0.6) and d["V"] == pytest.approx(14e3 * 0.6)


def test_the_flange_is_a_sixth_of_0_7_span_plus_the_web_and_six_times_the_topping_but_not_more_than_the_spacing():
    d = _dir(span=3000.0)                                                                # 0.7 x 3000 / 6 + 150 + 6 x 60 = 860 > 600
    assert d["bf"] == pytest.approx(600.0)
    d = _dir(rib={**RIB, "s": 1500.0, "df": 150.0}, span=3000.0)                         # 350 + 150 + 900 = 1400 < 1500
    assert d["bf"] == pytest.approx(0.7 * 3000 / 6 + 150 + 6 * 150)


def test_shear_within_tau_c_needs_no_links():
    d = _dir(v=6e3, m_sup=0.0)
    assert d["links"] is None and any("no links needed" in c["text"] for c in d["checks"])


def test_shear_over_tau_c_gets_links_whose_stress_is_V_over_bw_d():
    d = _dir(v=30e3)
    V, bd = 30e3 * 0.6, 150 * d["d"]
    tv = V / bd
    pt = 100 * 0.5 * d["bottom"]["area"] / bd
    assert tv > is456.tau_c(pt, 25.0) and tv < is456.tau_c_max(25.0)
    lk = d["links"]
    assert lk is not None and lk["legs"] == 2 and lk["spacing"] <= 0.75 * d["d"] and lk["spacing"] <= 300
    # the spacing carries the shear over what the concrete takes: Vus = 0.87 fy Asv d / s
    vus = V - is456.tau_c(pt, 25.0) * bd
    asv = 2 * math.pi * lk["dia"] ** 2 / 4
    assert 0.87 * 415 * asv * d["d"] / lk["spacing"] >= vus - 1e-6


def test_shear_over_the_maximum_stress_fails_the_rib():
    d = _dir(v=220e3)                                                                    # 132 kN on a 150 x 258 mm rib: 3.4 N/mm2, over 3.1
    assert d["fail"] and any("tau_c,max" in c["text"] for c in d["checks"] if not c["ok"])


def test_a_hogging_moment_the_rib_cannot_carry_is_given_a_solid_band_that_ends_where_the_rib_is_enough():
    d = _dir(m_sup=60e6, v=22e3)
    band = d["band"]
    assert band is not None and d["top"] is None
    cap = is456.mu_lim(25.0, 500.0, 150.0, d["d"])
    M, V, wr = 60e6 * 0.6, 22e3 * 0.6, 0.0125 * 600.0
    assert M > cap
    x = band["from_face"]                                                                # |M(x)| = M - V x + wr x^2 / 2 falls to the rib's capacity there
    assert M - V * x + wr * x * x / 2 == pytest.approx(cap, rel=1e-6)
    assert band["length"] >= x + 100 and band["length"] % 50 == 0
    assert band["bars"] and band["area_per_m"] > 0


def test_a_hogging_moment_within_the_rib_gets_top_bars_in_the_rib():
    d = _dir(m_sup=25e6)
    assert d["band"] is None and d["top"]["n"] >= 2 and not d["top"].get("nominal")
    assert d["top"]["area"] >= d["top"]["req"] >= 0.85 * 150 * d["d"] / 500.0 - 1e-6


def test_a_free_support_still_gets_a_quarter_of_the_span_steel_on_top():
    d = _dir(m_sup=0.0, support="simple")
    assert d["top"]["nominal"] and d["top"]["area"] >= 0.25 * d["bottom"]["area"] - 1e-9


def test_deflection_uses_the_flanged_beam_factor():
    d = _dir(span=7000.0, m_mid=12e6)
    text = next(c["text"] for c in d["checks"] if c["text"].startswith("span/d"))
    assert "flanged-beam factor" in text
    bf = d["bf"]
    assert f"{is456.kf_flanged(150.0, bf):.2f}" in text


def test_a_slender_slab_fails_span_depth_and_asks_for_more_depth():
    d = _dir(D=200.0, span=8000.0, m_mid=10e6, m_sup=0.0)
    assert d["fail"] and d["need"]
    assert any(c["text"].startswith("span/d") and not c["ok"] for c in d["checks"])


def test_the_topping_mesh_holds_the_minimum_steel_and_the_spacing_of_cl_26_3_3():
    t = ribs.topping(RIB, 12.0, 25.0, 500.0, 30.0)
    d = 60 - 30 - 3
    assert t["ok"] and t["d"] == d
    assert t["area"] >= 0.0012 * 1000 * 60                                              # cl 26.5.2.1
    assert t["spacing"] <= min(3 * d, 300)                                              # cl 26.3.3(b)
    mu = 12.0e-3 * (600 - 150) ** 2 / 12 * 1000                                         # w l^2 / 12 between the ribs, N.mm/m
    assert t["Mu"] == pytest.approx(mu / 1e6)


def test_the_ribs_beyond_a_solid_head_take_the_moment_that_is_left():
    w = ribs.from_params("waffle", {})
    near = ribs.head_edge_check(w, 400.0, 100.0, 6950.0, 0.0, 25.0, 500.0, 30.0)         # no head beyond the support face: all of it
    assert near["M"] == pytest.approx(100.0 * 0.9) and near["frac"] == 1.0
    far = ribs.head_edge_check(w, 400.0, 100.0, 6950.0, 1275.0, 25.0, 500.0, 30.0)
    assert far["frac"] == pytest.approx(1 - 1275 / (0.25 * 6950))
    assert far["M"] == pytest.approx(100.0 * 0.9 * far["frac"])
    assert far["ok"] and not near["ok"] or near["cap"] > near["M"]                        # a rib is weak in hogging: 90 kNm per rib is too much for it
    gone = ribs.head_edge_check(w, 400.0, 100.0, 6950.0, 2000.0, 25.0, 500.0, 30.0)       # past a quarter of the span: nothing left
    assert gone["M"] == 0.0 and gone["ok"] and gone["bars"] is None


def test_a_panel_on_beams_is_designed_both_ways_for_a_waffle_and_one_way_for_ribs():
    m = {"x_mid": 20e6, "x_sup": 30e6, "y_mid": 15e6, "y_sup": 22e6}
    w = ribs.from_params("waffle", {})
    two = ribs.design_panel(w, 300.0, 6000.0, 6000.0, False, 0, 0, m, 20e3, 15.0, BASIS)
    assert set(two["rib"]["dirs"]) == {"x", "y"} and {"x_mid", "y_mid", "x_sup", "y_sup", "topping"} <= set(two["steel"])
    one = ribs.design_panel(RIB, 300.0, 5000.0, 6000.0, True, 0, 0, m, 20e3, 15.0, BASIS)
    assert set(one["rib"]["dirs"]) == {"x"}
    assert any("ribs along each edge" in c["text"] for c in one["checks"])
    # the second direction's bars sit on the first's: a shallower effective depth
    assert two["rib"]["dirs"]["y"]["d"] < two["rib"]["dirs"]["x"]["d"]


def test_a_balcony_on_a_long_edge_of_a_ribbed_slab_is_said_not_to_be_designed():
    m = {"x_mid": 20e6, "x_sup": 30e6, "y_mid": 0.0, "y_sup": 0.0}
    r = ribs.design_panel(RIB, 300.0, 5000.0, 6000.0, True, 0, 0, m, 20e3, 15.0, BASIS, cant={"N": 25e6}, short_is_x=True)
    assert any("NOT DESIGNED" in c["text"] for c in r["checks"])
    r = ribs.design_panel(RIB, 300.0, 5000.0, 6000.0, True, 0, 0, m, 20e3, 15.0, BASIS, cant={"E": 45e6}, short_is_x=True)
    assert r["rib"]["dirs"]["x"]["Mu_sup"] == pytest.approx(45e6 * 0.6)                  # across the ribs' support: the support moment grows


# ------------------------------------------------------------------------------------------------ the registry and the checks
def test_the_three_types_are_designed_and_the_waffle_on_columns_is_never_a_default():
    for key in ("slab.ribbed", "slab.waffle", "slab.waffle_flat"):
        t = REGISTRY[key]
        assert t.status == "designed" and t.designer.endswith("design_slabs")
        assert {"t", "bw", "s", "Df"} <= {p.name for p in t.params}
    assert "block" in {p.name for p in REGISTRY["slab.ribbed"].params}
    assert "head" in {p.name for p in REGISTRY["slab.waffle_flat"].params}
    with pytest.raises(ValueError, match="without interior beams"):
        check_defaults({"slab": "slab.waffle_flat"})
    check_defaults({"slab": "slab.ribbed"})
    check_defaults({"slab": "slab.waffle"})


def grid(nx=3, ny=2, bx=6.0, by=5.0, typ="slab.ribbed", params=None, c=0.4, floors=2, edit=None) -> dict:
    """A synthetic nx x ny building with beams on every grid line and one slab panel per bay."""
    d = json.loads(SAMPLE_DOC.read_text())
    d["levels"] = ([{"name": "Plinth", "z": 0, "kind": "plinth", "sheet": "stilt"}]
                   + [{"name": n, "z": 3.2 * (i + 1), "kind": "floor", "sheet": "typical"} for i, n in enumerate(["First", "Second"][:floors - 1])]
                   + [{"name": "Terrace", "z": 3.2 * floors, "kind": "roof", "sheet": "terrace"}])
    xs, ys = [i * bx for i in range(nx + 1)], [j * by for j in range(ny + 1)]
    for s in d["sheets"].values():
        s["nodes"] = {"n1": {"x": 0, "y": 0}, "n2": {"x": xs[-1], "y": 0}, "n3": {"x": xs[-1], "y": ys[-1]}, "n4": {"x": 0, "y": ys[-1]}}
        s["walls"] = {f"w{i}": {"a": f"n{i}", "b": f"n{i % 4 + 1}", "t": 0.115} for i in range(1, 5)}
        s["openings"], s["rooms"], s["zones"] = {}, {"r1": {"seed": [bx / 2, by / 2], "name": "HALL"}}, {}
    cols = {f"C{j * (nx + 1) + i + 1}": {"x": x, "y": y, "b": c, "d": c, "shape": "rect", "type": "col.rc.tied", "params": {}}
            for j, y in enumerate(ys) for i, x in enumerate(xs)}
    beams, k = {}, 1
    for group in ("floor", "plinth"):
        for i in range(nx):
            for y in ys:
                beams[f"B{k}"] = {"x1": xs[i], "y1": y, "x2": xs[i + 1], "y2": y, "b": 0.3, "D": 0.5, "group": group, "type": "beam.rc", "params": {}}
                k += 1
        for j in range(ny):
            for x in xs:
                beams[f"B{k}"] = {"x1": x, "y1": ys[j], "x2": x, "y2": ys[j + 1], "b": 0.3, "D": 0.5, "group": group, "type": "beam.rc", "params": {}}
                k += 1
    slabs = {f"S{j * nx + i + 1}": {"x0": xs[i], "y0": ys[j], "x1": xs[i + 1], "y1": ys[j + 1], "kind": "slab", "label": f"P{j * nx + i + 1}",
                                    "type": typ, "params": dict(params or {})} for j in range(ny) for i in range(nx)}
    d["structure"] = {"source": "manual", "columns": cols, "beams": beams, "slabs": slabs,
                      "footings": {f"F{k[1:]}": {"columns": [k], "type": "default", "params": {}} for k in cols}}
    if edit:
        edit(d)
    return d


def test_a_waffle_on_columns_needs_a_column_at_each_corner_and_no_beam_inside():
    from tests.test_flatslab import project

    def edit(d):
        del d["structure"]["columns"]["C6"]
        del d["structure"]["footings"]["F6"]
    codes = [n["code"] for n in errors(check(ProjectDoc.model_validate(project(typ="slab.waffle_flat", edit=edit))))]
    assert "GEO-FLAT-CORNER" in codes
    assert errors(check(ProjectDoc.model_validate(project(typ="slab.waffle_flat")))) == []
    codes = [n["code"] for n in errors(check(ProjectDoc.model_validate(grid(typ="slab.waffle_flat"))))]
    assert "TYPE-RULE" in codes                                                          # beams under its inside edges


def test_ribbed_slabs_on_beams_pass_the_structure_checks():
    assert errors(check(ProjectDoc.model_validate(grid()))) == []


# ------------------------------------------------------------------------------------------------ through the pipeline
def _design(tmp_path, d, name="ribs"):
    from p2s.outputs import results_json
    from p2s.pipeline import run
    f = tmp_path / f"{name}.json"
    f.write_text(json.dumps(d))
    job = run(str(f), log=lambda *a: None)
    return job, json.loads(json.dumps(results_json.build(job)))


@pytest.fixture(scope="module")
def ribbed(tmp_path_factory):
    return _design(tmp_path_factory.mktemp("ribbed"), grid())


@pytest.fixture(scope="module")
def waffle(tmp_path_factory):
    return _design(tmp_path_factory.mktemp("waffle"), grid(typ="slab.waffle", by=6.0))


@pytest.fixture(scope="module")
def waffle_flat(tmp_path_factory):
    from tests.test_flatslab import project
    return _design(tmp_path_factory.mktemp("waffle_flat"), project(typ="slab.waffle_flat", bay=7.5))


def test_a_ribbed_building_converges_and_every_panel_has_ribs(ribbed):
    job, out = ribbed
    assert out["summary"]["all_pass"] and out["summary"]["converged"]
    first = [s for s in out["slabs"] if s["level"] == "First"]
    assert len(first) == 6
    for s in first:
        r = s["rib"]
        assert r["kind"] == "oneway" and (r["bw"], r["s"], r["df"]) == (150.0, 600.0, 60.0)
        assert set(r["dirs"]) == {"x"} and r["dirs"]["x"]["bottom"]["n"] >= 2
        assert s["steel"]["x_mid"].endswith("per rib @ 600") and s["steel"]["topping"]
        assert s["case"].startswith("one-way")
        assert s["type"] == "slab.ribbed"


def test_the_dead_load_is_the_ribs_not_a_solid_slab(ribbed):
    job, _ = ribbed
    pl = next(p for p in job.model.panel_loads if p["level"] == "First" and p["panel"] == "S1")
    panel = next(q for q in job.scheme.panels if q.id == "S1")
    D, area = pl["t"] * 1000, (panel.x1 - panel.x0) * (panel.y1 - panel.y0)
    expected = ribs.self_weight(pl["rib"], D) + job.project.basis.floor_finish + pl["partition"] / area
    assert pl["dead"] == pytest.approx(expected, abs=0.01)
    assert ribs.self_weight(pl["rib"], D) < 25.0 * D / 1000 * 0.6                       # well under the solid slab's


def test_a_ribbed_floor_is_lighter_than_the_same_floor_solid(ribbed, tmp_path):
    job, _ = ribbed
    solid, _ = _design(tmp_path, grid(typ="slab.auto"), "solid")
    area = {q.id: (q.x1 - q.x0) * (q.y1 - q.y0) for q in job.scheme.panels}
    w = lambda j: sum(p["dead"] * area[p["panel"]] for p in j.model.panel_loads if p["level"] == "First" and p["kind"] == "slab")
    assert w(job) < w(solid)


def test_the_rib_dimensions_the_user_sets_are_kept(tmp_path):
    job, out = _design(tmp_path, grid(params={"bw": 200, "s": 750, "Df": 80, "block": 8}), "fixed")
    r = [s for s in out["slabs"] if s["level"] == "First"][0]["rib"]
    assert (r["bw"], r["s"], r["df"], r["block"]) == (200.0, 750.0, 80.0, 8.0)
    assert out["summary"]["all_pass"]


def test_a_rib_width_under_65_mm_is_stopped_by_the_structure_check():
    codes = [n["code"] for n in errors(check(ProjectDoc.model_validate(grid(params={"bw": 50}))))]
    assert codes and set(codes) == {"PARAM-RANGE"} or "PARAM-RANGE" in codes


def test_a_rib_that_breaks_cl_30_5_is_reported_failing_and_not_changed(tmp_path):
    # 65 mm ribs under a 600 mm slab are 4 x the width deep at most: the engine will not deepen past it, and says so
    job, out = _design(tmp_path, grid(by=7.0, bx=7.0, params={"bw": 65, "s": 400}), "narrow")
    s = [s for s in out["slabs"] if s["level"] == "First"][0]
    assert s["status"] == "fail" and s["rib"]["bw"] == 65.0
    assert any(not c["ok"] for c in s["checks"])


def test_a_fixed_depth_is_kept_even_when_it_fails(tmp_path):
    job, out = _design(tmp_path, grid(bx=7.0, by=7.0, params={"t": 200}), "thin")
    s = [s for s in out["slabs"] if s["level"] == "First"][0]
    assert s["D"] == 200.0 and s["status"] == "fail"


def test_the_depth_grows_for_a_longer_span(tmp_path):
    _, short = _design(tmp_path, grid(by=4.0), "short")
    _, long_ = _design(tmp_path, grid(by=7.0, bx=7.0), "long")
    d = lambda o: [s for s in o["slabs"] if s["level"] == "First"][0]["D"]
    assert d(long_) > d(short)
    assert long_["summary"]["all_pass"]


def test_a_waffle_on_beams_has_ribs_both_ways(waffle):
    job, out = waffle
    assert out["summary"]["all_pass"]
    s = [s for s in out["slabs"] if s["level"] == "First"][0]
    r = s["rib"]
    assert r["kind"] == "waffle" and set(r["dirs"]) == {"x", "y"}
    assert s["case"].startswith("two-way") and {"x_mid", "y_mid", "x_sup", "y_sup"} <= set(s["steel"])
    assert (r["bw"], r["s"], r["df"]) == (150.0, 900.0, 75.0)


def test_a_waffle_on_columns_has_solid_heads_ribs_and_punching_at_the_head(waffle_flat):
    job, out = waffle_flat
    assert out["summary"]["all_pass"] and out["summary"]["converged"]
    s = [s for s in out["slabs"] if s["level"] == "First" and s["id"] == "S5"][0]
    assert s["rib"]["kind"] == "waffle" and s["rib"]["head"] >= ribs.default_head(7.5) * 1000
    assert s["flat"]["type"] == "slab" and s["flat"]["drop"] == 0.0
    assert s["steel"]["x_mid"].endswith("per rib") and "topping" in s["steel"]
    interior = [p for p in out["punching"] if p["level"] == "First" and p["position"] == "interior"]
    assert interior and all(p["edge_check"] and p["edge_check"]["ok"] for p in interior)
    # the stress at the head's edge counts only the ribs that cross the perimeter, so it is above the column section's
    assert all(p["edge_check"]["tau"] > 0 for p in interior)
    assert any("ribs at the edge of the solid head" in c["text"] for c in s["checks"])
    assert all(abs(p["edge_check"]["eta"] - 150 / 900) < 1e-3 for p in interior)
    assert any("punching at the edge of the solid head" in c["text"] and "only the ribs across the perimeter" in c["text"] for c in s["checks"])
    assert not any("edge of the drop" in c["text"] for c in s["checks"])


def test_the_waffles_solid_head_is_carried_between_passes(waffle_flat):
    job, _ = waffle_flat
    carried = job.scheme.flat_head
    assert carried and all(v >= ribs.default_head(7.5) - 1e-9 for v in carried.values())
    pl = next(p for p in job.model.panel_loads if p["level"] == "First" and p["panel"] == "S5")
    assert pl["rib"]["head"] / 1000 == pytest.approx(carried["First"])                  # the loads were built with the head the design chose


def test_a_head_the_user_fixes_is_kept(tmp_path):
    from tests.test_flatslab import project
    job, out = _design(tmp_path, project(typ="slab.waffle_flat", bay=7.5, params={"head": 3400}), "head")
    s = [s for s in out["slabs"] if s["level"] == "First"][0]
    assert s["rib"]["head"] == 3400.0


def test_a_waffle_on_columns_is_lighter_than_a_flat_slab_of_the_same_depth(waffle_flat):
    job, out = waffle_flat
    s = [s for s in out["slabs"] if s["level"] == "First" and s["id"] == "S5"][0]
    assert s["rib"]["weight"]["slab"] < s["rib"]["weight"]["solid"]
    assert s["rib"]["weight"]["equiv_depth"] < s["D"]


def test_both_solvers_give_the_same_design(tmp_path):
    from p2s.analysis import frame3d
    from tests.test_flatslab import project
    if not frame3d.rust_available():
        pytest.skip("p2s_core extension not built")
    got = {}
    old = os.environ.get("P2S_SOLVER")
    try:
        for solver in ("python", "rust"):
            os.environ["P2S_SOLVER"] = solver
            _, a = _design(tmp_path, grid(), f"r-{solver}")
            _, b = _design(tmp_path, project(typ="slab.waffle_flat", bay=7.5), f"w-{solver}")
            got[solver] = (a, b)
    finally:
        if old is None:
            os.environ.pop("P2S_SOLVER", None)
        else:
            os.environ["P2S_SOLVER"] = old
    for i in (0, 1):
        a, b = got["python"][i], got["rust"][i]
        for out in (a, b):
            out.pop("generated"); out["summary"].pop("seconds")
        assert a["slabs"] == b["slabs"] and a["columns"] == b["columns"]


# ------------------------------------------------------------------------------------------------ the outputs
def test_the_outputs_carry_the_ribs(ribbed, tmp_path):
    from p2s import outputs
    job, _ = ribbed
    outputs.write_all(job, str(tmp_path))
    doc = json.loads((tmp_path / "results.json").read_text())
    assert any("Ribbed and waffle slabs" in x for x in doc["limitations"])
    g = doc["slabs"][0]["geometry3d"]["rib"]
    assert g["kind"] == "oneway" and g["bw"] == 0.15 and g["s"] == 0.6 and g["along"] in ("X", "Y")
    bbs = (tmp_path / "bbs.csv").read_text()
    assert "rib bottom bars" in bbs and "topping mesh" in bbs
    boq = (tmp_path / "boq.csv").read_text()
    assert "rib sides" in boq.lower()
    rows = (tmp_path / "schedule-slabs.csv").read_text()
    assert "per rib" in rows
    assert "RIBBED" in "".join(p.read_text(errors="ignore") for p in (tmp_path / "drawings").glob("*.dxf"))


def test_the_bar_schedule_counts_the_ribs_and_their_bars(ribbed, tmp_path):
    from p2s.outputs import bbs
    job, _ = ribbed
    rows = [r for r in bbs.build(job).rows if r["member"] == "First/S1" and "rib bottom bars" in r["description"]]
    assert len(rows) == 1
    r, rib = rows[0], next(s for s in job.slabs if s["level"] == "First" and s["id"] == "S1")["rib"]
    p = next(q for q in job.scheme.panels if q.id == "S1")
    short = min(p.x1 - p.x0, p.y1 - p.y0) * 1000
    long_ = max(p.x1 - p.x0, p.y1 - p.y0) * 1000
    n_ribs = math.floor(long_ / 600) + 1                                                 # a rib on every edge parallel to the span
    assert r["n"] == n_ribs * rib["dirs"]["x"]["bottom"]["n"]
    assert r["length_mm"] == pytest.approx(short)


def test_the_quantities_use_the_ribs_concrete(ribbed):
    from p2s.outputs import bbs, boq
    job, _ = ribbed
    q = boq.build(job, bbs.build(job))
    slab_m3 = next(r["qty"] for r in q["rows"] if r["item"] == "RCC M25 in floor and roof slabs")
    solid = sum((s["x1"] - s["x0"]) * (s["y1"] - s["y0"]) * s["D"] / 1000 for s in job.slabs if s["kind"] == "slab")
    assert 0.3 * solid < slab_m3 < 0.7 * solid
    sides = next(r["qty"] for r in q["rows"] if "rib sides" in r["item"])
    expected = sum((s["x1"] - s["x0"]) * (s["y1"] - s["y0"]) * (s["D"] - s["rib"]["df"]) / 1000 * 2 * 1000 / s["rib"]["s"]
                   for s in job.slabs if s.get("rib"))
    assert sides == pytest.approx(expected, rel=2e-2)


def test_the_blocks_are_in_the_bill_of_quantities(tmp_path):
    from p2s.outputs import bbs, boq
    job, _ = _design(tmp_path, grid(params={"block": 8}), "blocks")
    q = boq.build(job, bbs.build(job))
    assert any("filler blocks" in r["item"].lower() for r in q["rows"])
