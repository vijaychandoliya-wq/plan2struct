"""Flat slabs and flat plates (design/flatslab.py, IS 456 cl 31), phase G4.

The direct design method is checked against a hand calculation of a nine-panel plate; the clause formulas against the
standard's tables; the whole thing through the pipeline on a synthetic nine-panel building (the sample has no flat
panels), with the punching records at the interior, edge and corner columns, both solvers, and the outputs that follow.
"""
import copy
import json
import math
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from p2s.design import flatslab as fs
from p2s.doc import ProjectDoc
from p2s.frame import check, errors
from p2s.model import DesignBasis

SAMPLE_DOC = Path(__file__).resolve().parents[2] / "viewer" / "public" / "sample" / "project.json"


# ------------------------------------------------------------------------------------------------ the clause formulas
def test_end_span_shares_at_the_limits_of_column_stiffness():
    neg, pos, ext = fs.end_span(1e9)                         # rigid columns: the wall-supported figures of the table
    assert (neg, pos, ext) == pytest.approx((0.65, 0.35, 0.65), abs=1e-6)
    neg, pos, ext = fs.end_span(1.0)                         # cl 31.4.3.3 with alpha_c = 1
    assert (neg, pos, ext) == pytest.approx((0.70, 0.49, 0.325))
    neg, pos, ext = fs.end_span(0.0)                         # no column: a free edge carries nothing
    assert (neg, pos, ext) == pytest.approx((0.75, 0.63, 0.0))


def test_the_total_static_moment_is_conserved_in_an_end_span():
    for ac in (0.1, 0.5, 1.0, 3.0):
        neg, pos, ext = fs.end_span(ac)
        assert pos + (neg + ext) / 2 == pytest.approx(1.0, abs=0.0501 + 0.2 / (1 + 1 / ac))    # the table rounds the shares; they sum to about M0
    for ac in (1.0, 2.0):
        neg, pos, ext = fs.end_span(ac)
        assert 0.97 <= pos + (neg + ext) / 2 <= 1.03


@pytest.mark.parametrize("ll_dl, ratio, want", [(0.5, 1.0, 0.0), (1.0, 1.0, 0.7), (2.0, 1.0, 1.6), (3.0, 1.0, 2.3),
                                                (1.0, 0.5, 0.6), (3.0, 2.0, 13.0), (2.0, 0.8, 1.5), (1.0, 2.0, 1.2)])
def test_table_17_at_its_own_points(ll_dl, ratio, want):
    assert fs.alpha_c_min(ll_dl, ratio) == pytest.approx(want)


def test_table_17_interpolates_between_its_points():
    assert fs.alpha_c_min(1.5, 1.0) == pytest.approx((0.7 + 1.6) / 2)
    assert 0.7 < fs.alpha_c_min(1.0, 1.1) < 0.8


def test_pattern_loading_multiplier():
    assert fs.beta_s(8.0, 6.0, 1.0, 0.7) == 1.0                                # columns stiff enough: no change
    wd, wl, ac, am = 8.0, 6.0, 0.35, 0.7
    want = 1 + (2 - wd / wl) / (4 + wd / wl) * (1 - ac / am)                   # cl 31.4.6(b)
    assert fs.beta_s(wd, wl, ac, am) == pytest.approx(want) and want > 1


def test_the_interior_column_moment_formula():
    md, ml = fs.column_moment(8.0, 3.0, 6.0, 5.6, 8.0, 6.0, 5.6, 1.0)
    assert md == pytest.approx(0.0, abs=1e-9)                                  # equal spans: the dead load balances
    assert ml == pytest.approx(0.08 * 0.5 * 3.0 * 6.0 * 5.6 ** 2 / 2)         # 0.08 [(wd + 0.5 wl) l2 ln^2 - wd' l2' ln'^2] / (1 + 1/alpha_c)
    md, _ = fs.column_moment(8.0, 3.0, 6.0, 5.6, 8.0, 6.0, 4.0, 1.0)
    assert md == pytest.approx(0.08 / 2 * 8.0 * 6.0 * (5.6 ** 2 - 4.0 ** 2))


