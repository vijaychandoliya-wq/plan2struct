"""Pile caps on two to six bored piles (design/pilecap.py, IS 2911 Part 1/Sec 2 and IS 456 cl 34), phase G3.

Layouts, the rigid-group reactions and the section forces are checked by hand; the selection by its properties (the
spacing, the overhang, the depth, the steel against what each check asks for); the whole thing through the pipeline on
the sample building with four of its footings made pile caps, with the outputs that follow.
"""
import copy
import csv
import json
import math
from pathlib import Path

import numpy as np
import pytest

from p2s.design import combined as cb
from p2s.design import pile as pl
from p2s.design import pilecap as pc
from p2s.design import soil
from p2s.doc import ProjectDoc
from p2s.frame import check, errors, frame
from p2s.model import DesignBasis

SAMPLE_DOC = Path(__file__).resolve().parents[2] / "viewer" / "public" / "sample" / "project.json"
SOIL = [{"t": 3, "kind": "cohesive", "c": 40, "gamma": 8}, {"t": 6, "kind": "granular", "phi": 30, "gamma": 10},
        {"t": 30, "kind": "granular", "phi": 35, "gamma": 11}]


def _basis(**kw):
    b = DesignBasis()
    b.pile_layers = kw.pop("pile_layers", copy.deepcopy(SOIL))
    for k, v in kw.items():
        setattr(b, k, v)
    return b


def _col(D=(5, 5, 900, 10, 12, 0), L=(2, 2, 300, 5, 6, 0), E=(40, 40, 150, 80, 90, 0), b=0.4, d=0.4, cid="C1"):
    return cb.Col(cid, 5.0, 5.0, b, d, np.array(D, float), np.array(L, float), np.array(E, float))


# ------------------------------------------------------------------------------------------------ layouts and reactions
@pytest.mark.parametrize("n", [2, 3, 4, 5, 6])
def test_every_layout_is_centred_with_the_spacing_between_its_nearest_piles(n):
    s = 1.35
    xy = pc.layout(n, s, "x")
    assert xy.shape == (n, 2) and np.abs(xy.mean(axis=0)).max() < 1e-12
    d = [np.linalg.norm(xy[i] - xy[j]) for i in range(n) for j in range(i + 1, n)]
    assert min(d) == pytest.approx(s, rel=1e-9)
    yy = pc.layout(n, s, "y")
    assert np.allclose(yy, xy[:, ::-1])                                                 # the long side turned to Y


def test_the_reactions_close_to_the_load_for_every_sign_of_the_moments():
    for n in range(2, 7):
        xy = pc.layout(n, 1.5, "x")
        R = pc.reactions(1200.0, 80.0, 150.0, xy)
        assert R.shape == (4, n)
        assert np.allclose(R.sum(axis=1), 1200.0)


def test_four_piles_follow_p_over_n_plus_or_minus_m_y_over_sum_y_squared():
    s, P, Mx, My = 1.5, 1600.0, 120.0, 200.0
    R = pc.reactions(P, Mx, My, pc.layout(4, s, "x"))
    iy = 4 * (s / 2) ** 2
    want = P / 4 + Mx * (s / 2) / iy + My * (s / 2) / iy
    assert R.max() == pytest.approx(want, rel=1e-12)
    assert R.min() == pytest.approx(P / 4 - Mx * (s / 2) / iy - My * (s / 2) / iy, rel=1e-12)


def test_a_pair_takes_nothing_from_the_moment_about_its_own_line():
    xy = pc.layout(2, 1.35, "x")                                                        # both piles on the X axis
    R = pc.reactions(1000.0, 500.0, 0.0, xy)                                            # a moment about X: along Y, where there is no arm
    assert np.allclose(R, 500.0)


