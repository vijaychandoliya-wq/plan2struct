"""Phase D footings: combined, trapezoidal and strap footings, and the rules that choose them (plan section 6.1).

The design kernels are checked against hand calculations on synthetic columns; the rules, the record contract and
the writers are checked through design runs of the sample building with the soil, the plot or a limit of the rules
changed, so each case is one the rules really meet.

The scenarios run with the joint-shear check off (basis joint_shear = false). That check grows the columns, which adds
load and so pad size, and these cases are written around the pad sizes of the columns without it. The default sample
is covered, joint check on, by the golden fixture."""
import copy
import csv
import json
import math
from pathlib import Path

import numpy as np
import pytest

from p2s.design import combined as cb
from p2s.design import footings as ft
from p2s.doc import ProjectDoc
from p2s.frame import check, errors, frame
from p2s.model import DesignBasis, Rect
from p2s.types import check_defaults

SAMPLE_DOC = Path(__file__).resolve().parents[2] / "viewer" / "public" / "sample" / "project.json"
PLOT_TIGHT_WEST = [[-0.2, -3.0], [17.5, -3.0], [17.5, 13.0], [-0.2, 13.0]]       # C1, C7, C13, C19 stand 200 mm from the line


# ------------------------------------------------------------------------------------------------ fixtures
@pytest.fixture(scope="module")
def framed() -> dict:
    doc = ProjectDoc.model_validate(json.loads(SAMPLE_DOC.read_text()))
    st, _ = frame(doc)
    d = doc.model_copy(update={"structure": st}).to_json()
    d["basis"]["joint_shear"] = False
    return d


@pytest.fixture(scope="module")
def scenario(framed, tmp_path_factory):
    """scenario(name, edit) -> (job, results.json as plain data); an edit changes the document, once per name."""
    from p2s.outputs import results_json
    from p2s.pipeline import run
    cache, folder = {}, tmp_path_factory.mktemp("scen")

    def make(name, edit=lambda d: None):
        if name not in cache:
            d = copy.deepcopy(framed)
            edit(d)
            f = folder / f"{name}.json"
            f.write_text(json.dumps(d))
            job = run(str(f), log=lambda *a: None)
            cache[name] = (job, json.loads(json.dumps(results_json.build(job))))
        return cache[name]
    return make


@pytest.fixture(scope="module")
def job(scenario):
    """The sample on the footing scenarios' basis (joint check off), in place of the session-wide sample job."""
    return scenario("sample")[0]


def _sbc(v):
    return lambda d: d["basis"].update(sbc=v)


def _by_id(results, fid):
    return next(f for f in results["footings"] if f["id"] == fid)


def _shoelace(poly):
    a = cx = cy = 0.0
    for i in range(len(poly)):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % len(poly)]
        cr = x0 * y1 - x1 * y0
        a += cr
        cx += (x0 + x1) * cr
        cy += (y0 + y1) * cr
    a /= 2
    return abs(a), (cx / (6 * a), cy / (6 * a))


def _col(i, x, y, dl, ll, b=0.3, d=0.3, e=0.0, mx=0.0, my=0.0):
    z = lambda p, m1=0.0, m2=0.0: np.array([0.0, 0.0, p, m1, m2, 0.0])    # noqa: E731  (Rz at 2, Rmx at 3, Rmy at 4)
    return cb.Col(f"C{i}", x, y, b, d, z(dl, mx, my), z(ll), z(e))


BASIS = DesignBasis()          # SBC 150, M25, Fe500


# ============================================================================== kernels against hand calculations
def test_strap_reactions_follow_the_hand_calculation():
    """R1 = P1 l / (l - e), R2 = P1 + P2 - R1 (service loads, e from the centre of pad 1 to column 1)."""
    plot = Rect(-0.15, -10.0, 20.0, 10.0)          # column 1 stands 150 mm inside the plot line
    c1, c2 = _col(1, 0.0, 0.0, 400, 100), _col(2, 5.0, 0.0, 700, 200)
    r = cb.design_strap(BASIS, c1, c2, "x", {}, plot, "F1", "test")
    assert r["type"] == "fdn.strap" and r["status"] == "ok"
    pad1, pad2 = r["outlines"]
    a1 = max(p[0] for p in pad1) - min(p[0] for p in pad1)
    assert min(p[0] for p in pad1) == pytest.approx(plot.x0)            # pad 1 flush with the plot line
    P1, P2, l = 500.0, 900.0, 5.0
    e = a1 / 2 - 0.15
    R1 = P1 * l / (l - e)
    R2 = P1 + P2 - R1
    assert r["reactions"]["e"] == pytest.approx(e) and r["reactions"]["l"] == pytest.approx(l)
    assert r["reactions"]["R1"] == pytest.approx(R1, rel=1e-9) and r["reactions"]["R2"] == pytest.approx(R2, rel=1e-9)
    # moments about column 2 balance, and the soil pressures are those of R1 and R2 on the pads
    assert R1 * (l - e) == pytest.approx(P1 * l)
    A1, A2 = _shoelace(pad1)[0], _shoelace(pad2)[0]
    assert r["pressure"]["q_max"] == pytest.approx(max(1.10 * R1 / A1, 1.10 * R2 / A2), rel=1e-6)
    assert 1.10 * R1 / A1 <= BASIS.sbc and 1.10 * R2 / A2 <= BASIS.sbc
    assert r["strap"] == {"x1": 0.0, "y1": 0.0, "x2": 5.0, "y2": 0.0, "b": r["strap"]["b"], "D": r["strap"]["D"]}
    assert r["strap"]["D"] >= r["D"] and r["strap"]["b"] >= 0.3
    assert r["columns"] == ["C1", "C2"] and len(r["outlines"]) == 2


