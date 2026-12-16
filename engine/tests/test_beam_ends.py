"""Beam end conditions (phase F1): pinned ends and cantilever tips through the whole design run.

The pinned beam is checked against statics done in the test from the loads the model applied; the
cantilever against wL^2/2; both solvers must give the same designs.
"""
import copy
import json
import os
from pathlib import Path

import numpy as np
import pytest

from p2s.doc import ProjectDoc
from p2s.frame import frame

SAMPLE_DOC = Path(__file__).resolve().parents[2] / "viewer" / "public" / "sample" / "project.json"


@pytest.fixture(scope="module")
def structure_doc():
    doc = ProjectDoc.model_validate(json.loads(SAMPLE_DOC.read_text()))
    st, _ = frame(doc)
    return doc.model_copy(update={"structure": st}).to_json()


def _design(structure_doc, tmp_path, name, edit, solver=None):
    from p2s.outputs import results_json
    from p2s.pipeline import run
    d = copy.deepcopy(structure_doc)
    edit(d["structure"])
    f = tmp_path / f"{name}.json"
    f.write_text(json.dumps(d))
    old = os.environ.get("P2S_SOLVER")
    if solver:
        os.environ["P2S_SOLVER"] = solver
    try:
        job = run(str(f), log=lambda *a: None)
    finally:
        if solver:
            if old is None:
                os.environ.pop("P2S_SOLVER", None)
            else:
                os.environ["P2S_SOLVER"] = old
    return job, json.loads(json.dumps(results_json.build(job)))


def _pin_b3_and_add_a_cantilever(st):
    st["beams"]["B3"].update(params={"end_a": "pinned", "end_b": "pinned"})
    # a balcony beam off the corner column C1, running out past the building line
    st["beams"]["B99"] = {"x1": -1.5, "y1": 12.0, "x2": 0.0, "y2": 12.0, "b": 0.23, "D": 0.4, "group": "floor",
                          "params": {"end_a": "free"}}


@pytest.fixture(scope="module")
def base(structure_doc, tmp_path_factory):
    return _design(structure_doc, tmp_path_factory.mktemp("ends0"), "base", lambda st: None)


@pytest.fixture(scope="module")
def ends(structure_doc, tmp_path_factory):
    return _design(structure_doc, tmp_path_factory.mktemp("ends1"), "ends", _pin_b3_and_add_a_cantilever)


def _beam(r, bid):
    return next(b for b in r["beams"] if b["id"] == bid)


def _loads(job, level, bid, combo):
    """Pieces (a, b, qa, qb) of the factored load on a beam element, downward positive, kN/m."""
    e = job.model.beam_el[f"{level}:{bid}"]
    out = []
    for name, f in combo:
        for a, b, qa, qb in job.model.cases[name].dist.get(e, ()):
            out.append((a, b, -f * qa, -f * qb))
    return out


def _moment_at(pieces, L, x):
    """Bending moment (sagging +) at x on a beam simply supported at 0 and L under trapezoidal pieces."""
    s = np.linspace(0, L, 4001)
    q = np.zeros_like(s)
    for a, b, qa, qb in pieces:
        m = (s >= a) & (s <= b)
        q[m] += qa + (qb - qa) * (s[m] - a) / (b - a)
    ra = np.trapezoid(q * (L - s) / L, s)
    left = s <= x
    return float(ra * x - np.trapezoid(q[left] * (x - s[left]), s[left]))


def test_the_run_converges_with_a_pinned_beam_and_a_cantilever(ends):
    job, r = ends
    assert not job.history[-1]["changes"], job.history[-1]                  # the sizes settled
    assert {b["id"] for b in r["beams"]} >= {"B3", "B99"}
    assert all(b["status"] == "ok" for k, b in job.beams.items() if k.endswith((":B3", ":B99")))


def test_a_pinned_beam_carries_no_support_moment_and_the_simply_supported_midspan_moment(ends):
    job, r = ends
    b3 = _beam(r, "B3")
    assert b3["classification"]["ends"] == ["pinned", "pinned"] and b3["classification"]["continuity"] == "simply supported"
    lvl = b3["levels"][0]["level"]
    d = job.beams[f"{lvl}:B3"]
    assert d["ends"] == ["pinned", "pinned"] and d["support"] == "simple"
    # nothing hogs at a pin: the moment at the support face is just the shear times the half column width
    assert d["Mu"]["L"]["hog"] < 1.0 and d["Mu"]["R"]["hog"] < 1.0                     # kNm
    # midspan against statics on the loads the model applied (the 1.5(DL+LL) combination governs a pinned beam)
    e = job.model.beam_el[f"{lvl}:B3"]
    L = job.model.frame.length(e)
    xs = job.results.layout.xs[e]
    pieces = _loads(job, lvl, "B3", [("DL", 1.5), ("LL", 1.5)])
    hand = max(_moment_at(pieces, L, float(x)) for x in xs[1:-1])
    assert d["Mu"]["M"]["sag"] == pytest.approx(hand, rel=2e-3)