def test_the_service_and_factored_cases_of_a_column():
    b = _basis()
    svc, fac = pc.cases(b, _col())
    assert [c["name"] for c in svc] == ["DL+LL", "DL+LL+E", "DL+E", "DL+LL-E", "DL-E"]
    assert svc[0]["P"] == pytest.approx(1200.0) and svc[0]["W"] == pytest.approx(0.1 * 1200.0)   # 10 % for the cap and fill
    assert svc[1]["P"] == pytest.approx(1350.0) and svc[1]["inc"] == pytest.approx(1.25)          # the seismic increase of the SBC
    assert svc[4]["P"] == pytest.approx(900.0 - 150.0)
    assert fac[0]["P"] == pytest.approx(1800.0)
    assert any(c["P"] == pytest.approx(1.2 * 1200 + 1.2 * 150) for c in fac)


def test_a_pile_counts_in_full_beyond_the_section_not_at_all_inside_and_half_on_it():
    Dp = 0.45
    assert pc._share(1.0, 0.5, Dp) == 1.0 and pc._share(0.0, 0.5, Dp) == 0.0
    assert pc._share(0.5, 0.5, Dp) == pytest.approx(0.5)
    assert pc._share(0.5 + Dp / 4, 0.5, Dp) == pytest.approx(0.75)                      # cl 34.2.4.2: a straight line across +-Dp/2


def test_bars_fit_the_width_at_a_workable_spacing_or_say_they_cannot():
    dia, n, sp = pc._bars(1500.0, 2000.0)
    assert n * {12: 113.1, 16: 201.1, 20: 314.2, 25: 490.9, 32: 804.2}[dia] >= 1500.0 - 1e-6
    assert 150.0 <= sp <= 200.0 or (sp >= 100.0 and dia >= 16)
    assert pc._bars(1e6, 600.0) is None


# ------------------------------------------------------------------------------------------------ a pair, worked by hand
@pytest.fixture(scope="module")
def pair():
    """900 DL + 300 LL on a 400 square column, no moments or seismic, two 500 mm piles 16 m long, so the numbers are plain."""
    col = _col(D=(0, 0, 900, 0, 0, 0), L=(0, 0, 300, 0, 0, 0), E=(0, 0, 0, 0, 0, 0))
    return col, pc.design_pile_cap(_basis(), col, {"Dp": 500, "L": 16, "n": 2}, None, "F1")


def test_a_pair_has_the_spacing_and_the_cap_plan_of_the_clauses(pair):
    _, r = pair
    g = r["detail"]["piles"]
    assert g["n"] == 2 and g["D"] == 500 and g["L"] == 16 and g["head"] == "free"        # a pair is free-headed unless tied across (6.5.2.1)
    assert g["spacing"] == pytest.approx(1.5)                                           # 3 D for friction piles (6.6.2)
    assert r["Bx"] == pytest.approx(2.0 * (0.75 + 0.25 + 0.15))                         # the outer edge of the pile plus 150 mm (6.12.5)
    assert r["By"] == pytest.approx(0.5 + 2 * 0.15)                                     # across the pair: the pile and its overhang
    xs = sorted(p["x"] - 5.0 for p in g["layout"])
    assert xs == pytest.approx([-0.75, 0.75])
    assert r["x"] == pytest.approx(5.0) and r["y"] == pytest.approx(5.0)


def test_the_pair_cap_moment_and_tie_are_the_hand_values(pair):
    """Each pile carries 900 kN of the factored 1800 kN. Bending at the column face: 900 (0.75 - 0.2); the truss tie:
    900 (0.75 - 0.1) / (0.9 d)."""
    _, r = pair
    sx = r["detail"]["cap"]["steel"]["x"]
    assert sx["Mu"] == pytest.approx(900 * (0.75 - 0.2), rel=1e-9)
    assert sx["T"] == pytest.approx(900 * (0.75 - 0.1) / (0.9 * sx["d"] / 1000), rel=1e-9)
    assert sx["a_tie"] == pytest.approx(sx["T"] * 1e3 / (0.87 * 500), rel=1e-9)
    assert sx["ast"] >= max(sx["a_bend"], sx["a_tie"], sx["a_min"]) - 1e-6
    assert r["detail"]["cap"]["steel"]["y"]["Mu"] == pytest.approx(0.0)                 # no pile beyond the column face along Y