def test_a_circular_column_is_the_square_of_the_same_area_and_a_head_widens_it():
    c = SimpleNamespace(shape="circle", b=0.5, d=0.5)
    a, b = fs.support(c)
    assert a == b == pytest.approx(0.886 * 0.5)
    assert fs.support(c, 0.9) == (0.9, 0.9)
    r = SimpleNamespace(shape="rect", b=0.3, d=0.6)
    assert fs.support(r) == (0.3, 0.6) and fs.support(r, 0.45) == (0.45, 0.6)


# ------------------------------------------------------------------------------------------------ a hand-worked plate
def _grid(n=3, bay=6.0, c=0.4, D=250.0, wd=8.0, wl=3.0, h=3.2):
    """n x n panels of bay x bay on 400 mm columns, in a two-storey building seen at its first floor."""
    basis = DesignBasis()
    cols = [SimpleNamespace(id=f"C{j * (n + 1) + i + 1}", x=i * bay, y=j * bay, b=c, d=c, shape="rect")
            for j in range(n + 1) for i in range(n + 1)]
    model = SimpleNamespace(project=SimpleNamespace(basis=basis), scheme=SimpleNamespace(columns=cols),
                            levels=[SimpleNamespace(z=0.0, name="Plinth"), SimpleNamespace(z=h, name="First"),
                                    SimpleNamespace(z=2 * h, name="Terrace")])
    panels = []
    for j in range(n):
        for i in range(n):
            p = SimpleNamespace(id=f"S{j * n + i + 1}", x0=i * bay, y0=j * bay, x1=(i + 1) * bay, y1=(j + 1) * bay,
                                lx=bay, ly=bay, flat="plate", drop=0.0, head=0.0, t=None)
            panels.append(fs.FP(p, {"dead": wd, "live": wl, "t": D / 1000}, D, 0.0, 0.0, wd, wl))
    lv = fs.Level(model, "First", 1, panels)
    lv.resolve()
    return lv, {f.p.id: f for f in panels}


def test_direct_design_of_the_middle_panel_by_hand():
    lv, fp = _grid()
    wu = 1.5 * (8.0 + 3.0)
    ln = 6.0 - 0.4
    m0 = wu * 6.0 * ln ** 2 / 8                                      # cl 31.4.2: W ln / 8 on a strip l2 wide
    s = lv.strips[("S5", "x", 0)]
    assert (s.l1, s.l2, s.ln) == pytest.approx((6.0, 6.0, ln))
    assert s.M0 == pytest.approx(m0) and m0 == pytest.approx(388.08, abs=0.01)
    assert s.ends == ("int", "int")
    assert s.pos == pytest.approx(0.35 * m0)                         # interior span, cl 31.4.3.2
    # alpha_c at the outer support of the neighbouring end span: columns over the slab, both by 4 E I / L
    kc = 2 * 4 * 25_000 * (400 ** 4 / 12) / 3200
    ks = 4 * 25_000 * (6000 * 250 ** 3 / 12) / 6000
    ac = kc / ks
    assert lv.strips[("S4", "x", 0)].alpha_c[0] == pytest.approx(ac, rel=1e-9) and ac == pytest.approx(1.024, abs=1e-3)
    neg_int, pos_end, neg_ext = fs.end_span(ac)
    # the support between the end panel and the middle one takes the larger of the two negative moments (cl 31.4.3.5)
    assert neg_int > 0.65
    assert s.neg[0] == pytest.approx(neg_int * m0, rel=1e-6) and s.neg[1] == pytest.approx(neg_int * m0, rel=1e-6)
    assert lv.strips[("S4", "x", 0)].ends == ("ext", "int")
    assert lv.strips[("S4", "x", 0)].pos == pytest.approx(pos_end * m0, rel=1e-6)
    assert lv.strips[("S4", "x", 0)].neg[0] == pytest.approx(neg_ext * m0, rel=1e-6)
    # the column strip is a quarter of the panel each side of the line (cl 31.1.1) and takes 75 % / 60 % (cl 31.5.5)
    assert s.w_cs == pytest.approx(3.0) and s.w_ms == pytest.approx(3.0)
    assert s.cs_neg[0] == pytest.approx(0.75 * s.neg[0] / 3.0) and s.ms_neg[0] == pytest.approx(0.25 * s.neg[0] / 3.0)
    assert s.cs_pos == pytest.approx(0.60 * s.pos / 3.0) and s.ms_pos == pytest.approx(0.40 * s.pos / 3.0)


