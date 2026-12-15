"""Phase G1: rafts by the rigid method (IS 2950), soil data and settlement (IS 1904).

The statics are checked against closed forms and against themselves (the soil carries exactly the column load, every
strip is in equilibrium), the design through full runs of the sample building with one raft under its 24 columns."""
import copy
import json
import math
import shutil
import os
from pathlib import Path

import numpy as np
import pytest

from p2s.design import combined as cb
from p2s.design import raft as rf
from p2s.design import soil
from p2s.doc import ProjectDoc
from p2s.frame import check, errors, frame
from p2s.model import DesignBasis

SAMPLE_DOC = Path(__file__).resolve().parents[2] / "viewer" / "public" / "sample" / "project.json"


# ------------------------------------------------------------------------------------------------ soil data
def test_the_plate_value_is_scaled_to_the_foundation_width_as_in_is_2950_app_b():
    b = DesignBasis(sbc=150.0, ks=20000.0)
    assert soil.ks_for(b, 2.0) == pytest.approx(20000.0 * (2.3 / 4.0) ** 2)               # sand: ((B + 0.3) / 2B)^2
    assert soil.ks_for(b, 0.3) == pytest.approx(20000.0 * 1.0)                              # the plate itself
    c = DesignBasis(sbc=150.0, ks=20000.0, soil_kind="cohesive")
    assert soil.ks_for(c, 3.0) == pytest.approx(20000.0 * 0.3 / 3.0)                        # clay: 0.3 / B


def test_a_missing_plate_value_is_derived_from_the_sbc_and_said_to_be_assumed():
    assert soil.plate_ks(DesignBasis(sbc=150.0)) == (soil.KS_PER_SBC * 150.0, True)
    assert soil.plate_ks(DesignBasis(sbc=150.0, ks=33000.0)) == (33000.0, False)


def test_settlement_limits_follow_the_soil_kind():
    assert soil.limits(DesignBasis())["max"] == 75.0 and soil.limits(DesignBasis(soil_kind="cohesive"))["max"] == 125.0
    assert soil.settle(100.0, 20000.0) == pytest.approx(5.0)                                # 100 kN/m2 on 20 000 kN/m3: 5 mm


def test_pad_springs_are_k_a_and_k_i():
    b = DesignBasis(ks=20000.0)
    k = soil.ks_for(b, 2.0)
    s = soil.pad_springs(b, 3.0, 2.0)
    assert s[2] == pytest.approx(k * 6.0) and s[3] == pytest.approx(k * 3.0 * 2.0 ** 3 / 12) and s[4] == pytest.approx(k * 2.0 * 3.0 ** 3 / 12)
    assert s[0] == s[1] == s[5] == 0.0


def test_lines_group_close_coordinates_and_the_lambda_of_is_2950_app_c():
    assert soil.bands([0.0, 0.4, 4.5, 4.9, 9.0], 1.0) == [[0, 1], [2, 3], [4]]
    ks, Ec, D = 6000.0, 25e6, 0.6
    assert soil.lam(ks, Ec, D) == pytest.approx((ks * 1.0 / (4 * Ec * 1.0 * D ** 3 / 12)) ** 0.25)    # (k B / 4 E I)^(1/4) with B = 1


# ------------------------------------------------------------------------------------------------ statics
def _col(i, x, y, P, b=0.4, d=0.4, mx=0.0, my=0.0):
    z = np.zeros(6)
    D = z.copy()
    D[2], D[3], D[4] = 0.7 * P, mx, my
    L = z.copy()
    L[2] = 0.3 * P
    return cb.Col(f"C{i}", x, y, b, d, D, L, z.copy())


def _grid3(P=1500.0, L=5.0):
    return [_col(3 * j + i + 1, i * L, j * L, P) for j in range(3) for i in range(3)]