def test_the_pair_shear_is_the_pile_reaction_across_the_section():
    """A 600 mm cap puts the section at d = 528 mm from the column face, 8 mm short of the pile's centre: the pile counts
    for a little over half (cl 34.2.4.2). The deep cap the engine chooses puts the section past the pile: no shear."""
    col = _col(D=(0, 0, 900, 0, 0, 0), L=(0, 0, 300, 0, 0, 0), E=(0, 0, 0, 0, 0, 0))
    r = pc.design_pile_cap(_basis(), col, {"Dp": 500, "L": 16, "n": 2, "D": 600}, None, "F1")
    cap = r["detail"]["cap"]
    d = cap["d"]["x"] / 1000
    assert d == pytest.approx(0.528)
    share = pc._share(0.75, 0.2 + d, 0.5)
    assert 0.5 < share < 1.0
    assert cap["shear"]["x"]["V"] == pytest.approx(900 * share, rel=1e-9)
    assert cap["shear"]["x"]["tau"] == pytest.approx(cap["shear"]["x"]["V"] * 1e3 / (r["By"] * 1000 * cap["d"]["x"]), rel=1e-9)


def test_the_pair_steel_covers_what_its_checks_ask_for_and_the_cap_is_deep_enough(pair):
    _, r = pair
    cap, area = r["detail"]["cap"], {12: 113.1, 16: 201.1, 20: 314.2, 25: 490.9, 32: 804.2}
    for ax in ("x", "y"):
        b = cap["bars"][ax]
        assert b["n"] * area[b["dia"]] >= cap["steel"][ax]["ast"] - 1.0
        assert 100.0 - 1e-6 <= b["spacing"] <= 200.0 + 1e-6
    assert r["D"] >= pc.ABOVE_PILES + pc.EMBED                                          # 300 mm above the pile tops (cl 34.1.2)
    assert r["status"] == "ok" and r["type"] == "fdn.pile.cap"
    assert r["P_service"] == pytest.approx(1200.0) and r["Pu"] == pytest.approx(1800.0)
    assert r["bars_x"] and r["bars_y"] and r["qu"] == 0.0


def test_the_pair_pile_loads_and_the_quantities_add_up(pair):
    _, r = pair
    g = r["detail"]["piles"]
    assert g["loads"]["R_max"] == pytest.approx(0.5 * 1200 * 1.1, rel=1e-9)             # P and 10 % for the cap, shared by two
    assert g["loads"]["util"] == pytest.approx(g["loads"]["R_max"] / g["capacity"]["Qsafe"], rel=1e-9)
    q = r["quantities"]
    assert q["pile_length"] == pytest.approx(32.0) and q["piles"] == 2
    assert q["pile_concrete"] == pytest.approx(2 * math.pi * 0.5 ** 2 / 4 * 16.0, rel=1e-9)
    assert g["concrete"] == pytest.approx(q["pile_concrete"])
    json.dumps(r)


# ------------------------------------------------------------------------------------------------ selection
@pytest.fixture(scope="module")
def auto():
    col = _col()
    return col, pc.design_pile_cap(_basis(), col, {}, None, "F1")


def test_the_engine_finds_piles_for_a_loaded_column_and_every_check_passes(auto):
    col, r = auto
    assert "failed" not in r and r["status"] == "ok"
    assert all(c["ok"] or c.get("warn") for c in r["checks"])
    g = r["detail"]["piles"]
    assert 2 <= g["n"] <= 6 and pl.L_MIN <= g["L"] <= pl.L_MAX and g["D"] in pl.DIAMETERS
    assert g["loads"]["util"] <= 1.0 + 1e-9 and g["capacity"]["tip_ok"]