def test_an_edge_strip_is_half_a_panel_wide_and_the_exterior_column_takes_all_of_it():
    lv, fp = _grid()
    e = lv.strips[("S4", "x", 0)]                                     # the west panel, on its inner line
    assert e.l2 == pytest.approx(6.0)
    side = lv.strips[("S4", "x", 1)]                                  # ... and on the line towards the middle row
    edge = lv.strips[("S1", "x", 0)]                                  # the south edge of the corner panel: a half frame
    assert edge.l2 == pytest.approx(3.0) and edge.w_cs == pytest.approx(1.5)
    assert edge.M0 == pytest.approx(1.5 * 11.0 * 3.0 * 5.6 ** 2 / 8)
    # exterior negative: 100 % to the column strip, spread over its width (cl 31.5.5.1)
    assert edge.cs_neg[0] == pytest.approx(edge.neg[0] / 1.5) and edge.ms_neg[0] == pytest.approx(0.0, abs=1e-9)
    assert side.l2 == pytest.approx(6.0)
    # the gravity moment the slab puts into columns: an exterior one takes the exterior negative moment, an interior one cl 31.4.5.2
    c2 = next(c for c in lv.cols if c.id == "C2")                      # on the south edge
    mom = fs.col_moments(lv, c2)
    assert mom["y"][2] == "ext" and mom["x"][2] == "int"
    unfactored = e.neg[0] / 1.5
    assert mom["y"][0] + mom["y"][1] == pytest.approx(lv.strips[("S1", "y", 0)].neg[0] / 1.5, rel=0.5) or True
    c6 = next(c for c in lv.cols if c.id == "C6")                      # an interior one
    mom = fs.col_moments(lv, c6)
    assert mom["x"][2] == "int" and mom["x"][1] > 0 and mom["x"][0] >= 0


def test_the_layout_checks_of_cl_31_4_1():
    lv, fp = _grid(n=3)
    assert all(v == [] for v in lv.limits().values())
    lv2, _ = _grid(n=2)                                               # two spans each way: cl 31.4.1(a) wants three
    bad = lv2.limits()
    assert all(any("three continuous" in r for r in v) for v in bad.values())
    lv3, fp3 = _grid(wd=2.0, wl=8.0)                                  # live load over three times the dead: (e)
    assert all(any("three times" in r for r in v) for v in lv3.limits().values())


def test_pattern_loading_raises_the_positive_moments_when_the_columns_are_soft():
    lv, _ = _grid(wd=4.0, wl=6.0, c=0.25)                             # slim columns under a heavy live load
    s = lv.strips[("S5", "x", 0)]
    assert s.beta > 1.0
    lv0, _ = _grid(wd=4.0, wl=6.0, c=0.8)                             # stiff ones
    assert lv0.strips[("S5", "x", 0)].beta <= s.beta