def test_strap_is_refused_for_a_column_that_can_be_centred():
    plot = Rect(-3.0, -10.0, 20.0, 10.0)           # column 1 is 3 m from the line: a pad fits centred
    r = cb.design_strap(BASIS, _col(1, 0.0, 0.0, 400, 100), _col(2, 5.0, 0.0, 700, 200), "x", {}, plot, "F1")
    assert "failed" in r and "plot line" in r["failed"]


def test_combined_rectangle_is_centred_on_the_resultant_with_uniform_pressure():
    cols = [_col(1, 0.0, 0.0, 300, 100), _col(2, 4.0, 0.0, 700, 200), _col(3, 8.0, 0.0, 500, 150)]
    r = cb.design_combined(BASIS, cols, "rect", {}, None, "F1", "test")
    assert r["type"] == "fdn.combined.rect" and r["status"] == "ok" and "failed" not in r
    P = np.array([400.0, 900.0, 650.0])
    xr = float((P * np.array([0.0, 4.0, 8.0])).sum() / P.sum())
    area, (cx, cy) = _shoelace(r["outlines"][0])
    assert cx == pytest.approx(xr, abs=1e-3) and cy == pytest.approx(0.0, abs=1e-3)      # centroid on the load resultant
    q = 1.10 * P.sum() / area
    assert r["pressure"]["uniform"] is True
    assert r["pressure"]["q_max"] == pytest.approx(r["pressure"]["q_min"], rel=1e-6)
    assert r["pressure"]["q_max"] == pytest.approx(q, rel=1e-3) and q <= BASIS.sbc
    assert [c["id"] for c in r["reactions"]["columns"]] == ["C1", "C2", "C3"]
    assert r["strap"] is None and r["outlines"][0][0] != r["outlines"][0][2]


def test_combined_longitudinal_moment_matches_statics():
    """Two equal columns P apart by s on a footing of length L under uniform soil pressure: the moment between them is
    P (2 s - L) / 4 hogging (factored loads)."""
    cols = [_col(1, 0.0, 0.0, 500, 150), _col(2, 4.0, 0.0, 500, 150)]
    r = cb.design_combined(BASIS, cols, "rect", {}, None, "F1")
    L = max(p[0] for p in r["outlines"][0]) - min(p[0] for p in r["outlines"][0])
    Pu = 1.5 * 650.0
    assert r["detail"]["Mu_hog"] == pytest.approx(Pu * (2 * 4.0 - L) / 4, rel=1e-3)


def test_trapezoid_centroid_is_on_the_resultant_when_a_rectangle_would_cross_the_plot_line():
    plot = Rect(-0.15, -10.0, 20.0, 10.0)
    cols = [_col(1, 0.0, 0.0, 300, 100), _col(2, 4.5, 0.0, 700, 200)]
    crosses, over = cb.rect_would_cross(cols, plot)
    assert crosses and over > 0.2
    r = cb.design_combined(BASIS, cols, "trap", {}, plot, "F1", "test")
    assert r["type"] == "fdn.combined.trapezoidal" and r["status"] == "ok"
    poly = r["outlines"][0]
    assert min(p[0] for p in poly) == pytest.approx(plot.x0)            # stays inside the plot line
    area, (cx, cy) = _shoelace(poly)
    xr = (400 * 0.0 + 900 * 4.5) / 1300
    assert cx == pytest.approx(xr, abs=1e-3)                              # centroid under the resultant
    widths = sorted({round(abs(p[1]), 3) for p in poly})
    assert len(widths) == 2 and widths[0] < widths[1]                     # narrow at the light column, wide at the heavy one
    assert r["pressure"]["uniform"] and r["pressure"]["q_max"] == pytest.approx(1.10 * 1300 / area, rel=1e-3)


def test_seismic_moments_and_uplift_enter_the_bearing_check():
    # a column pulled up by the earthquake: DL - E < 0 on its own, balanced only by the other one: flagged, not hidden
    cols = [_col(1, 0.0, 0.0, 100, 20, e=400), _col(2, 4.0, 0.0, 600, 100, e=50)]
    r = cb.design_combined(BASIS, cols, "rect", {}, None, "F1")
    assert "failed" not in r
    assert any("seismic" in c["text"] or "soil pressure" in c["text"] for c in r["checks"])