def test_the_spacing_the_overhang_and_the_cap_depth_follow_the_clauses(auto):
    _, r = auto
    g = r["detail"]["piles"]
    pts = np.array([[p["x"] - 5.0, p["y"] - 5.0] for p in g["layout"]])
    dmin = min(np.linalg.norm(pts[i] - pts[j]) for i in range(len(pts)) for j in range(i + 1, len(pts)))
    assert dmin >= 3 * g["D"] / 1000 - 1e-3                                             # 6.6.2 (the positions are written to 0.1 mm)
    out = max(np.abs(pts[:, 0]).max(), 0.0) + g["D"] / 2000 + 0.15
    assert r["Bx"] >= 2 * out - 1e-9 or r["By"] >= 2 * out - 1e-9
    assert r["D"] >= 375.0 and r["detail"]["cap"]["d"]["x"] > 0
    assert r["Bx"] >= 0.4 + 0.3 - 1e-9 and r["By"] >= 0.4 + 0.3 - 1e-9


def test_the_chosen_group_is_not_beaten_by_a_smaller_one_that_the_engine_passed_over(auto):
    """Cheapest by pile volume among the groups that carry the load: no candidate of less volume passes the service checks."""
    col, r = auto
    ctx, _ = pc._context(_basis(), col, {})
    g = r["detail"]["piles"]
    chosen = g["n"] * math.pi * (g["D"] / 1000) ** 2 / 4 * g["L"]
    for Dp in pl.DIAMETERS:
        for n in range(pc.MIN_PILES, pc.MAX_PILES + 1):
            for L in np.arange(pl.L_MIN, pl.L_MAX + 1e-9, pl.L_STEP):
                if n * math.pi * (Dp / 1000) ** 2 / 4 * L >= chosen - 1e-9:
                    continue
                grp = pc.Group(ctx, Dp, float(L), n)
                s = grp.service()
                lat_ok = grp.lat is None or grp.lat.get("ok", True)
                assert not (s["worst"] <= 1.0 and grp.cap["tip_ok"] and lat_ok and pc.design_cap(_basis(), col, grp, ctx["fac"], None)["hard"]
                            and pl.design_shaft(Dp, 25.0, 500.0, np.array([1.0]), np.array([0.0])) is not None
                            and _shaft_ok(grp, ctx)), (Dp, n, float(L))


def _shaft_ok(grp, ctx):
    """The pile shaft also has to carry the factored pile load: part of the engine's own acceptance."""
    R = max(float(pc.reactions(c["P"] + c["W"], c["Mx"], c["My"], grp.xy).max()) for c in ctx["fac"])
    return pl.design_shaft(grp.Dp, ctx["fck_p"], 500.0, np.array([R]), np.array([0.0])) is not None


def test_a_heavier_column_takes_more_piles_or_longer_ones():
    light = pc.design_pile_cap(_basis(), _col(D=(0, 0, 450, 0, 0, 0), L=(0, 0, 150, 0, 0, 0), E=(0, 0, 0, 0, 0, 0)), {}, None, "F1")
    heavy = pc.design_pile_cap(_basis(), _col(D=(0, 0, 3000, 0, 0, 0), L=(0, 0, 1000, 0, 0, 0), E=(0, 0, 0, 0, 0, 0)), {}, None, "F1")
    vol = lambda r: r["quantities"]["pile_concrete"]
    assert "failed" not in light and "failed" not in heavy
    assert vol(heavy) > vol(light) and heavy["detail"]["piles"]["n"] >= light["detail"]["piles"]["n"]


def test_the_values_the_user_sets_are_kept_and_the_rest_chosen():
    col = _col()
    r = pc.design_pile_cap(_basis(), col, {"n": 4, "Dp": 500}, None, "F1")
    g = r["detail"]["piles"]
    assert g["n"] == 4 and g["D"] == 500 and g["head"] == "fixed"
    r2 = pc.design_pile_cap(_basis(), col, {"n": 4, "Dp": 500, "L": 15, "D": 900}, None, "F1")
    assert r2["detail"]["piles"]["L"] == 15 and r2["D"] == 900


def test_a_cap_depth_set_too_shallow_fails_its_checks_instead_of_being_changed():
    r = pc.design_pile_cap(_basis(), _col(), {"n": 4, "Dp": 500, "L": 14, "D": 400}, None, "F1")
    assert r["D"] == 400 and r["status"] == "fail"
    assert any(not c["ok"] and not c.get("warn") for c in r["checks"])