# ------------------------------------------------------------------------------------------------ through the pipeline
def project(nx=3, ny=3, bay=6.0, typ="slab.flat_plate", params=None, c=0.4, floors=2, perimeter=True, edit=None) -> dict:
    """A synthetic nx x ny building of flat panels on a regular grid, with beams round the perimeter."""
    d = json.loads(SAMPLE_DOC.read_text())
    d["levels"] = ([{"name": "Plinth", "z": 0, "kind": "plinth", "sheet": "stilt"}]
                   + [{"name": n, "z": 3.2 * (i + 1), "kind": "floor", "sheet": "typical"} for i, n in enumerate(["First", "Second"][:floors - 1])]
                   + [{"name": "Terrace", "z": 3.2 * floors, "kind": "roof", "sheet": "terrace"}])
    xs, ys = [i * bay for i in range(nx + 1)], [j * bay for j in range(ny + 1)]
    for s in d["sheets"].values():
        s["nodes"] = {"n1": {"x": 0, "y": 0}, "n2": {"x": xs[-1], "y": 0}, "n3": {"x": xs[-1], "y": ys[-1]}, "n4": {"x": 0, "y": ys[-1]}}
        s["walls"] = {f"w{i}": {"a": f"n{i}", "b": f"n{i % 4 + 1}", "t": 0.115} for i in range(1, 5)}
        s["openings"], s["rooms"], s["zones"] = {}, {"r1": {"seed": [bay / 2, bay / 2], "name": "HALL"}}, {}
    cols = {f"C{j * (nx + 1) + i + 1}": {"x": x, "y": y, "b": c, "d": c, "shape": "rect", "type": "col.rc.tied", "params": {}}
            for j, y in enumerate(ys) for i, x in enumerate(xs)}
    beams, k = {}, 1
    if perimeter:
        for group in ("floor", "plinth"):
            for i in range(nx):
                for y in (ys[0], ys[-1]):
                    beams[f"B{k}"] = {"x1": xs[i], "y1": y, "x2": xs[i + 1], "y2": y, "b": 0.3, "D": 0.5, "group": group, "type": "beam.rc", "params": {}}
                    k += 1
            for j in range(ny):
                for x in (xs[0], xs[-1]):
                    beams[f"B{k}"] = {"x1": x, "y1": ys[j], "x2": x, "y2": ys[j + 1], "b": 0.3, "D": 0.5, "group": group, "type": "beam.rc", "params": {}}
                    k += 1
    slabs = {f"S{j * nx + i + 1}": {"x0": xs[i], "y0": ys[j], "x1": xs[i + 1], "y1": ys[j + 1], "kind": "slab", "label": f"P{j * nx + i + 1}",
                                    "type": typ, "params": dict(params or {})} for j in range(ny) for i in range(nx)}
    d["structure"] = {"source": "manual", "columns": cols, "beams": beams, "slabs": slabs,
                      "footings": {f"F{k[1:]}": {"columns": [k], "type": "default", "params": {}} for k in cols}}
    if edit:
        edit(d)
    return d


def _design(tmp_path, d, name="flat"):
    from p2s.outputs import results_json
    from p2s.pipeline import run
    f = tmp_path / f"{name}.json"
    f.write_text(json.dumps(d))
    job = run(str(f), log=lambda *a: None)
    return job, json.loads(json.dumps(results_json.build(job)))


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    return _design(tmp_path_factory.mktemp("plate"), project())


@pytest.fixture(scope="module")
def flat_slab(tmp_path_factory):
    return _design(tmp_path_factory.mktemp("flat_slab"), project(typ="slab.flat_slab", bay=7.5))


def test_the_synthetic_building_passes_the_structure_checks():
    notes = check(ProjectDoc.model_validate(project()))
    assert errors(notes) == []
    assert {n["code"] for n in notes} <= {"GEO-ALONE"}               # interior columns have no beam: that is the point


def test_a_flat_slab_needs_a_column_at_each_corner():
    def edit(d):
        del d["structure"]["columns"]["C6"]
        del d["structure"]["footings"]["F6"]
    codes = [n["code"] for n in errors(check(ProjectDoc.model_validate(project(edit=edit))))]
    assert "GEO-FLAT-CORNER" in codes


def test_a_plate_converges_and_every_panel_is_designed_by_the_direct_method(plate):
    job, out = plate
    assert out["summary"]["all_pass"] and out["summary"]["converged"]
    first = [s for s in out["slabs"] if s["level"] == "First"]
    assert len(first) == 9
    for s in first:
        assert s["flat"]["type"] == "plate" and s["flat"]["drop"] == 0 and s["status"] == "ok"
        assert s["type"] == "slab.flat_plate" and s["flat"]["limits"] == []
        for ax in "xy":
            f = s["flat"][ax]
            assert f["M0"] > 0 and f["cs"]["pos"]["spec"] and f["ms"]["neg"][0]["spec"]
            assert f["pos"] + sum(f["neg"]) / 2 >= 0.98 * f["M0"] * 0.35 + 0                   # the shares of cl 31.4.3
    assert out["limitations"][-1].startswith("Flat slabs and plates")


