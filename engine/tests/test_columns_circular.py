"""Circular columns (phase E1): bar layouts, the strength table, helix rules, loading class, and a design run.

The strength numbers are checked against code that shares nothing with the kernel: a fine strip integration
of a true circle, and hand arithmetic for the helix volume ratio of IS 456 cl 39.4.
"""
import copy
import json
import math
import os
from pathlib import Path

import numpy as np
import pytest

from p2s.codes import is456
from p2s.design import circular
from p2s.design.common import BAR_AREA
from p2s.doc import ProjectDoc
from p2s.frame import frame

SAMPLE_DOC = Path(__file__).resolve().parents[2] / "viewer" / "public" / "sample" / "project.json"
COVER, FCK, FY = 40.0, 25.0, 500.0


# ------------------------------------------------------------------------------------------- layouts
def test_circle_layouts_follow_the_bar_rules():
    for D in (300.0, 450.0, 600.0, 900.0):
        opts = circular.layouts(D, COVER)
        assert opts, D
        ag = math.pi * D * D / 4
        areas = [n * BAR_AREA[dia] for n, dia, _, _ in opts]
        assert areas == sorted(areas)
        for n, dia, kx, ky in opts:
            assert (kx, ky) == (0, 0) and n >= 6                              # cl 26.5.3.1(c)
            assert 0.008 - 1e-9 <= n * BAR_AREA[dia] / ag <= 0.04 + 1e-9
            rb = D / 2 - COVER - dia / 2
            assert 2 * math.pi * rb / n <= 300 + 1e-9                         # cl 26.5.3.1(g), along the periphery
            assert 2 * rb * math.sin(math.pi / n) - dia >= max(dia, 25) - 1e-9   # clear spacing


def test_layouts_stop_where_the_ring_cannot_hold_the_bars():
    # 6 bars of 25 mm on the ring of a 230 mm circle would touch (clear spacing under 25 mm): they are not offered
    small = circular.layouts(230.0, COVER)
    assert small and all(dia < 25 for _, dia, _, _ in small)
    assert circular.layouts(100.0, COVER) == []                              # no room for a ring at all


# ------------------------------------------------------------------- strength against an independent integral
def _strips(D, cover, n, dia, fck, fy, tau, M=3000):
    """(N, Mx) at the ultimate plane tau, by strips of a true circle: compression at +y, cl 38.1 block."""
    R = D / 2
    ys = (np.arange(M) + 0.5) / M * D - R
    dy = D / M
    w = 2 * np.sqrt(np.maximum(R * R - ys * ys, 0.0))
    if tau <= 1:
        top, k = 0.0035, 0.0035 / (tau * D)
    else:
        e = 0.002 * (tau - 1)
        top, k = 0.0035 - 0.75 * e, (0.0035 - 1.75 * e) / D
    block = lambda eps: 0.4467 * fck * (2 * np.minimum(np.clip(eps, 0, None) / 0.002, 1) - np.minimum(np.clip(eps, 0, None) / 0.002, 1) ** 2)
    sc = block(top - k * (R - ys))
    N, Mx = float(np.sum(sc * w * dy)), float(np.sum(sc * w * dy * ys))
    ab = math.pi * dia ** 2 / 4
    rb = R - cover - dia / 2
    for i in range(n):
        by = rb * math.sin(2 * math.pi * i / n)
        eb = top - k * (R - by)
        fs = float(is456.steel_stress(eb, fy))
        fc = float(block(np.array([eb]))[0])
        N += (fs - fc) * ab
        Mx += (fs - fc) * ab * by
    return N, Mx


@pytest.mark.parametrize("D,n,dia", [(450.0, 8, 20), (600.0, 12, 16), (400.0, 6, 16)])
def test_kernel_circle_matches_a_strip_integral_of_the_true_circle(D, n, dia):
    sec = circular.section(D, COVER, n, dia, FCK, FY)
    for tau in (0.15, 0.4, 0.8, 1.0, 1.3, 1.7):                 # tension-controlled, balanced, and the pivoted fields
        N, M_ref = _strips(D, COVER, n, dia, FCK, FY, tau)
        mx, my = sec.capacity(N, math.pi / 2)
        assert abs(my) < 1e-3 * max(abs(mx), 1.0)
        assert mx == pytest.approx(M_ref, rel=0.01, abs=2e5), (tau, N, mx, M_ref)   # the 180-gon is 2e-4 short in area


# ------------------------------------------------------------------------- the sector table
@pytest.mark.parametrize("D,n,dia", [(400.0, 6, 16), (500.0, 10, 16), (750.0, 18, 25)])
def test_ring_table_never_exceeds_the_exact_smallest_radius(D, n, dia):
    sec = circular.section(D, COVER, n, dia, FCK, FY)
    tab = circular.table(D, COVER, n, dia, FCK, FY)
    lo, hi = sec.n_range
    for N in np.linspace(lo * 0.9, hi * 0.97, 12):
        cont = sec.contour(float(N), 360)
        exact = float(np.hypot(cont[:, 0], cont[:, 1]).min())
        got = float(tab.radius(np.array([N]))[0])
        assert got <= exact * (1 + 1e-6)                          # never unconservative
        assert got >= exact * 0.97                                # and within 3 %