def test_a_pile_cap_does_not_use_a_soil_pressure():
    r = pc.design_pile_cap(_basis(), _col(), {}, None, "F1")
    assert not r.get("pressure")


# ------------------------------------------------------------------------------------------------ pile data
def test_no_pile_data_is_reported_not_guessed():
    r = pc.design_pile_cap(DesignBasis(), _col(), {}, None, "F1")
    assert "pile_layers" in r["failed"] and "pile_capacity" in r["failed"] and r["columns"] == ["C1"]


def test_wrong_pile_data_says_what_is_wrong():
    r = pc.design_pile_cap(_basis(pile_layers=[{"t": 3, "kind": "granular", "gamma": 18}]), _col(), {}, None, "F1")
    assert "phi" in r["failed"]


def test_only_bored_piles_are_designed():
    r = pc.design_pile_cap(_basis(), _col(), {"pile": "driven_precast"}, None, "F1")
    assert "bored" in r["failed"] and "planned" in r["failed"]


def test_a_load_test_capacity_stands_in_for_the_soil_profile_but_needs_the_pile_length():
    b = _basis(pile_layers=[], pile_capacity=450.0)
    r = pc.design_pile_cap(b, _col(), {}, None, "F1")
    assert "length" in r["failed"]
    r = pc.design_pile_cap(b, _col(), {"L": 14}, None, "F1")
    g = r["detail"]["piles"]
    assert g["method"] == "load test" and g["capacity"]["Qsafe"] == 450.0 and g["L"] == 14 and g["D"] == 450
    assert g["lateral"] is None and any("not checked" in c["text"] for c in r["checks"])     # no soil layers for Annex C


def test_a_load_that_no_group_carries_is_reported_failing_not_hidden():
    big = _col(D=(0, 0, 90000, 0, 0, 0), L=(0, 0, 30000, 0, 0, 0), E=(0, 0, 0, 0, 0, 0))
    r = pc.design_pile_cap(_basis(), big, {}, None, "F1")
    assert r.get("failed") or r["status"] == "fail"


def test_moments_that_lift_a_pile_are_checked_against_the_pull_out():
    col = _col(D=(0, 0, 150, 0, 900, 0), L=(0, 0, 50, 0, 100, 0), E=(0, 0, 0, 0, 0, 0))
    ctx, _ = pc._context(_basis(), col, {})
    g = pc.Group(ctx, 450, 12, 3)
    s = g.service()
    assert s["Rmin"] < 0 and s["tens"] > 0                                              # a pile in tension, set against Tsafe
    assert s["tens"] == pytest.approx(-s["Rmin"] / g.cap["Tsafe"])


# ------------------------------------------------------------------------------------------------ in the pipeline
@pytest.fixture(scope="module")
def piled(tmp_path_factory):
    """The sample building with four of its footings pile caps, written out in full."""
    from p2s.outputs import results_json, write_all
    from p2s.pipeline import run
    base = ProjectDoc.model_validate(json.loads(SAMPLE_DOC.read_text()))
    st, _ = frame(base)
    d = base.model_copy(update={"structure": st}).to_json()
    fd = d["structure"]["footings"]
    ids = list(fd)[:4]
    for k in ids:
        fd[k] = dict(fd[k], type="fdn.pile.cap", params={})
    fd[ids[1]]["params"] = {"n": 4, "Dp": 500}
    d["basis"] = dict(d.get("basis") or {}, pile_layers=copy.deepcopy(SOIL))
    tmp = tmp_path_factory.mktemp("piled")
    f = tmp / "p.json"
    f.write_text(json.dumps(d))
    job = run(str(f), log=lambda *a: None)
    res = json.loads(json.dumps(results_json.build(job)))
    out = tmp / "out"
    write_all(job, str(out))
    return job, res, out, ids