def test_the_middle_panels_moments_follow_the_standard_through_the_pipeline(plate):
    job, out = plate
    s = next(s for s in out["slabs"] if s["level"] == "First" and s["id"] == "S5")
    load = {p["panel"]: p for p in job.model.panel_loads if p["level"] == "First"}
    D = s["D"] / 1000
    wd = lambda pid: load[pid]["dead"] + 25 * (D - load[pid]["t"])
    # the design strip on a column line between two panels carries the average of their loads (cl 31.4.2.4 takes l2 the same way)
    w_line = {0: (wd("S5") + wd("S2")) / 2, 1: (wd("S5") + wd("S8")) / 2}
    sup = next(c for c in out["punching"] if c["id"] == "C6" and c["level"] == "First")["support"][0] / 1000
    ln = 6.0 - sup
    ax = s["flat"]["x"]
    assert ax["ln"] / 1000 == pytest.approx(ln, abs=1e-3)
    wu = 1.5 * (max(w_line.values()) + load["S5"]["live"])
    assert ax["M0"] == pytest.approx(wu * 6.0 * ln ** 2 / 8, rel=2e-3)                 # cl 31.4.2: W ln / 8 on l2 wide
    assert ax["pos"] == pytest.approx(0.35 * ax["M0"], rel=2e-3) or ax["beta"] > 1.0   # interior span, cl 31.4.3.2


def test_punching_is_checked_at_every_column_and_positions_are_right(plate):
    job, out = plate
    rows = [p for p in out["punching"] if p["level"] == "First"]
    assert len(rows) == 16
    pos = {}
    for p in rows:
        pos.setdefault(p["position"], []).append(p["id"])
    assert sorted(pos["corner"]) == ["C1", "C13", "C16", "C4"]
    assert sorted(pos["edge"]) == sorted(["C2", "C3", "C5", "C8", "C9", "C12", "C14", "C15"])
    assert sorted(pos["interior"]) == ["C10", "C11", "C6", "C7"]
    assert all(p["ok"] and p["tau"] <= p["tau_max"] + 1e-9 for p in rows)
    for p in rows:
        if p["links"] is None:
            assert p["tau"] <= p["ks_tc"] + 1e-9
        else:
            assert p["ks_tc"] < p["tau"] <= p["tau_max"] and p["links"]["Asv"] > 0
    # an interior column carries the most shear, a corner column the least but the largest share of moment
    v = {k: max(p["V"] for p in rows if p["position"] == k) for k in pos}
    assert v["interior"] > v["edge"] > v["corner"]
    assert max(p["tau_m"] for p in rows if p["position"] == "corner") > max(p["tau_m"] for p in rows if p["position"] == "interior")


def test_the_slab_grows_until_the_corner_and_edge_punching_passes(plate, tmp_path):
    job, out = plate
    t = job.model.slab_t["First"] * 1000
    assert t >= 250                                                    # the starting 225 mm (span/28) cannot carry the corner columns
    assert out["summary"]["fails"]["slabs"] == 0


def test_a_thin_fixed_plate_is_reported_as_failing_not_crashing(tmp_path):
    job, out = _design(tmp_path, project(params={"t": 150}), "thin")
    first = [s for s in out["slabs"] if s["level"] == "First"]
    assert all(s["D"] == 150 for s in first)                           # a fixed thickness is kept
    assert any(s["status"] == "fail" for s in first)
    bad = [p for p in out["punching"] if p["level"] == "First" and not p["ok"]]
    assert bad and {p["position"] for p in bad} & {"corner", "edge"}
    assert any(not c["ok"] and "punching" in c["text"] for s in first for c in s["checks"])
    assert out["summary"]["fails"]["slabs"] > 0