# ============================================================================== the sample, unchanged
def test_sample_footings_are_untouched_pads_with_the_new_fields(job):
    assert len(job.footings) == 24
    for f in job.footings:
        assert f["type"] == "fdn.isolated.pad" and f["columns"] == [f["column"]] and f["strap"] is None
        assert f["status"] == "ok" and not f.get("auto_reason")
        (poly,) = f["outlines"]
        area, (cx, cy) = _shoelace(poly)
        assert area == pytest.approx(f["Bx"] * f["By"]) and (cx, cy) == pytest.approx((f["x"], f["y"]))
        assert set(f["pressure"]) == {"q_max", "q_min", "uniform", "combo"} and f["pressure"]["combo"] == "DL+LL"
        assert f["reactions"]["columns"] == [{"id": f["column"], "P_service": f["P_service"]}]
    assert not [n for n in job.notes if n["code"] in ("FDN-AUTO", "FDN-COMB", "FDN-PILES", "FDN-GROUP")]


def test_results_json_carries_the_contract_for_a_pad(scenario):
    _, r = scenario("sample")
    f = _by_id(r, "F9")
    for k in ("id", "column", "columns", "x", "y", "Bx", "By", "D", "P_service", "Pu", "qu", "bars_x", "bars_y", "bars", "status",
              "checks", "type", "type_source", "type_reason", "outlines", "strap", "pressure", "reactions", "params", "shape",
              "geometry3d", "classification", "combined_with"):
        assert k in f, k
    assert f["type"] == "fdn.isolated.pad" and f["type_source"] == "auto" and f["strap"] is None
    assert f["shape"]["kind"] == "pad" and f["geometry3d"]["kind"] == "box" and "parts" not in f["geometry3d"]
    assert r["schema"] == "plan2struct/results@2"


# ============================================================================== the rules, through design runs
def test_plot_line_picks_a_strap_with_the_hand_calculated_reactions(job, scenario):
    """SBC 150 puts the pads of C2..C5 over the plot line at y = 13; each has an interior column 4 m away."""
    j, r = scenario("sbc150", _sbc(150))
    f = _by_id(r, "F2")
    assert f["type"] == "fdn.strap" and f["type_source"] == "auto" and f["columns"] == ["C2", "C8"] and f["status"] == "ok"
    assert "plot line" in f["type_reason"] and "strap footing with C8" in f["type_reason"] and "4.00 m" in f["type_reason"]
    # the loads are the same under any footing: the sample's pads carry them
    P = {c: next(x for x in job.footings if x["column"] == c)["P_service"] for c in ("C2", "C8")}
    rx = f["reactions"]
    assert rx["P1"] == pytest.approx(P["C2"], rel=1e-6) and rx["P2"] == pytest.approx(P["C8"], rel=1e-6)
    plot_y1 = r["project"]["plot"][3]
    pad1, pad2 = f["outlines"]
    ys = [p[1] for p in pad1]
    assert max(ys) == pytest.approx(plot_y1)                              # flush with the plot line
    ce = plot_y1 - 12.0
    e = (max(ys) - min(ys)) / 2 - ce
    l = 4.0
    assert rx["e"] == pytest.approx(e, abs=2e-4) and rx["l"] == pytest.approx(l)
    R1 = P["C2"] * l / (l - e)
    assert rx["R1"] == pytest.approx(R1, rel=1e-4) and rx["R2"] == pytest.approx(P["C2"] + P["C8"] - R1, rel=1e-4)
    assert rx["R1"] * (l - rx["e"]) == pytest.approx(rx["P1"] * l, rel=1e-6)
    assert f["strap"]["x1"] == f["strap"]["x2"] == 3.5 and (f["strap"]["y1"], f["strap"]["y2"]) == (12.0, 8.0)
    # the lower pad's pressure is that of R2 on its own area, within the SBC
    q2 = 1.10 * rx["R2"] / _shoelace(pad2)[0]
    q1 = 1.10 * R1 / _shoelace(pad1)[0]
    assert f["pressure"]["q_max"] == pytest.approx(max(q1, q2), rel=1e-3) and max(q1, q2) <= 150.0
    assert f["shape"]["kind"] == "strap" and len(f["geometry3d"]["parts"]) == 2          # second pad, and the strap beam
    assert f["geometry3d"]["parts"][-1]["role"] == "strap"
    assert set(f["params"]) == {"D", "strap_b", "strap_D"} and f["params"]["strap_D"]["value"] == f["strap"]["D"]
    assert j.member_types["footing:F2"].source == "auto"