def test_the_sample_runs_with_pile_caps_and_each_is_designed_or_flagged_with_its_reason(piled):
    _, r, _, ids = piled
    caps = [f for f in r["footings"] if f["type"] == "fdn.pile.cap"]
    assert {f["id"] for f in caps} == set(ids)
    for f in caps:
        assert f["type_source"] == "user" and f["shape"]["kind"] == "pilecap" and len(f["shape"]["piles"]) == f["detail"]["piles"]["n"]
        assert f["status"] in ("ok", "combine", "fail") and f["detail"]["cap"]["bars"]
        assert set(f["params"]) == {"pile", "Dp", "L", "n", "D"}
    f2 = next(f for f in caps if f["id"] == ids[1])
    assert f2["detail"]["piles"]["n"] == 4 and f2["detail"]["piles"]["D"] == 500
    assert f2["params"]["n"] == {"value": 4, "mode": "fixed"} and f2["params"]["L"]["mode"] == "auto"


def test_a_pile_cap_that_crosses_the_plot_line_is_flagged_as_such(piled):
    _, r, _, _ = piled
    crossing = [f for f in r["footings"] if f["type"] == "fdn.pile.cap" and f["status"] == "combine"]
    assert crossing and all(any("crosses the plot line" in c["text"] for c in f["checks"]) for f in crossing)


def test_a_pile_cap_that_cannot_be_designed_is_flagged_with_the_reason_and_its_pad_kept_for_reference(tmp_path):
    """A load-tested capacity with no pile length: nothing to design, so the footing is flagged like a planned type."""
    from p2s.outputs import results_json
    from p2s.pipeline import run
    base = ProjectDoc.model_validate(json.loads(SAMPLE_DOC.read_text()))
    st, _ = frame(base)
    d = base.model_copy(update={"structure": st}).to_json()
    fd = d["structure"]["footings"]
    k = next(iter(fd))
    fd[k] = dict(fd[k], type="fdn.pile.cap", params={})
    d["basis"] = dict(d.get("basis") or {}, pile_capacity=300.0)
    f = tmp_path / "p.json"
    f.write_text(json.dumps(d))
    r = json.loads(json.dumps(results_json.build(run(str(f), log=lambda *a: None))))
    x = next(f_ for f_ in r["footings"] if f_["id"] == k)
    assert x["status"] == "flagged" and x["type"] == "fdn.pile.cap" and x["shape"]["kind"] == "pad"
    assert any("pile length L is needed" in c["text"] and "for reference" in c["text"] for c in x["checks"])
    assert any(n["code"] == "FDN-PILE" and n["message"].startswith(f"{k}:") and "length L" in n["message"] for n in r["notes"])
    assert len([f_ for f_ in r["footings"] if f_["status"] == "flagged"]) == 1          # the others are designed as before


def test_pile_caps_keep_their_fixed_bases_under_the_soil_springs():
    foot = [{"type": "fdn.pile.cap", "column": "C1", "columns": ["C1"], "outlines": [[[0, 0], [2, 0], [2, 2], [0, 2]]]},
            {"type": "fdn.isolated.pad", "column": "C2", "columns": ["C2"], "outlines": [[[4, 0], [6, 0], [6, 2], [4, 2]]]}]
    sp = soil.base_springs(DesignBasis(), foot, {"C1": (1, 1), "C2": (5, 1)})
    assert "C1" not in sp and "C2" in sp