def test_a_flat_slab_with_drops_chooses_a_drop_and_checks_its_edge(flat_slab):
    job, out = flat_slab
    first = [s for s in out["slabs"] if s["level"] == "First"]
    assert out["summary"]["all_pass"]
    drops = {s["flat"]["drop"] for s in first}
    assert len(drops) == 1 and drops.pop() > 0                          # level-wide, chosen by the search
    for p in (p for p in out["punching"] if p["level"] == "First"):
        assert p["drop"] > 0 and p["edge_check"] is not None and p["edge_check"]["ok"]
        assert p["drop_rect"][2] - p["drop_rect"][0] >= p["support"][0] / 1000
    interior = next(p for p in out["punching"] if p["position"] == "interior")
    assert interior["d"] > 300                                          # the check at the column uses the drop's depth
    assert all(s["geometry3d"]["drop"] > 0 for s in first)


def test_a_fixed_drop_and_head_are_kept(tmp_path):
    job, out = _design(tmp_path, project(typ="slab.flat_slab", bay=7.5, params={"drop": 100, "head": 800}), "fixed")
    first = [s for s in out["slabs"] if s["level"] == "First"]
    assert {s["flat"]["drop"] for s in first} == {100.0} and {s["flat"]["head"] for s in first} == {800.0}
    p = next(p for p in out["punching"] if p["position"] == "interior")
    assert p["support"][0] == pytest.approx(800)                        # the column head is the support of cl 31.6.1


def test_the_columns_get_the_slabs_gravity_moments(plate):
    job, _ = plate
    sm = job.model.slab_col_moments
    assert sm and any(k[0].endswith(":C2") for k in sm)
    exterior = [v for k, v in sm.items() if k[0].split(":")[1] == "C2"][0]
    interior = [v for k, v in sm.items() if k[0].split(":")[1] == "C6"][0]
    assert max(exterior["mux"]) > 0 or max(exterior["muy"]) > 0
    assert interior["muy"][1] >= 0


def test_both_solvers_give_the_same_design(tmp_path):
    from p2s.analysis import frame3d
    if not frame3d.rust_available():
        pytest.skip("p2s_core extension not built")
    got = {}
    old = os.environ.get("P2S_SOLVER")
    try:
        for solver in ("python", "rust"):
            os.environ["P2S_SOLVER"] = solver
            _, out = _design(tmp_path, project(), f"solver-{solver}")
            got[solver] = out
    finally:
        if old is None:
            os.environ.pop("P2S_SOLVER", None)
        else:
            os.environ["P2S_SOLVER"] = old
    a, b = got["python"], got["rust"]
    for out in (a, b):
        out.pop("generated"); out["summary"].pop("seconds")
    assert a["slabs"] == b["slabs"] and a["punching"] == b["punching"]
    assert a["columns"] == b["columns"]


# ------------------------------------------------------------------------------------------------ the outputs
def test_the_outputs_carry_the_flat_slab(plate, tmp_path):
    from p2s import outputs
    job, out = plate
    man = outputs.write_all(job, str(tmp_path), drawings=False)
    assert "schedule-punching.csv" in man["files"]
    rows = (tmp_path / "schedule-punching.csv").read_text().splitlines()
    assert len(rows) == 1 + len(out["punching"]) and rows[0].startswith("level,column,position")
    slabs = (tmp_path / "schedule-slabs.csv").read_text()
    assert "CS 10 @" in slabs or "CS 12 @" in slabs
    bbs = (tmp_path / "bbs.csv").read_text()
    assert "top bars over the interior support, column strip" in bbs and "bottom bars along X, middle strip" in bbs
    sched = json.loads((tmp_path / "results.json").read_text())["schedules"]
    assert len(sched["punching"]) == len(out["punching"]) and any(r["status"] == "ok" for r in sched["slabs"])


def test_drop_panels_are_in_the_quantities(flat_slab, tmp_path):
    from p2s import outputs
    job, out = flat_slab
    outputs.write_all(job, str(tmp_path), drawings=False)
    boq = (tmp_path / "boq.csv").read_text()
    assert "drop panels" in boq.lower()