def test_three_or_more_overlapping_in_a_line_become_a_strip_footing_on_springs(job, scenario):
    """SBC 120: the pads of C14..C17 (3 m apart, in a line) stand 0.10 m from each other: one strip under the run."""
    j, r = scenario("sbc120", _sbc(120))
    f = _by_id(r, "F14")
    assert f["type"] == "fdn.strip.column" and f["type_source"] == "auto" and f["columns"] == ["C14", "C15", "C16", "C17"]
    assert f["column"] == "C14" and f["strap"] is None and len(f["outlines"]) == 1 and f["status"] == "ok"
    assert "0.10 m apart" in f["type_reason"] and "continuous strip footing" in f["type_reason"]
    assert [x["id"] for x in r["footings"] if x["id"] in ("F15", "F16", "F17")] == []      # merged into F14
    area, (cx, cy) = _shoelace(f["outlines"][0])
    P = {c["id"]: c["P_service"] for c in f["reactions"]["columns"]}
    base = {x["column"]: x["P_service"] for x in job.footings}
    assert P == pytest.approx({c: base[c] for c in P})
    xy = {c.id: (c.x, c.y) for c in j.scheme.columns}
    tot = sum(P.values())
    assert cx == pytest.approx(sum(P[c] * xy[c][0] for c in P) / tot, abs=2e-3)               # centred on the load resultant
    assert cy == pytest.approx(sum(P[c] * xy[c][1] for c in P) / tot, abs=2e-3)
    assert not f["pressure"]["uniform"] and f["pressure"]["q_max"] > f["pressure"]["q_min"] and f["pressure"]["q_max"] <= 120.0   # peaks under the columns
    assert f["shape"]["kind"] == "strip" and f["geometry3d"]["profile"] == f["outlines"][0]
    assert set(f["params"]) == {"B", "D", "proj"} and f["detail"]["method"] == "springs"
    assert any(n["code"] == "FDN-AUTO" and n["message"].startswith("F14:") for n in r["notes"])


def test_a_pair_overlapping_is_a_combined_rectangle_with_uniform_pressure(job, scenario):
    """The pads of C20 and C21 stand under 0.3 m apart at SBC 100: two columns are one combined footing on rigid statics."""
    j, r = scenario("sbc100", _sbc(100))
    f = _by_id(r, "F20")
    assert f["type"] == "fdn.combined.rect" and f["columns"] == ["C20", "C21"] and f["strap"] is None
    area, (cx, cy) = _shoelace(f["outlines"][0])
    P = {c["id"]: c["P_service"] for c in f["reactions"]["columns"]}
    xy = {c.id: (c.x, c.y) for c in j.scheme.columns}
    tot = sum(P.values())
    assert cx == pytest.approx(sum(P[c] * xy[c][0] for c in P) / tot, abs=2e-3)
    assert cy == pytest.approx(sum(P[c] * xy[c][1] for c in P) / tot, abs=2e-3)
    assert f["pressure"]["uniform"] and f["pressure"]["q_max"] == pytest.approx(f["pressure"]["q_min"], rel=1e-6)
    assert f["pressure"]["q_max"] == pytest.approx(1.10 * tot / area, rel=1e-3) and f["pressure"]["q_max"] <= 100.0
    assert f["shape"]["kind"] == "combined" and f["geometry3d"]["profile"] == f["outlines"][0]


def test_a_pair_closer_than_300_mm_becomes_one_footing_named_for_the_lower_mark(scenario):
    _, r = scenario("sbc100", _sbc(100))
    f = _by_id(r, "F20")
    assert f["type"] == "fdn.combined.rect" and f["columns"] == ["C20", "C21"]
    assert "F20, F21" in f["type_reason"] and "under the 0.3 m minimum" in f["type_reason"]
    assert "F21" not in {x["id"] for x in r["footings"]}
    assert f["pressure"]["q_max"] == pytest.approx(f["pressure"]["q_min"], rel=1e-6)


def test_a_rectangle_that_would_cross_the_plot_line_gives_a_trapezoid(scenario, monkeypatch):
    monkeypatch.setattr(ft, "STRAP_MAX_SPAN", 2.0)          # no interior column near enough to strap with
    j, r = scenario("trap", lambda d: d["site"].update(plot=PLOT_TIGHT_WEST))
    f = _by_id(r, "F7")
    assert f["type"] == "fdn.combined.trapezoidal" and f["columns"] == ["C7", "C8"] and f["status"] == "ok"
    assert "a rectangle would cross the plot line" in f["type_reason"] and "no interior column" in f["type_reason"]
    poly = f["outlines"][0]
    assert min(p[0] for p in poly) == pytest.approx(-0.2)
    area, (cx, cy) = _shoelace(poly)
    P = {c["id"]: c["P_service"] for c in f["reactions"]["columns"]}
    xy = {c.id: (c.x, c.y) for c in j.scheme.columns}
    tot = sum(P.values())
    assert cx == pytest.approx(sum(P[c] * xy[c][0] for c in P) / tot, abs=2e-3)       # centroid on the resultant
    assert f["pressure"]["uniform"] and f["pressure"]["q_max"] == pytest.approx(f["pressure"]["q_min"], rel=1e-6)
    assert f["shape"]["kind"] == "trapezoid" and set(f["params"]) == {"D"}