def test_ring_table_is_zero_outside_the_axial_range():
    tab = circular.table(450.0, COVER, 8, 20, FCK, FY)
    r = tab.radius(np.array([tab.levels[0] - 1.0, tab.levels[-1] + 1.0, 0.0]))
    assert list(r[:2]) == [0.0, 0.0] and r[2] > 0


def test_polygon_sides_match_the_bar_ring():
    for n in (6, 8, 10, 14, 18, 24):
        sides = circular._sides(n)
        assert sides % n == 0 and sides >= circular.N_POLYGON


# --------------------------------------------------------------------------------------- helix, loading
def test_helix_pitch_limit_matches_hand_arithmetic():
    D, td = 475.0, 8
    dk = D - 2 * (COVER - td)
    ak, ag = math.pi * dk ** 2 / 4, math.pi * D ** 2 / 4
    need = 0.36 * (ag / ak - 1) * FCK / min(FY, 415.0)                      # cl 39.4
    # volume of helix per mm of height over volume of core per mm of height = pi (dk - td) a / s / (pi dk^2 / 4)
    s_hand = 4 * (dk - td) * (math.pi * td ** 2 / 4) / (dk ** 2 * need)
    assert circular._pitch_for_bonus(D, COVER, td, FCK, FY) == pytest.approx(s_hand, rel=1e-12)
    assert 65.0 < s_hand < 66.0
    assert circular.helix_td(D, COVER, FCK, FY) == 8
    # a very deep cover leaves a small core (Ag/Ak = 2.4): even 12 mm bars would need a pitch under 25 mm, so no factor
    assert circular.helix_td(600.0, 120.0, 40.0, 415.0) is None


def test_loading_class():
    c = circular.loading_class
    assert c(1e6, 1e6 * 5, 1e6 * 5, 20, 20, 450, 450)["class"] == "axial"       # e = 20 mm (the minimum) < 0.05 * 450
    assert c(1e6, 1e6 * 100, 1e6 * 5, 20, 20, 450, 450)["class"] == "uniaxial"
    assert c(1e6, 1e6 * 100, 1e6 * 100, 20, 20, 450, 450)["class"] == "biaxial"
    assert c(-5e4, 1e7, 1e7, 20, 20, 450, 450)["class"] == "tension"
    # moment about X is an eccentricity along Y: a 300 x 600 column is axial at 0.05 of each side
    assert c(1e6, 1e6 * 25, 1e6 * 10, 10, 10, 300, 600)["class"] == "axial"
    assert c(1e6, 1e6 * 25, 1e6 * 20, 10, 10, 300, 600)["class"] == "uniaxial"        # ex = 20 > 15 along the 300 side
    assert c(1e6, 1e6 * 5, 1e6 * 5, 20, 20, 300, 600)["class"] == "uniaxial"          # the 20 mm minimum is over 0.05 x 300


# --------------------------------------------------------------------------------- a design run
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


def _circles(st):
    st["columns"]["C2"].update(shape="circle", b=0.45, d=0.45)
    st["columns"]["C3"].update(shape="circle", b=0.45, d=0.45, type="col.rc.helical")


@pytest.fixture(scope="module")
def run_circles(structure_doc, tmp_path_factory):
    return _design(structure_doc, tmp_path_factory.mktemp("circ"), "circ", _circles)


def test_tied_and_helical_circles_are_designed_and_pass(run_circles):
    job, r = run_circles
    col = {c["id"]: c for c in r["columns"]}
    for cid, kind in (("C2", "hoop"), ("C3", "helix")):
        c = col[cid]
        assert c["shape"]["kind"] == "circle" and c["shape"]["D"] == c["b"]
        assert round(c["b"] * 1000) % 25 == 0                                 # a circle grows in 25 mm steps
        for s in c["storeys"]:
            assert s["status"] == "ok" and s["b"] == s["d"] == c["b"] * 1000, (cid, s["storey"])
            assert s["tie_detail"]["kind"] == kind
            assert not any("not designed" in ch["text"] for ch in s["checks"])
            assert s["loading"]["class"] in ("axial", "uniaxial", "biaxial")
            n, dia = (int(v) for v in s["main"].split("-"))
            assert n >= 6 and 0.8 - 1e-6 <= s["p"] <= 4.0                    # p is on the gross circle, not b x d
            assert s["p"] == pytest.approx(100 * n * BAR_AREA[dia] / (math.pi * s["b"] ** 2 / 4), rel=1e-4)
    assert col["C2"]["type"] == "col.rc.tied" and col["C3"]["type"] == "col.rc.helical"
    assert col["C1"]["shape"]["kind"] == "rect"
    assert {st["loading"]["class"] for st in col["C1"]["storeys"]} <= {"axial", "uniaxial", "biaxial"}