def test_the_pressure_field_carries_the_column_load_and_its_resultant_to_1e_6():
    cols = [_col(1, 0, 0, 900), _col(2, 5, 0, 1400), _col(3, 11, 0, 700), _col(4, 0, 6, 1600), _col(5, 6, 6.5, 1100), _col(6, 11, 7, 800)]
    ld = rf.Loads(cols)
    plan = rf.Plan(-0.6, -0.6, 11.7, 7.6)
    for case in rf._factored(ld, plan):
        case = dict(case)
        # take the pressure plane of exact column moments only (no base-moment addition): resultant must coincide
        P = case["P"]
        case["Mx"], case["My"] = float((P * (ld.y - plan.yc)).sum()), float((P * (ld.x - plan.xc)).sum())
        xs, ys, Q = rf._field(plan, case)
        cell = plan.Lx / len(xs) * plan.Ly / len(ys)
        tot = float(Q.sum() * cell)
        if (Q > 0).all():                                                                    # no lift-off in this case: the plane is exact
            assert tot == pytest.approx(float(P.sum()), rel=1e-9)
            assert float((Q * xs[None, :]).sum() * cell) / tot == pytest.approx(float((P * ld.x).sum() / P.sum()), abs=1e-6)
            assert float((Q * ys[:, None]).sum() * cell) / tot == pytest.approx(float((P * ld.y).sum() / P.sum()), abs=1e-6)
        else:
            assert tot == pytest.approx(float(P.sum()), rel=1e-9)                            # a lifted side is cut and the rest scaled to carry P


def test_every_strip_is_in_equilibrium_in_force_and_moment():
    cols = [_col(1, 0, 0, 900), _col(2, 5, 0, 1400), _col(3, 11, 0, 700), _col(4, 0, 6, 1600), _col(5, 6, 6.5, 1100), _col(6, 11, 7, 800)]
    ld = rf.Loads(cols)
    plan = rf.Plan(-0.6, -0.6, 11.7, 7.6)
    fcs = rf._factored(ld, plan)
    grids = [rf._field(plan, c) for c in fcs]
    for ax in ("x", "y"):
        for strip in rf._strip_envelope(plan, ld, fcs, grids, ax):
            assert strip["runs"]
            for s in strip["runs"]:
                force, moment = s["closure"]
                assert abs(force) < 1e-9 * float(s["P"].sum())                                         # the soil carries exactly the strip's columns
                assert abs(moment) < 1e-9 * float(np.abs(s["M"]).max()) * (s["u1"] - s["u0"])         # and about the same point
                assert abs(float(s["M"][-1])) < 5e-3 * max(float(np.abs(s["M"]).max()), 1.0)           # so a free strip ends with no moment


def test_a_symmetric_raft_strip_matches_the_closed_form():
    """Three equal columns in a strip, uniform pressure: after the ACI scaling the soil load is uniform and each column
    takes a third of it, so M(x) = w (x - x0)^2 / 2 - sum P (x - xi)+ in closed form."""
    L, P, c, proj = 5.0, 1500.0, 0.4, 0.6
    cols = _grid3(P, L)
    ld = rf.Loads(cols)
    plan = rf.Plan(-c / 2 - proj, -c / 2 - proj, 2 * L + c / 2 + proj, 2 * L + c / 2 + proj)
    Pi = 1.5 * P
    case = {"name": "g", "P": np.full(9, Pi), "Mx": 0.0, "My": 0.0}
    grid = rf._field(plan, case)
    lines = rf._lines(ld.y, rf.LINE_TOL)
    bands = rf._bounds(lines, plan.y0, plan.y1)
    k = 1                                                                                        # the middle line
    s = rf._strip(plan, ld, case, grid, "x", lines, k, bands[k])
    soil_tot = 9 * Pi / plan.A * s["B"] * plan.Lx                                                 # the band's share of the uniform pressure
    mean = (soil_tot + 3 * Pi) / 2                                                                # ACI 336.2R: both scaled to their average
    w, Pm = mean / plan.Lx, mean / 3
    u = s["u"]
    expected = w * (u - plan.x0) ** 2 / 2 - sum(Pm * np.clip(u - xi, 0, None) for xi in (0.0, L, 2 * L))
    assert s["B"] == pytest.approx(L)
    assert np.abs(s["M"] - expected).max() < 0.01 * np.abs(expected).max()
    assert float(s["M"].min()) == pytest.approx(float(expected.min()), rel=0.01)                 # hogging between the columns (top steel)
    j = int(np.searchsorted(u, 0.0)) - 1                                                          # the last cell left of the first column
    assert float(s["M"][j]) == pytest.approx(w * (u[j] - plan.x0) ** 2 / 2, rel=1e-2)           # the edge cantilever, tension at the bottom
    assert float(s["M"][j + 1]) < float(s["M"][j])                                               # the column load takes it off