def test_a_pad_that_cannot_be_sized_is_combined_with_a_neighbour_on_its_line(scenario, monkeypatch):
    monkeypatch.setattr(ft, "MAX_PAD", 1.5)
    _, r = scenario("maxpad", lambda d: None)
    f = _by_id(r, "F1")
    assert f["type"] == "fdn.combined.rect" and f["columns"] == ["C1", "C2"]
    assert "cannot be sized within 1.5 m" in f["type_reason"] and "C2, 3.50 m away" in f["type_reason"]
    assert f["status"] == "ok"
    for x in r["footings"]:
        if x["type"] == "fdn.isolated.pad" and x["status"] != "ok":
            assert x["status"] == "combine"


def test_an_unsized_pad_with_no_neighbour_stays_flagged_with_the_reason(scenario, monkeypatch):
    monkeypatch.setattr(ft, "MAX_PAD", 1.5)
    monkeypatch.setattr(ft, "COMBINED_MAX_SPAN", 0.5)
    _, r = scenario("maxpad-alone", lambda d: None)
    f = _by_id(r, "F1")
    assert f["type"] == "fdn.isolated.pad" and f["status"] == "combine"
    assert any("no column on its line within 0.5 m" in c["text"] for c in f["checks"])
    assert any("bearing or eccentricity not met within a 1.5 m pad" in c["text"] for c in f["checks"])
    assert f["type_source"] == "auto" and "kept" in f["type_reason"]


def test_every_uplift_or_unsized_footing_is_marked_combine(scenario):
    for name, edit in (("sbc100", _sbc(100)), ("sbc120", _sbc(120)), ("sbc80", _sbc(80))):
        job, _ = scenario(name, edit)
        assert all(f["status"] == "combine" for f in job.footings if f["uplift"] or f["unsized"]), name


def test_soft_soil_notes_piles_but_never_chooses_them(scenario):
    _, r = scenario("sbc80", _sbc(80))
    assert any(n["code"] == "FDN-PILES" and "consider piles" in n["message"] for n in r["notes"])
    assert not any(f["type"] == "fdn.pile.cap" for f in r["footings"])
    _, r100 = scenario("sbc100", _sbc(100))
    assert not any(n["code"] == "FDN-PILES" for n in r100["notes"])


def test_an_explicit_pad_type_is_respected_and_flagged_as_before(scenario):
    def edit(d):
        for k in ("F14", "F15", "F16", "F17"):
            d["structure"]["footings"][k]["type"] = "fdn.isolated.pad"
        d["basis"]["sbc"] = 120
    j, r = scenario("explicit-pads", edit)
    for k in ("F14", "F15", "F16", "F17"):                  # 3.0 m apart; pads 2.7, 2.9, 2.9 and 2.7 m: 0.2 m, 0.1 m, 0.2 m clear
        f = _by_id(r, k)
        assert f["type"] == "fdn.isolated.pad" and f["type_source"] == "user"
        assert (f["status"] == "combine") == (k in ("F15", "F16"))
    assert any("overlaps or comes within 150 mm of F16" in c["text"] for c in _by_id(r, "F15")["checks"])
    assert any(n["code"] == "FDN-COMB" and n["where"] == "F15, F16" for n in r["notes"])
    assert not any(n["code"] == "FDN-AUTO" and n["message"].startswith("F14:") for n in r["notes"])


def test_a_project_default_of_the_pad_turns_auto_selection_off(scenario):
    def edit(d):
        d["defaults"]["footing"] = "fdn.isolated.pad"
        d["basis"]["sbc"] = 120
    _, r = scenario("pad-default", edit)
    assert {f["type"] for f in r["footings"]} == {"fdn.isolated.pad"} and len(r["footings"]) == 24
    assert {f["type_source"] for f in r["footings"]} == {"default"}
    assert not any(n["code"] == "FDN-AUTO" for n in r["notes"])
    assert any(f["status"] == "combine" for f in r["footings"])


# ============================================================================== groups the user made
def _group(d, mark, columns, type_, params=None, drop=()):
    fd = d["structure"]["footings"]
    for k in drop:
        fd.pop(k)
    fd[mark] = {"columns": columns, "type": type_, "params": params or {}, "locked": False}


def test_a_group_the_user_made_is_designed_as_chosen(job, scenario):
    j, r = scenario("user-rect", lambda d: _group(d, "F14", ["C14", "C15"], "fdn.combined.rect", drop=["F15"]))
    f = _by_id(r, "F14")
    assert f["type"] == "fdn.combined.rect" and f["type_source"] == "user" and f["columns"] == ["C14", "C15"]
    assert f["column"] == "C14" and f["status"] == "ok" and "F15" not in {x["id"] for x in r["footings"]}
    assert f["pressure"]["uniform"] and f["pressure"]["q_max"] == pytest.approx(f["pressure"]["q_min"], rel=1e-6)
    assert not any(n["code"] == "TYPE-PLANNED" for n in r["notes"])
    # the neighbours C16 and C17 still stand on their own pads (or are combined by the rules, never left out)
    assert {c for x in r["footings"] for c in x["columns"]} == {c.id for c in j.scheme.columns}


