"""T and L flanged beams through the design run (phase F1): which slab makes which flange, the width by the clause,
the sagging steel against the web rectangle and against the polygon section kernel, and the settings that switch it."""
import copy
import json
import math
import os
from pathlib import Path

import pytest

from p2s.codes import flange as flg
from p2s.codes import is456
from p2s.codes.section import Bar, RcSection, t_polygon
from p2s.doc import ProjectDoc
from p2s.frame import frame

SAMPLE_DOC = Path(__file__).resolve().parents[2] / "viewer" / "public" / "sample" / "project.json"
TOL = 0.01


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


@pytest.fixture(scope="module")
def base(structure_doc, tmp_path_factory):
    return _design(structure_doc, tmp_path_factory.mktemp("fl0"), "base", lambda st: None)


def _sides(job, key):
    """Slab panels either side of the beam at its midpoint, found here without the engine's helper."""
    level, bid = key.split(":")
    bm = next(b for b in job.scheme.beams if b.id == bid)
    mx, my = (bm.x1 + bm.x2) / 2, (bm.y1 + bm.y2) / 2
    n = 0
    clear = []
    for p in job.scheme.panels:
        if p.kind != "slab":
            continue
        if bm.horizontal and p.x0 - TOL <= mx <= p.x1 + TOL and (abs(p.y0 - bm.y1) < TOL or abs(p.y1 - bm.y1) < TOL):
            n += 1
            clear.append((p.y1 - p.y0) * 1000 - bm.size(level)[0] * 1000)
        if not bm.horizontal and p.y0 - TOL <= my <= p.y1 + TOL and (abs(p.x0 - bm.x1) < TOL or abs(p.x1 - bm.x1) < TOL):
            n += 1
            clear.append((p.x1 - p.x0) * 1000 - bm.size(level)[0] * 1000)
    return n, clear


def test_the_flange_follows_the_slabs_and_the_clause(base):
    job, _ = base
    seen = {"T": 0, "L": 0, "none": 0}
    for key, d in job.beams.items():
        n, clear = _sides(job, key)
        fl = d["flange"]
        bm = next(b for b in job.scheme.beams if b.id == key.split(":")[1])
        if bm.group != "floor" or n == 0:
            assert fl is None
            seen["none"] += 1
            continue
        if fl is None:                                  # the web rectangle already as wide as the flange allows
            continue
        assert fl["kind"] == ("T" if n == 2 else "L") and fl["sides"] == n
        seen[fl["kind"]] += 1
        b, Df = d["b"], fl["Df"]
        assert Df == pytest.approx(job.model.slab_t[key.split(":")[0]] * 1000)
        l0 = 0.7 * (d["Lc"] + d["d"])
        assert fl["l0"] == pytest.approx(l0)
        raw = l0 / 6 + b + 6 * Df if fl["kind"] == "T" else l0 / 12 + b + 3 * Df
        cap = b + 0.5 * (sum(clear) if fl["kind"] == "T" else min(clear))
        assert fl["bf"] == pytest.approx(min(raw, cap), rel=1e-9)
        assert fl["ast_flanged"] <= fl["ast_rect"] + 1e-9                         # never more steel than the rectangle
    assert seen["T"] and seen["L"] and seen["none"]                                # the sample has all three


def test_the_midspan_steel_matches_the_section_kernel(base):
    """The tension steel the design asks for at midspan, put into the T polygon, carries the sagging moment."""
    job, _ = base
    fck, fy = job.project.basis.fck_beam, job.project.basis.fy
    checked = 0
    for key, d in job.beams.items():
        fl = d["flange"]
        if not fl:
            continue
        ms = d["Mu"]["M"]["sag"] * 1e6
        if ms < 1e6 or d["req"]["top_M"] > 0 and d["Mu"]["M"]["hog"] > ms:
            continue
        ast = fl["ast_flanged"]
        D = d["D"]
        sec = RcSection(t_polygon(fl["bf"], fl["Df"], d["b"], D), [Bar(0.0, D - d["d"], ast)], fck, fy)
        cap = sec.capacity(0.0, math.pi / 2)[0]
        assert cap >= 0.97 * ms, (key, cap / 1e6, ms / 1e6)                         # the kernel's strain compatibility
        checked += 1
    assert checked >= 20


def test_flanged_steel_is_less_than_the_rectangle_where_it_matters(base):
    job, _ = base
    rows = [d["flange"] for d in job.beams.values() if d["flange"] and d["flange"]["ast_rect"] > 300]
    assert rows
    assert all(r["ast_flanged"] <= r["ast_rect"] for r in rows)
    assert sum(r["ast_flanged"] < 0.95 * r["ast_rect"] for r in rows) > len(rows) / 2
    assert all(1.2 < r["stiffness_ratio"] < 3.0 for r in rows)                   # reported with and without the flange