# ------------------------------------------------------------------------------------------------ the design of a raft
def _design(cols, basis=None, fixed=None, plot=None):
    return rf.design_raft(basis or DesignBasis(sbc=150.0), cols, fixed or {}, plot, "RF", "")


def test_a_raft_under_nine_columns_designs_and_says_what_it_did():
    r = _design(_grid3(1500.0, 5.0))
    assert r["type"] == "fdn.raft.flat" and r["status"] == "ok" and len(r["columns"]) == 9
    texts = " ".join(c["text"] for c in r["checks"])
    for part in ("max soil pressure", "settlement", "rigid method", "bending along X", "one-way shear along Y", "punching", "assumed soil data"):
        assert part in texts
    assert r["detail"]["raft"]["method"] == "rigid"
    assert r["Bx"] == pytest.approx(10.0 + 0.4 + 2 * 0.3) and r["By"] == pytest.approx(r["Bx"])   # columns on a symmetric grid: centred, 0.3 m projection
    assert r["quantities"]["concrete"] == pytest.approx(r["Bx"] * r["By"] * r["D"] / 1000)
    assert sum(c["P_service"] for c in r["reactions"]["columns"]) == pytest.approx(9 * 1500.0)


def test_the_raft_is_centred_on_the_load_resultant():
    cols = [_col(1, 0, 0, 3000), _col(2, 5, 0, 600), _col(3, 0, 5, 600), _col(4, 5, 5, 600)]
    r = _design(cols)
    xr = (3000 * 0 + 600 * 5 + 0 + 600 * 5) / 4800
    assert r["x"] == pytest.approx(xr, abs=1e-6)                                                  # the raft centroid sits on the resultant
    assert r["reactions"]["resultant"][0] == pytest.approx(r["x"], abs=1e-6)


def test_the_projection_grows_until_the_soil_bears_and_a_fixed_one_that_is_short_fails():
    cols = _grid3(800.0, 4.0)
    soft = DesignBasis(sbc=90.0)
    r = _design(cols, soft)
    assert r["status"] == "ok" and r["detail"]["raft"]["projection"] > 0.3
    short = _design(cols, soft, {"proj": 0.3})
    assert short["status"] == "fail" and any("max soil pressure" in c["text"] and not c["ok"] for c in short["checks"])


def test_a_thin_fixed_raft_fails_punching_and_a_free_one_grows_to_pass():
    cols = _grid3(2000.0, 5.0)
    thin = _design(cols, fixed={"D": 300.0})
    assert thin["D"] == 300.0 and thin["status"] == "fail"
    assert any("punching" in c["text"] and not c["ok"] for c in thin["checks"])
    free = _design(cols)
    assert free["status"] == "ok" and free["D"] > 300.0 and free["D"] % 50 == 0


def test_a_flexible_raft_asked_to_be_rigid_is_flagged_and_not_failed():
    cols = [_col(i + 1, 9.0 * i, 0.0, 2000.0) for i in range(2)] + [_col(i + 3, 9.0 * i, 9.0, 2000.0) for i in range(2)]
    r = _design(cols, DesignBasis(sbc=250.0, ks=3000.0), {"D": 300.0, "method": "rigid"})
    rigid = next(c for c in r["checks"] if c["text"].startswith("rigid method"))
    assert rigid["warn"] and not rigid["ok"] and "flexible" in rigid["text"] and r["detail"]["raft"]["method"] == "rigid"


# ------------------------------------------------------------------------------------------------ the flexible raft
def _wide(P=900.0, L=12.0):
    """Twelve columns, three rows of four, widely spaced: a flexible raft on this soil."""
    return [_col(3 * 0 + 4 * j + i + 1, i * L, j * L, P + 150.0 * ((i + j) % 3)) for j in range(3) for i in range(4)]


SOFT = DesignBasis(sbc=100.0, ks=12000.0)