def test_a_user_strap_group_honours_fixed_parameters(scenario):
    def edit(d):
        d["site"]["plot"] = PLOT_TIGHT_WEST
        _group(d, "F7", ["C7", "C8"], "fdn.strap", {"D": 650, "strap_b": 0.5, "strap_D": 800}, drop=["F8"])
    _, r = scenario("user-strap", edit)
    f = _by_id(r, "F7")
    assert f["type"] == "fdn.strap" and f["type_source"] == "user" and f["columns"] == ["C7", "C8"]
    assert f["D"] == 650 and f["strap"]["b"] == 0.5 and f["strap"]["D"] == 800
    assert all(f["params"][k]["mode"] == "fixed" for k in ("D", "strap_b", "strap_D"))
    rx = f["reactions"]
    assert rx["R1"] == pytest.approx(rx["P1"] * rx["l"] / (rx["l"] - rx["e"]), rel=1e-4)


def test_a_user_strip_group_honours_fixed_parameters(scenario):
    _, r = scenario("user-strip", lambda d: _group(d, "F14", ["C14", "C15", "C16"], "fdn.strip.column", {"D": 800, "B": 2.2, "proj": 0.5}, drop=["F15", "F16"]))
    f = _by_id(r, "F14")
    assert f["type"] == "fdn.strip.column" and f["type_source"] == "user" and f["columns"] == ["C14", "C15", "C16"]
    assert f["D"] == 800 and f["params"]["B"]["value"] == 2.2 and f["params"]["proj"]["value"] == 0.5
    assert all(f["params"][k]["mode"] == "fixed" for k in ("B", "D", "proj"))
    assert f["shape"]["kind"] == "strip" and f["shape"]["B"] == 2.2 and f["detail"]["method"] == "springs"
    assert not any(n["code"] == "TYPE-PLANNED" for n in r["notes"])


def test_a_strip_of_two_columns_is_allowed_when_the_user_asks_for_one(scenario):
    _, r = scenario("user-strip2", lambda d: _group(d, "F14", ["C14", "C15"], "fdn.strip.column", drop=["F15"]))
    f = _by_id(r, "F14")
    assert f["type"] == "fdn.strip.column" and f["columns"] == ["C14", "C15"] and f["status"] in ("ok", "fail", "combine")


@pytest.fixture(scope="module")
def written_strip(scenario, tmp_path_factory):
    """Outputs for the SBC 120 scenario, where the engine puts one strip footing under four columns."""
    from p2s.outputs import write_all
    job, _ = scenario("sbc120", _sbc(120))
    out = tmp_path_factory.mktemp("written_strip")
    write_all(job, str(out))
    return job, out


def test_a_strip_footing_reaches_the_schedules_the_bar_schedule_the_drawing_and_the_report(written_strip):
    import ezdxf
    job, out = written_strip
    f = next(x for x in job.footings if x["type"] == "fdn.strip.column")
    rows = list(csv.DictReader(open(out / "bbs.csv")))
    mine = [r for r in rows if r["member"] == f["id"]]
    assert any("longitudinal" in r["description"] for r in mine) and any("transverse" in r["description"] for r in mine)
    res = json.loads((out / "results.json").read_text())
    sched = next(r for r in res["schedules"]["footings"] if f["id"] in r["footings"])
    assert sched["columns"] == f["columns"] and "None" not in sched["size"]
    dxf = next(p for p in (out / "drawings").glob("*.dxf") if "S-102" in p.name or "foundation" in p.name.lower())
    assert not ezdxf.readfile(dxf).audit().errors
    assert "strip footing on springs" in (out / "report.html").read_text()
    json.dumps(next(x for x in res["footings"] if x["id"] == f["id"]))


def test_a_group_of_columns_not_in_a_line_is_flagged_not_hidden(scenario):
    _, r = scenario("user-bad", lambda d: _group(d, "F14", ["C14", "C16", "C21"], "fdn.combined.rect", drop=["F16", "F21"]))
    rows = {f["column"]: f for f in r["footings"] if f["column"] in ("C14", "C16", "C21")}
    assert {f["id"] for f in rows.values()} == {"F14-C14", "F14-C16", "F14-C21"}          # a mark each: no two rows share one
    for f in rows.values():
        assert f["status"] == "flagged" and f["type"] == "fdn.combined.rect" and f["shape"]["kind"] == "pad"
        assert "not in one line" in f["checks"][-1]["text"] and "for reference" in f["checks"][-1]["text"]
    assert any(n["code"] == "FDN-GROUP" and "not in one line" in n["message"] and n["where"] == "C14, C16, C21" for n in r["notes"])
    assert len({f["id"] for f in r["footings"]}) == len(r["footings"])