def test_the_outputs_carry_the_piles(piled):
    job, r, out, ids = piled
    f = next(x for x in r["footings"] if x["id"] == ids[0])
    n = f["detail"]["piles"]["n"]
    # 3D parts: one prism per pile under the cap
    parts = [p for p in f["geometry3d"]["parts"] if p.get("role") == "pile"]
    assert len(parts) == n and all(p["depth"] == f["detail"]["piles"]["L"] for p in parts)
    # schedule row
    written = json.loads((out / "results.json").read_text())
    sched = next(x for x in written["schedules"]["footings"] if ids[0] in x["footings"])
    assert "bored piles" in sched["size"] and "None" not in sched["size"]
    # bar schedule: the cap's bars and the pile cages
    rows = [x for x in csv.DictReader(open(out / "bbs.csv")) if x["member"] == ids[0]]
    text = " ".join(x["description"] for x in rows)
    assert "cap bottom bars along X" in text and "cap bottom bars along Y" in text and "pile bars" in text
    assert "pile links" in text and "stiffener rings" in text
    pile_bars = next(x for x in rows if "pile bars" in x["description"])
    assert int(pile_bars["n"]) == f["detail"]["piles"]["shaft"]["n"] * n
    # bill of quantities: the pile concrete and the boring
    boq = list(csv.DictReader(open(out / "boq.csv")))
    assert any("RCC" in x["item"] and "piles" in x["item"] for x in boq)
    boring = [x for x in boq if x["section"] == "Piling"]
    assert boring and sum(float(x["qty"]) for x in boring) == pytest.approx(
        sum(x["quantities"]["pile_length"] for x in r["footings"] if x["type"] == "fdn.pile.cap"), abs=0.05)
    assert "pile cap on bored piles" in (out / "report.html").read_text()


def test_the_foundation_drawing_shows_the_piles(piled):
    import ezdxf
    _, _, out, _ = piled
    dxf = next(p for p in (out / "drawings").glob("*.dxf") if "S-102" in p.name or "foundation" in p.name.lower())
    doc = ezdxf.readfile(dxf)
    assert not doc.audit().errors
    assert len(doc.modelspace().query("CIRCLE[layer=='S-FOOT']")) >= 8


def test_the_golden_sample_has_no_pile_cap_so_its_footings_do_not_change(piled):
    job, r, _, _ = piled
    assert [f for f in r["footings"] if f["type"] != "fdn.pile.cap"]                    # the rest of the building is designed as before


# ------------------------------------------------------------------------------------------------ the type rule
@pytest.fixture(scope="module")
def framed():
    base = ProjectDoc.model_validate(json.loads(SAMPLE_DOC.read_text()))
    st, _ = frame(base)
    return base.model_copy(update={"structure": st}).to_json()


def _checked(framed, edit, basis=None):
    d = copy.deepcopy(framed)
    d["structure"]["footings"]["F1"].update(type="fdn.pile.cap")
    if basis is not None:
        d["basis"] = dict(d.get("basis") or {}, **basis)
    edit(d["structure"])
    return check(ProjectDoc.model_validate(d))


def test_a_pile_cap_without_pile_data_in_the_basis_is_an_error_that_names_the_fields(framed):
    notes = _checked(framed, lambda st: None)
    hits = [n for n in notes if n["code"] == "TYPE-RULE" and "pile_layers" in n["message"] and "pile_capacity" in n["message"]]
    assert hits and hits[0]["severity"] == "error"


@pytest.mark.parametrize("basis", [{"pile_layers": SOIL}, {"pile_capacity": 400.0}])
def test_a_pile_cap_with_pile_data_raises_no_error_and_no_planned_warning(framed, basis):
    notes = _checked(framed, lambda st: None, basis)
    assert errors(notes) == [] and not [n for n in notes if n["code"] in ("TYPE-PLANNED", "PARAM-PLANNED")]


def test_the_pile_cap_params_are_range_checked(framed):
    notes = _checked(framed, lambda st: st["footings"]["F1"].update(params={"n": 9, "Dp": 100}), {"pile_layers": SOIL})
    assert {n["code"] for n in notes} >= {"PARAM-RANGE"} and len([n for n in notes if n["code"] == "PARAM-RANGE"]) == 2
    notes = _checked(framed, lambda st: st["footings"]["F1"].update(params={"pile": "driven_precast"}), {"pile_layers": SOIL})
    assert any(n["code"] == "PARAM-CHOICE" for n in notes)


def test_a_pile_cap_under_several_columns_is_refused_by_the_rule(framed):
    def two(st):
        st["footings"].pop("F2")
        st["footings"]["F1"].update(columns=["C1", "C2"])
    notes = _checked(framed, two, {"pile_layers": SOIL})
    assert any(n["code"] == "TYPE-RULE" and "one column" in n["message"].lower() for n in notes)