def test_auto_takes_the_plate_when_the_spacing_is_over_1_75_over_lambda_and_the_strips_when_it_is_not():
    flexible = _design(_wide(), SOFT)
    assert flexible["detail"]["raft"]["method"] == "flexible" and not flexible["detail"]["raft"]["rigidity"]["rigid"]
    assert not any(c["text"].startswith("rigid method") for c in flexible["checks"])
    chk = next(c for c in flexible["checks"] if c["text"].startswith("flexible raft"))
    assert chk["ok"] and "spacing is over the limit" in chk["text"] and "plate on springs" in chk["text"]
    close = _design(_grid3(1500.0, 5.0))
    assert close["detail"]["raft"]["method"] == "rigid" and close["detail"]["raft"]["rigidity"]["rigid"]


def test_the_method_can_be_forced_either_way():
    cols = _grid3(1500.0, 5.0)
    forced = _design(cols, fixed={"method": "flexible"})
    assert forced["detail"]["raft"]["method"] == "flexible" and forced["status"] == "ok"
    assert "the rigid criteria are met but `method` is flexible" in next(c["text"] for c in forced["checks"] if c["text"].startswith("flexible raft"))
    back = _design(_wide(), SOFT, {"method": "rigid"})
    assert back["detail"]["raft"]["method"] == "rigid"
    assert any(c["text"].startswith("rigid method") and c["warn"] for c in back["checks"])


def test_the_plate_shows_the_column_moments_the_rigid_method_misses_on_a_flexible_raft():
    rigid = _design(_wide(), SOFT, {"method": "rigid"})
    plate = _design(_wide(), SOFT, {"method": "flexible"})
    # the rigid method puts the pressure under the raft evenly, so under the columns it finds almost no bottom steel moment;
    # the plate puts the pressure under the columns and its Wood-Armer moment there is large
    assert plate["detail"]["raft"]["steel"]["x"]["Mbot"] > 10 * max(rigid["detail"]["raft"]["steel"]["x"]["Mbot"], 1.0)
    assert plate["detail"]["raft"]["steel"]["x"]["Mtop"] < rigid["detail"]["raft"]["steel"]["x"]["Mtop"]       # and less hogging between them


def test_the_plate_governs_bearing_and_settlement_and_says_so():
    r = _design(_wide(), SOFT)
    texts = " ".join(c["text"] for c in r["checks"])
    for part in ("plate on Winkler springs", "worst point", "between adjacent columns", "Wood-Armer", "one-way shear along X", "punching"):
        assert part in texts
    st = r["detail"]["raft"]["settlement"]
    assert st["max"] > st["average"] > 0 and st["tilt"] > 0
    pl = r["detail"]["raft"]["plate"]
    assert pl["nodes"][0] > 10 and pl["rigid_D"] > 0 and pl["nu"] == rf.NU_CONCRETE
    assert r["pressure"]["q_max"] > r["pressure"]["q_min"] >= 0


def test_the_plate_soil_carries_every_factored_and_service_case_exactly():
    cols = _wide()
    ld = rf.Loads(cols)
    plan = rf.Plan(-0.7, -0.7, 36.7, 24.7)
    fl = rf.FlexRaft(SOFT, ld, plan, 700.0)
    for case in list(rf._factored(ld, plan)) + list(rf._service_columns(ld, plan)):
        r = fl.solve(case)
        assert float((r["q"].ravel() * fl.plate.trib).sum()) == pytest.approx(float(np.sum(case["P"])), rel=1e-6)
        assert (r["q"] >= 0).all()


def test_the_plate_design_is_symmetric_for_a_symmetric_raft():
    cols = [_col(i + 1, x, y, 1200.0) for i, (x, y) in enumerate([(0, 0), (12, 0), (0, 12), (12, 12)])]
    r = _design(cols, SOFT, {"method": "flexible"})
    st = r["detail"]["raft"]["steel"]
    assert st["x"]["Mbot"] == pytest.approx(st["y"]["Mbot"], rel=2e-2) and st["x"]["Mtop"] == pytest.approx(st["y"]["Mtop"], rel=2e-2)