def test_overlapping_columns_not_in_a_line_become_a_raft_and_what_no_raft_fits_stays_flagged(scenario):
    """At SBC 70 the pads of a grid cluster overlap along both axes: the engine makes a raft of the cluster it can, and the
    rest of the building, which no raft fits within the plot at this bearing, stays flagged."""
    _, r = scenario("sbc70", _sbc(70))
    rafts = [f for f in r["footings"] if f["type"] == "fdn.raft.flat"]
    assert rafts and all(len(f["columns"]) > 2 and f["type_source"] == "auto" and "one raft under them" in f["type_reason"] for f in rafts)
    flagged = [f for f in r["footings"] if f["status"] == "combine"]
    assert flagged and all(any("combined or raft footing required" in c["text"] for c in f["checks"]) for f in flagged)
    assert any(n["code"] == "FDN-COMB" for n in r["notes"]) and any(n["code"] == "FDN-RAFT" for n in r["notes"])


def test_a_planned_type_on_a_group_keeps_a_flagged_pad_per_column(scenario):
    _, r = scenario("planned-group", lambda d: _group(d, "F14", ["C14", "C15"], "fdn.strip.wall", drop=["F15"]))
    rows = {f["id"]: f for f in r["footings"] if f["id"].startswith("F14")}
    assert set(rows) == {"F14-C14", "F14-C15"}
    for f in rows.values():
        assert f["status"] == "flagged" and f["type"] == "fdn.strip.wall" and f["columns"] == [f["column"]]
        assert "not designed" in f["checks"][-1]["text"]


# ============================================================================== types, params, defaults
def test_catalogue_marks_the_three_types_designed_with_their_params():
    from p2s.types import REGISTRY
    for key, params in (("fdn.combined.rect", {"Bx", "By", "D"}), ("fdn.combined.trapezoidal", {"D"}),
                        ("fdn.strap", {"D", "strap_b", "strap_D"})):
        t = REGISTRY[key]
        assert t.status == "designed" and t.designer == "p2s.design.footings:design_footings"
        assert {p.name for p in t.params} == params
    assert {p.name for p in REGISTRY["fdn.strip.column"].params} == {"B", "D", "proj"}
    assert REGISTRY["fdn.strip.column"].status == "designed"
    for key in ("fdn.isolated.sloped", "fdn.isolated.stepped", "fdn.strip.wall"):
        assert REGISTRY[key].status == "planned"
    assert REGISTRY["fdn.pile.cap"].status == "designed"            # phase G3: tests/test_pilecap.py


def test_a_family_default_cannot_be_a_type_that_needs_several_columns():
    for key in ("fdn.combined.rect", "fdn.combined.trapezoidal", "fdn.strap"):
        with pytest.raises(ValueError, match="two or more columns"):
            check_defaults({"footing": key})
    assert check_defaults({"footing": "fdn.isolated.pad"})["footing"] == "fdn.isolated.pad"
    assert check_defaults({"footing": "auto"})["footing"] == "auto"


def _checked(framed, edit):
    d = copy.deepcopy(framed)
    edit(d["structure"])
    return check(ProjectDoc.model_validate(d))


def test_designed_group_types_raise_no_planned_warning_and_check_their_own_params(framed):
    notes = _checked(framed, lambda st: _group({"structure": st}, "F14", ["C14", "C15"], "fdn.combined.rect",
                                               {"Bx": 6.0, "By": 2.0, "D": 600}, drop=["F15"]))
    assert errors(notes) == [] and not [n for n in notes if n["code"] == "TYPE-PLANNED"]
    notes = _checked(framed, lambda st: _group({"structure": st}, "F14", ["C14", "C15"], "fdn.combined.trapezoidal",
                                               {"Bx": 6.0}, drop=["F15"]))
    assert [n["code"] for n in errors(notes)] == ["PARAM-UNKNOWN"]
    notes = _checked(framed, lambda st: _group({"structure": st}, "F14", ["C14", "C15"], "fdn.strap",
                                               {"strap_b": 0.1}, drop=["F15"]))
    assert [n["code"] for n in errors(notes)] == ["PARAM-RANGE"]
    notes = _checked(framed, lambda st: st["footings"]["F1"].update(params={"Bx": 1.0, "By": 1.0, "D": 400}))
    assert errors(notes) == []


def test_a_planned_group_type_still_says_it_is_not_designed(framed):
    notes = _checked(framed, lambda st: _group({"structure": st}, "F14", ["C14", "C15"], "fdn.strip.wall", drop=["F15"]))
    assert [n["code"] for n in notes if n["code"] == "TYPE-PLANNED"] == ["TYPE-PLANNED"] and errors(notes) == []


# ============================================================================== the writers
@pytest.fixture(scope="module")
def written(scenario, tmp_path_factory):
    """Outputs for a building with straps (north edge), a four-column combined footing and pair footings."""
    from p2s.outputs import write_all
    job, _ = scenario("sbc100", _sbc(100))
    out = tmp_path_factory.mktemp("written")
    write_all(job, str(out))
    return job, out