def test_the_sample_still_converges_and_every_member_passes(base):
    job, _ = base
    assert not job.history[-1]["changes"], job.history[-1]
    assert all(b["status"] == "ok" for b in job.beams.values())
    assert all(c["status"] == "ok" for c in job.columns.values())


def test_the_flange_check_and_the_span_depth_factor_are_reported(base):
    _, r = base
    lv = next(lv for b in r["beams"] for lv in b["levels"] if lv.get("flange"))
    texts = [c["text"] for c in lv["checks"]]
    assert any("-beam in sagging" in t and "IS 456 cl 23.1.2" in t and "stiffness" in t for t in texts)
    assert any(t.startswith("span/d") and "flange factor" in t for t in texts)


def test_flange_none_gives_the_rectangle_and_more_steel(structure_doc, base, tmp_path):
    job0, r0 = base
    key = "First:B7"
    assert job0.beams[key]["flange"]["kind"] == "T"
    rect = _design(structure_doc, tmp_path, "none", lambda st: st["beams"]["B7"].update(params={"flange": "none"}))[0]
    assert rect.beams[key]["flange"] is None
    assert rect.beams[key]["req"]["bot"] >= job0.beams[key]["req"]["bot"] - 1e-9
    d = rect.beams[key]
    assert d["req"]["bot"] > 0 and d["status"] == "ok"


def test_a_T_asked_of_an_edge_beam_is_an_L(structure_doc, base, tmp_path):
    job0, _ = base
    assert job0.beams["First:B1"]["flange"]["kind"] == "L"
    job, _ = _design(structure_doc, tmp_path, "tl", lambda st: st["beams"]["B1"].update(params={"flange": "T"}))
    assert job.beams["First:B1"]["flange"]["kind"] == "L"
    forced, _ = _design(structure_doc, tmp_path, "lt", lambda st: st["beams"]["B7"].update(params={"flange": "L"}))
    f = forced.beams["First:B7"]["flange"]
    assert f["kind"] == "L" and f["bf"] < job0.beams["First:B7"]["flange"]["bf"]


def test_plinth_beams_and_cantilevers_have_no_flange(structure_doc, tmp_path):
    def edit(st):
        st["beams"]["B99"] = {"x1": -1.5, "y1": 12.0, "x2": 0.0, "y2": 12.0, "b": 0.23, "D": 0.4, "group": "floor",
                              "params": {"end_a": "free"}}
    job, _ = _design(structure_doc, tmp_path, "cant", edit)
    assert job.beams["First:B99"]["flange"] is None
    assert all(d["flange"] is None for k, d in job.beams.items() if k.startswith("Plinth:"))


def test_both_solvers_give_the_same_flanged_designs(structure_doc, tmp_path):
    from p2s.analysis import frame3d
    if not frame3d.rust_available():
        pytest.skip("p2s_core extension not built")
    out = {}
    for solver in frame3d.SOLVERS:
        job, _ = _design(structure_doc, tmp_path, f"par-{solver}", lambda st: None, solver)
        out[solver] = {k: (d["text"]["bottom"], d["text"]["top_cont"], round(d["flange"]["bf"], 3) if d["flange"] else None)
                       for k, d in job.beams.items()}
    assert out["python"] == out["rust"]


def test_flexure_wiring_matches_the_module_directly(base):
    """The design record's flanged steel is what flange.design_flexure_flanged gives for the same moment (or the web
    rectangle's, where the rectangle needs less)."""
    job, _ = base
    basis = job.project.basis
    dc = basis.cover_beam + 8 + 8
    n = 0
    for d in job.beams.values():
        fl = d["flange"]
        if not fl or d["Mu"]["M"]["sag"] < 20 or d["torsion"]:
            continue
        mu = d["Mu"]["M"]["sag"] * 1e6
        r = flg.design_flexure_flanged(mu, basis.fck_beam, basis.fy, fl["bf"], d["b"], fl["Df"], d["d"], dc)
        q = is456.design_flexure(mu, basis.fck_beam, basis.fy, d["b"], d["d"], dc)
        want = r.ast if (r.ast <= q.ast + 1e-9 and r.ast + r.asc <= q.ast + q.asc + 1e-9) else q.ast
        assert fl["ast_flanged"] == pytest.approx(want, rel=1e-9) and fl["ast_rect"] == pytest.approx(q.ast, rel=1e-9)
        n += 1
    assert n >= 20