def test_pinning_a_beam_takes_it_out_of_the_frame_action(base, ends):
    """Its support hogging goes, and so does the seismic moment that used to govern near the supports: the
    lateral load goes to the beams that are still rigid, whose moments rise."""
    _, r0 = base
    _, r1 = ends
    lv0, lv1 = _beam(r0, "B3")["levels"][0], _beam(r1, "B3")["levels"][0]
    assert lv1["Mu"]["L"]["hog"] < 0.05 * lv0["Mu"]["L"]["hog"] and lv1["Mu"]["R"]["hog"] < 0.05 * lv0["Mu"]["R"]["hog"]
    assert lv1["Mu"]["M"]["sag"] < lv0["Mu"]["M"]["sag"]                    # the frame-action moment near the supports is gone
    rigid = [_beam(r1, b)["levels"][0]["Mu"]["L"]["hog"] / _beam(r0, b)["levels"][0]["Mu"]["L"]["hog"] for b in ("B2", "B4")]
    assert max(rigid) > 1.0                                                  # a neighbour takes more


def test_a_pinned_beam_is_checked_against_the_simply_supported_span_depth_limit(ends):
    _, r = ends
    texts = [c["text"] for c in _beam(r, "B3")["levels"][0]["checks"]]
    assert any(t.startswith("span/d") and "simply supported" in t for t in texts), texts
    assert any("pinned" in t and "no moment" in t for t in texts)
    base_texts = [c["text"] for c in _beam(r, "B4")["levels"][0]["checks"]]
    assert any(t.startswith("span/d") and "simply" not in t and "cantilever" not in t for t in base_texts)


def test_a_cantilever_beam_hogs_wl2_over_2_and_never_sags(ends):
    job, r = ends
    b = _beam(r, "B99")
    assert b["classification"]["continuity"] == "cantilever" and b["classification"]["ends"] == ["free", "rigid"]
    lvl = b["levels"][0]["level"]
    d = job.beams[f"{lvl}:B99"]
    assert d["support"] == "cantilever"
    e = job.model.beam_el[f"{lvl}:B99"]
    dist = job.model.cases["DL"].dist[e]
    assert len(dist) == 1
    w = -dist[0][2] * 1.5                                              # 1.5 DL, kN/m, uniform (its own weight)
    Lc = d["Lc"] / 1000                                                 # from the tip to the face of the column
    assert d["Mu"]["R"]["hog"] == pytest.approx(w * Lc * Lc / 2, rel=1e-6)
    assert d["Mu"]["L"]["hog"] < 1e-6                                   # nothing at the tip
    assert d["Mu"]["R"]["sag"] < 0.05 * d["Mu"]["R"]["hog"]
    texts = [c["text"] for c in b["levels"][0]["checks"]]
    assert any(t.startswith("span/d") and "cantilever" in t for t in texts)
    # the sway shear of IS 13920 comes from one hinge only: a free tip has no capacity to add
    assert d["cap"]["L"] == [0.0, 0.0] and d["cap"]["R"][0] > 0


def test_no_geometry_warning_for_a_declared_tip(ends):
    _, r = ends
    assert not [n for n in r["notes"] if n["code"] in ("GEO-FREE", "ENDS-PIN", "ENDS-MECH", "ENDS-ROT")]


def test_the_two_solvers_give_the_same_designs_with_ends(structure_doc, tmp_path):
    from p2s.analysis import frame3d
    if not frame3d.rust_available():
        pytest.skip("p2s_core extension not built")
    out = {}
    for solver in frame3d.SOLVERS:
        _, r = _design(structure_doc, tmp_path, f"par-{solver}", _pin_b3_and_add_a_cantilever, solver)
        out[solver] = {b["id"]: [(lv["bottom"], lv["top_cont"], lv["top_L"], lv["top_R"], lv["stir_end"], lv["stir_mid"],
                                  round(lv["Mu"]["M"]["sag"], 3), round(lv["Mu"]["R"]["hog"], 3))
                                 for lv in b["levels"]] for b in r["beams"]}
    assert out["python"] == out["rust"]