def test_writers_cope_with_every_footing_type(written):
    job, out = written
    kinds = {f["type"] for f in job.footings}
    assert {"fdn.strap", "fdn.combined.rect", "fdn.isolated.pad"} <= kinds
    man = json.loads((out / "manifest.json").read_text())
    for f in man["files"]:
        assert (out / f).is_file(), f
    res = json.loads((out / "results.json").read_text())
    rows = res["schedules"]["footings"]
    assert {c for r in rows for c in r["columns"]} == {c.id for c in job.scheme.columns}        # every column in the schedule
    sizes = [r["size"] for r in rows]
    assert any(s.startswith("pads ") and "strap" in s for s in sizes)
    assert not any("None" in r["bars_x"] or "None" in r["bars_y"] for r in rows)


def test_schedule_lists_a_group_once_with_all_its_columns(written):
    job, out = written
    from p2s.outputs import schedules
    s = schedules.footings(job)
    rows = {r["footings"]: r for r in s["rows"]}
    assert rows["F20"]["columns"] == "C20 C21" and s["footing_type"]["F20"] == rows["F20"]["type"]
    assert not any(r["footings"] == "F20 F21" for r in s["rows"])


def test_bill_of_quantities_uses_the_footing_shapes(written):
    job, out = written
    rows = list(csv.DictReader(open(out / "boq.csv")))
    fc = next(r for r in rows if r["item"].startswith("RCC") and r["item"].endswith("in footings"))
    want = sum((f["quantities"]["concrete"] if f.get("quantities") else f["Bx"] * f["By"] * f["D"] / 1000) for f in job.footings)
    assert float(fc["qty"]) == pytest.approx(want, rel=0.01)
    # a strap or combined footing is more than its bounding box says: the box would overstate the plan area
    assert any(f["quantities"]["plan_area"] < f["Bx"] * f["By"] - 1e-6 for f in job.footings if f.get("strap"))


def test_strap_concrete_is_counted_once_and_excavation_follows_the_deeper_member():
    """Two 2 x 2 m pads 500 mm deep, 4 m apart, joined by a 400 x 600 strap: the strap is whole between the pads and
    only its 100 mm below the pad is extra inside them."""
    polys = [cb.rect_poly(0, 0, 2, 2), cb.rect_poly(6, 0, 8, 2)]
    strap = {"x1": 1, "y1": 1, "x2": 7, "y2": 1, "b": 0.4, "D": 600}
    q = cb._quantities(polys, 500, strap, gap=4.0)
    assert q["concrete"] == pytest.approx(2 * 4 * 0.5 + 0.4 * (4 * 600 + 2 * 100) / 1000)
    assert q["formwork"] == pytest.approx(2 * 8 * 0.5 + 2 * (4 * 600 + 2 * 100) / 1000)
    assert q["depth"] == 600 and cb._quantities(polys, 500, None)["depth"] == 500


def test_bar_schedule_has_bars_for_every_footing_and_the_column_starters(written):
    job, out = written
    rows = list(csv.DictReader(open(out / "bbs.csv")))
    members = {r["member"] for r in rows if r["type"] == "Footing"}
    assert members == {f["id"] for f in job.footings}
    f20 = [r for r in rows if r["member"] == "F20"]
    assert any("longitudinal" in r["description"] for r in f20) and any("transverse" in r["description"] for r in f20)
    strap = next(f for f in job.footings if f["type"] == "fdn.strap")
    assert any("strap top bars" in r["description"] for r in rows if r["member"] == strap["id"])
    # C21 stands on F20's footing: its starter bars bend on the footing mesh like any other column's
    c21 = [r for r in rows if r["type"] == "Column" and r["member"].endswith("/C21")]
    assert c21 and any("footing mesh" in r["description"] for r in c21)


def test_drawing_and_report_show_the_new_footings(written):
    import ezdxf
    job, out = written
    dxf = next(p for p in (out / "drawings").glob("*.dxf") if "S-102" in p.name or "foundation" in p.name.lower())
    doc = ezdxf.readfile(dxf)
    assert not doc.audit().errors
    polys = [e for e in doc.modelspace().query("LWPOLYLINE") if e.dxf.layer == "S-FOOT"]
    n_pads = sum(len(f["outlines"]) for f in job.footings)
    assert len(polys) == n_pads
    html = (out / "report.html").read_text()
    assert "strap footing" in html and "combined footing" in html


def test_results_footing_rows_are_json_safe_for_every_type(written):
    job, out = written
    res = json.loads((out / "results.json").read_text())
    for f in res["footings"]:
        json.dumps(f)
        assert f["columns"] and f["outlines"] and len(f["outlines"]) == (2 if f["strap"] else 1)
        assert f["geometry3d"]["kind"] == "box" and len(f["geometry3d"]["profile"]) >= 4
        assert all(len(p) == 2 and all(math.isfinite(v) for v in p) for poly in f["outlines"] for p in poly)