def test_helix_follows_the_pitch_rules_and_claims_the_factor(run_circles):
    _, r = run_circles
    c3 = next(c for c in r["columns"] if c["id"] == "C3")
    D = c3["b"] * 1000
    for s in c3["storeys"]:
        t = s["tie_detail"]
        assert t["s_lo"] == t["s_out"]                                        # one pitch over the whole height
        assert max(25, 3 * t["dia"]) <= t["s_lo"] <= min(75, t["Dk"] / 6)     # cl 26.5.3.2(d)
        assert t["bonus"] is True and "1.05" in s["ties"]
        need = 0.36 * (D ** 2 / t["Dk"] ** 2 - 1) * 25.0 / 415.0                              # (Ag/Ak - 1) fck / fy
        a1 = math.pi * t["dia"] ** 2 / 4
        ratio = (math.pi * (t["Dk"] - t["dia"]) * a1 / t["s_lo"]) / (math.pi * t["Dk"] ** 2 / 4)     # helix over core, per mm
        assert ratio >= need - 1e-12                                          # cl 39.4 volume ratio is met
        assert any("1.05" in ch["text"] for ch in s["checks"])


def test_a_tied_circle_uses_circular_hoops_with_confinement_rules(run_circles):
    _, r = run_circles
    c2 = next(c for c in r["columns"] if c["id"] == "C2")
    for s in c2["storeys"]:
        t = s["tie_detail"]
        assert t["kind"] == "hoop" and t["s_lo"] >= 65 and t["s_out"] >= t["s_lo"] and t["lo"] >= c2["b"] * 1000
        ak, ag = math.pi * t["Dk"] ** 2 / 4, math.pi * (c2["b"] * 1000) ** 2 / 4
        ash_need = 0.09 * t["s_lo"] * t["Dk"] * 25.0 / 500.0 * (ag / ak - 1)             # IS 13920 cl 7.6.1(c)
        assert math.pi * t["dia"] ** 2 / 4 >= ash_need - 1e-9
        assert s["ties"].startswith("hoops")


def test_circle_results_feed_the_outputs(run_circles):
    from p2s.outputs import bbs, schedules
    job, r = run_circles
    sched = schedules.columns(job)
    assert any(s["size"].startswith("D ") for t in sched["types"] for s in t["storeys"])
    rows = bbs.build(job).rows if hasattr(bbs, "build") else []
    text = " ".join(str(x) for x in rows)
    if rows:
        assert "circular hoop" in text and "helical spiral" in text


def test_the_same_circle_design_on_both_solvers(structure_doc, tmp_path):
    from p2s.analysis import frame3d
    if not frame3d.rust_available():
        pytest.skip("p2s_core extension not built")
    out = {}
    for solver in frame3d.SOLVERS:
        _, r = _design(structure_doc, tmp_path, f"par-{solver}", _circles, solver)
        out[solver] = {c["id"]: [(s["main"], s["ties"], s["b"]) for s in c["storeys"]] for c in r["columns"]}
    assert out["python"] == out["rust"]


def test_a_fixed_circle_is_never_grown(structure_doc, tmp_path):
    def edit(st):
        st["columns"]["C2"].update(shape="circle", b=0.3, d=0.3, params={"b": 0.3})
    _, r = _design(structure_doc, tmp_path, "fixed", edit)
    c2 = next(c for c in r["columns"] if c["id"] == "C2")
    assert {s["b"] for s in c2["storeys"]} == {300.0} and c2["params"]["b"]["mode"] == "fixed"
    assert any(s["status"] == "fail" for s in c2["storeys"])                  # 300 mm cannot carry the lower storeys


def test_every_output_is_written_for_a_job_with_circles(run_circles, tmp_path):
    import csv

    import ezdxf
    from p2s.outputs import write_all
    job, _ = run_circles
    write_all(job, str(tmp_path))
    dxf = next(tmp_path.glob("**/S-101*.dxf"))
    doc = ezdxf.readfile(dxf)
    assert len([e for e in doc.modelspace().query("CIRCLE") if e.dxf.layer == "S-COL"]) == 2    # C2 and C3
    assert not list(doc.audit().errors)
    bbs_rows = list(csv.DictReader(next(tmp_path.glob("**/*bbs*.csv")).open()))
    desc = " ".join(" ".join(r.values()) for r in bbs_rows)
    assert "circular hoops" in desc and "spiral" in desc
    html = next(tmp_path.glob("**/*.html")).read_text()
    assert "Ø" in html                                                                 # the report writes a circle as its diameter