def test_a_thin_fixed_flexible_raft_fails_and_a_free_one_grows_to_pass():
    cols = _wide(2000.0)
    thin = _design(cols, SOFT, {"method": "flexible", "D": 300.0})
    assert thin["D"] == 300.0 and thin["status"] == "fail"
    free = _design(cols, SOFT, {"method": "flexible"})
    assert free["status"] == "ok" and free["D"] > 300.0 and free["D"] % 50 == 0


def test_the_projection_of_a_flexible_raft_grows_until_the_plate_bears():
    cols = _wide(3000.0)
    r = _design(cols, DesignBasis(sbc=90.0, ks=10800.0), {"method": "flexible"})
    assert r["detail"]["raft"]["projection"] > 0.3 and r["pressure"]["q_max"] <= 90.0 + 1e-6
    short = _design(cols, DesignBasis(sbc=90.0, ks=10800.0), {"method": "flexible", "proj": 0.3})
    assert short["status"] == "fail" and any("max soil pressure" in c["text"] and not c["ok"] for c in short["checks"])


def test_a_raft_needs_two_columns_and_a_group_failing_returns_the_reason():
    assert "failed" in _design([_col(1, 0, 0, 1000)])


def test_the_plot_line_clamps_the_raft():
    from p2s.model import Rect
    cols = _grid3(1500.0, 5.0)
    plot = Rect(-0.5, -0.5, 11.0, 11.0)
    r = _design(cols, plot=plot)
    xs = [p[0] for p in r["outlines"][0]]
    assert min(xs) >= -0.5 - 1e-9 and max(xs) <= 11.0 + 1e-9


def test_settlement_is_the_pressure_over_ks_and_checked_against_is_1904():
    cols = _grid3(1500.0, 5.0)
    b = DesignBasis(sbc=150.0, ks=20000.0)
    r = _design(cols, b)
    s = r["detail"]["raft"]["settlement"]
    ks = soil.ks_for(b, min(r["Bx"], r["By"]))
    assert s["ks"] == pytest.approx(ks) and s["assumed"] is False
    assert s["average"] == pytest.approx(1000 * 1.10 * 9 * 1500.0 / (r["Bx"] * r["By"]) / ks, rel=1e-6)
    assert s["limit"] == 75.0
    assert not any("assumed soil data" in c["text"] for c in r["checks"])


# ------------------------------------------------------------------------------------------------ the sample building on a raft
@pytest.fixture(scope="module")
def raft_job(tmp_path_factory):
    from p2s.outputs import results_json
    from p2s.pipeline import run
    base = ProjectDoc.model_validate(json.loads(SAMPLE_DOC.read_text()))
    st, _ = frame(base)
    d = base.model_copy(update={"structure": st}).to_json()
    cols = list(d["structure"]["columns"])
    first = next(iter(d["structure"]["footings"].values()))
    d["structure"]["footings"].clear()
    d["structure"]["footings"]["RF1"] = dict(first, type="fdn.raft.flat", columns=cols, params={})
    f = tmp_path_factory.mktemp("raft") / "raft.json"
    f.write_text(json.dumps(d))
    job = run(str(f), log=lambda *a: None)
    return job, json.loads(json.dumps(results_json.build(job))), d


def test_the_sample_on_one_raft_converges_and_every_member_passes(raft_job):
    job, r, _ = raft_job
    assert r["summary"]["all_pass"] and r["summary"]["converged"]
    (f,) = r["footings"]
    assert f["id"] == "RF1" and f["type"] == "fdn.raft.flat" and f["status"] == "ok" and len(f["columns"]) == 24
    assert f["shape"]["kind"] == "raft" and f["classification"]["columns"] == 24
    assert set(f["params"]) == {"D", "proj", "method"} and f["params"]["D"]["mode"] == "auto" and f["params"]["method"]["mode"] == "auto"
    assert f["type_source"] == "user"


def test_the_raft_steel_carries_the_strip_moments(raft_job):
    from p2s.codes import is456
    job, r, d = raft_job
    f = r["footings"][0]
    det = f["detail"]["raft"]
    basis = job.project.basis
    for ax in ("x", "y"):
        dd = det["d"][ax]
        for face, key in (("bottom", "Mpos"), ("top", "Mneg")):
            m = max(abs(s[key]) / s["width"] for s in det["strips"][ax])
            ast = is456.ast_singly(m * 1e6, basis.fck_footing, basis.fy, 1000.0, dd)
            dia, sp = det["bars"][ax][face][:2]
            assert math.pi * dia ** 2 / 4 * 1000 / sp >= ast - 1e-6
            assert det["steel"][ax][face] >= max(ast, 0.0012 * 1000 * f["D"]) - 1e-6


def test_the_raft_statics_close_for_the_column_loads_of_the_building(raft_job):
    job, r, _ = raft_job
    f = r["footings"][0]
    cols = {c["id"]: c["P_service"] for c in f["reactions"]["columns"]}
    assert sum(cols.values()) == pytest.approx(f["P_service"], abs=1e-3)                          # the export rounds to 1e-4
    # the soil pressure under DL+LL times the raft area, less the 10 % allowance, is the column load
    assert f["pressure"]["q_max"] * f["Bx"] * f["By"] >= 1.10 * f["P_service"] - 1e-6
    ex = next(c for c in f["checks"] if c["text"].startswith("load resultant"))
    assert ex["ok"]                                                                              # the raft is centred on its load


def test_the_raft_reaches_the_schedules_the_bar_schedule_and_the_report(raft_job):
    from p2s.outputs import bbs, schedules
    job, r, _ = raft_job
    sched = schedules.build(job)["footings"]
    (row,) = sched["rows"]
    assert "x" in row["size"] and row["status"] == "ok"
    b = bbs.BBS(job.project.basis) if hasattr(bbs, "BBS") else None
    if b is not None:
        bbs.footings(b, job)
        mine = [x for x in b.rows if x["member"] == "RF1"]
        assert len(mine) == 4                                                                    # bottom and top bars along X and along Y
        assert sum(x["n"] for x in mine) > 100 and all(x["length_mm"] > 10000 for x in mine)


def test_the_raft_may_not_be_a_project_default_and_must_take_every_column(raft_job):
    job, r, d = raft_job
    d2 = copy.deepcopy(d)
    d2["defaults"] = {"footing": "fdn.raft.flat"}
    with pytest.raises(Exception, match="cannot be a default"):
        ProjectDoc.model_validate(d2)
    d3 = copy.deepcopy(d)
    d3["structure"]["footings"]["RF1"]["columns"] = d3["structure"]["footings"]["RF1"]["columns"][:10]
    found = errors(check(ProjectDoc.model_validate(d3)))
    assert any(n["code"] == "TYPE-RULE" and "leaves out" in n["message"] for n in found)


def test_a_fixed_thickness_that_is_too_thin_fails_the_sample_raft(tmp_path, raft_job):
    from p2s.outputs import results_json
    from p2s.pipeline import run
    _, _, d = raft_job
    d = copy.deepcopy(d)
    d["structure"]["footings"]["RF1"]["params"] = {"D": 300}
    f = tmp_path / "thin.json"
    f.write_text(json.dumps(d))
    r = json.loads(json.dumps(results_json.build(run(str(f), log=lambda *a: None))))
    (fo,) = r["footings"]
    assert fo["D"] == 300 and fo["status"] == "fail" and fo["params"]["D"]["mode"] == "fixed"
    assert any(not c["ok"] and "punching" in c["text"] for c in fo["checks"]) or any(not c["ok"] for c in fo["checks"])


# ------------------------------------------------------------------------------------------------ the engine chooses a raft
def test_footings_that_overlap_and_are_not_in_a_line_become_a_raft(tmp_path):
    from test_demo_drawing import DEMO, DEMO_FILE, answers
    from p2s import pipeline
    from p2s.setup_project import build_config
    shutil.copy(DEMO, tmp_path / DEMO_FILE)
    json.dump(build_config(answers(), str(tmp_path)), open(tmp_path / "project.json", "w"))
    job = pipeline.run(str(tmp_path), log=lambda *a: None)
    rafts = [f for f in job.footings if f["type"] == "fdn.raft.flat"]
    assert rafts, "the demo drawing has clusters of footings that overlap and are not in a line"
    for f in rafts:
        assert len(f["columns"]) >= 2 and f["status"] == "ok"
        assert "not in a line" in f["auto_reason"]
    assert any(n["code"] == "FDN-AUTO" and "raft" in n["message"] for n in job.notes)
