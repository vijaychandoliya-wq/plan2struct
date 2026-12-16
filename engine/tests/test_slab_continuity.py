"""Phase F2 slabs: one-way continuous slabs with live-load patterns, forced one-way panels, sunken slabs.

The strip solver is checked against closed forms and a brute-force search over every live-load arrangement; the
chain finder against panels built by hand; the rest through design runs of the sample building with panels forced
one-way or dropped, so each case is one the rules really meet."""
import copy
import itertools
import json
import math
from pathlib import Path

import numpy as np
import pytest

from p2s.design import continuous as ct
from p2s.design import slabs as sl
from p2s.doc import ProjectDoc
from p2s.frame import check, errors, frame
from p2s.model import Panel
from p2s.types import check_defaults

SAMPLE_DOC = Path(__file__).resolve().parents[2] / "viewer" / "public" / "sample" / "project.json"


# ------------------------------------------------------------------------------------------------ the strip solver
def test_two_equal_spans_have_the_textbook_moments():
    L, w = 4.0, 10.0
    H = ct.hogging([L, L], [w, w])
    assert H == pytest.approx([0.0, w * L ** 2 / 8, 0.0])
    m, x = ct.span_sagging(L, w, H[0], H[1])
    assert m == pytest.approx(9 * w * L ** 2 / 128) and x == pytest.approx(3 * L / 8)


def test_three_equal_spans_under_dead_load_only():
    r = ct.envelope([5.0] * 3, 10.0, 0.0, gamma=1.0)
    assert r["sag"] == pytest.approx([0.08 * 250, 0.025 * 250, 0.08 * 250])
    assert r["hog"] == pytest.approx([0, 0.1 * 250, 0.1 * 250, 0])
    assert not r["patterns"] and [c["name"] for c in r["cases"]] == ["all spans"]
    assert r["shear"][0] == pytest.approx([0.4 * 50, 0.6 * 50])                      # the 0.4 wL and 0.6 wL of Table 13
    assert r["shear"][1] == pytest.approx([0.5 * 50, 0.5 * 50])


def test_unequal_spans_by_the_three_moment_equation_written_out():
    L1, L2, w = 4.0, 3.0, 10.0
    H = ct.hogging([L1, L2], [w, w])
    assert H[1] == pytest.approx((w * L1 ** 3 + w * L2 ** 3) / (8 * (L1 + L2)))      # 910 / 56 = 16.25
    assert H[1] == pytest.approx(16.25)
    va = w * L1 / 2 + (H[0] - H[1]) / L1                                              # left reaction of span 1
    vb = w * L2 / 2 + (H[1] - H[2]) / L2
    assert va + (w * L1 - va) + vb + (w * L2 - vb) == pytest.approx(w * (L1 + L2))
    # the shears at the middle support from the two spans add to the support reaction, and moments balance
    sh = ct.support_shears([L1, L2], [w, w], H)
    assert sh[0][0] == pytest.approx(va) and sh[1][1] == pytest.approx(w * L2 - vb)


def _brute(L, dead, live, gamma=1.0):
    """The worst sagging in each span and hogging at each support over every arrangement of the live load."""
    n = len(L)
    sag = np.zeros(n)
    hog = np.zeros(n + 1)
    for pat in itertools.product((0, 1), repeat=n):
        w = [gamma * (dead + live * p) for p in pat]
        H = ct.hogging(L, w)
        hog = np.maximum(hog, H)
        for i in range(n):
            sag[i] = max(sag[i], ct.span_sagging(L[i], w[i], H[i], H[i + 1])[0])
    return sag, hog


@pytest.mark.parametrize("n", [3, 4, 5])
def test_the_pattern_envelope_equals_the_worst_of_all_arrangements(n):
    L = [5.0] * n
    r = ct.envelope(L, 10.0, 8.0, gamma=1.0)
    sag, hog = _brute(L, 10.0, 8.0)
    assert r["patterns"] and len(r["cases"]) <= n + 3                                  # all spans, then at most n + 2
    assert r["sag"] == pytest.approx(sag, rel=1e-9)
    assert r["hog"] == pytest.approx(hog, rel=1e-9)


def test_unequal_spans_and_loads_also_match_the_brute_force_search():
    L = [3.0, 4.2, 3.6, 2.8]
    dead = np.array([5.0, 6.5, 5.0, 4.0])
    live = np.array([5.0, 4.0, 6.0, 5.0])
    r = ct.envelope(L, dead, live, gamma=1.0)
    n = len(L)
    sag = np.zeros(n)
    hog = np.zeros(n + 1)
    for pat in itertools.product((0, 1), repeat=n):
        w = dead + live * np.array(pat)
        H = ct.hogging(L, w)
        hog = np.maximum(hog, H)
        for i in range(n):
            sag[i] = max(sag[i], ct.span_sagging(L[i], w[i], H[i], H[i + 1])[0])
    assert r["sag"] == pytest.approx(sag, rel=1e-9) and r["hog"] == pytest.approx(hog, rel=1e-9)


def test_four_and_three_span_numbers_match_the_beam_pattern_results_of_phase_f1():
    r3 = ct.envelope([5.0] * 3, 10.0, 8.0, gamma=1.0)
    assert r3["sag"] == pytest.approx([40.11, 21.25, 40.11], abs=0.01) and r3["hog"][1] == pytest.approx(48.33, abs=0.01)
    r4 = ct.envelope([5.0] * 4, 10.0, 8.0, gamma=1.0)
    assert r4["sag"] == pytest.approx([39.05, 25.17, 25.17, 39.05], abs=0.02)
    assert r4["hog"][1:4] == pytest.approx([50.89, 39.29, 50.89], abs=0.01)


def test_a_light_live_load_runs_no_patterns_and_all_spans_loaded_is_the_whole_envelope():
    r = ct.envelope([3.5, 3.0, 3.5], 5.0, 2.0)                                         # 2 <= 0.75 x 5: cl 22.4.1(b)
    assert not r["patterns"] and len(r["cases"]) == 1
    full = ct.hogging([3.5, 3.0, 3.5], np.full(3, 1.5 * 7.0))
    assert r["hog"] == pytest.approx(full)


def test_design_loads_are_factored_by_one_and_a_half():
    r1 = ct.envelope([4.0, 4.0], 6.0, 2.0, gamma=1.0)
    r15 = ct.envelope([4.0, 4.0], 6.0, 2.0)
    assert r15["hog"] == pytest.approx(1.5 * r1["hog"]) and r15["sag"] == pytest.approx(1.5 * r1["sag"])


def test_a_span_with_no_sagging_is_zero_not_negative():
    # a short span between two heavy ones hogs all the way: no sagging to design for
    r = ct.envelope([6.0, 1.0, 6.0], [10.0, 0.5, 10.0], 0.0, gamma=1.0)
    assert r["sag"][1] == 0.0 and r["hog"][1] > 0 and r["hog"][2] > 0


# ------------------------------------------------------------------------------------------------ chains and levels
def _panel(pid, x0, y0, x1, y1, **kw):
    return Panel(pid, x0, y0, x1, y1, kw.pop("kind", "slab"), **kw)


def test_one_way_panels_edge_to_edge_make_a_chain_in_span_order():
    a, b, c = _panel("A", 0, 0, 3, 8), _panel("B", 3, 0, 6.5, 8), _panel("C", 6.5, 0, 9.5, 8)
    (chain,) = sl._chains([c, a, b])
    assert [p.id for p in chain] == ["A", "B", "C"]


def test_a_chain_is_broken_by_a_gap_a_different_extent_a_step_or_another_direction():
    a, b = _panel("A", 0, 0, 3, 8), _panel("B", 3, 0, 6, 8)
    assert len(sl._chains([a, b])) == 1
    assert not sl._chains([a, _panel("B", 3.2, 0, 6, 8)])                              # a gap
    assert not sl._chains([a, _panel("B", 3, 0, 6, 7)])                                # shorter along the supports
    assert not sl._chains([a, _panel("B", 3, 0, 6, 8, sunk=0.3)])                      # a step
    assert not sl._chains([a, _panel("B", 3, 0, 11.5, 3)])                             # spans the other way
    assert not sl._chains([a, _panel("B", 3, 0, 6, 8, kind="lift")])                   # a well is not a slab


def test_a_sliver_ends_a_strip_instead_of_becoming_a_span_of_a_few_millimetres():
    a, sliver, c = _panel("A", 0, 0, 3, 8), _panel("B", 3, 0, 3.012, 8), _panel("C", 3.012, 0, 6, 8)
    assert not sl._chains([a, sliver, c])                                            # nothing left on either side of it
    d = _panel("D", 6, 0, 9, 8)
    (chain,) = sl._chains([a, sliver, c, d])
    assert [p.id for p in chain] == ["C", "D"] and sl.MIN_STRIP_SPAN == 0.5


def test_two_way_panels_do_not_chain_unless_forced_one_way():
    a, b = _panel("A", 0, 0, 4, 4.5), _panel("B", 4, 0, 8, 4.5)
    assert not sl._chains([a, b])
    a.spanning = b.spanning = "one_way"
    assert len(sl._chains([a, b])) == 1 and sl._short_along_x(a)


def test_a_chain_across_y_is_found_too():
    a, b = _panel("A", 0, 0, 8, 3), _panel("B", 0, 3, 8, 6.5)
    (chain,) = sl._chains([a, b])
    assert [p.id for p in chain] == ["A", "B"] and not sl._short_along_x(a)


def test_a_step_is_discontinuous_and_a_flush_neighbour_is_continuous():
    a, b = _panel("A", 0, 0, 3, 8), _panel("B", 3, 0, 6, 8)
    assert sl._edges(a, [a, b])["E"] and sl._edges(b, [a, b])["W"]
    b.sunk = 0.3
    assert not sl._edges(a, [a, b])["E"] and not sl._edges(b, [a, b])["W"]
    st = sl._steps(b, [a, b])
    assert st["W"]["mm"] == pytest.approx(300.0) and st["W"]["panels"] == ["A"] and set(st) == {"W"}
    assert sl._steps(a, [a, b])["E"]["mm"] == pytest.approx(-300.0)
    assert sl._steps(a, [a, _panel("C", 3, 0, 6, 8)]) == {}                             # explicit zero is flush


# ------------------------------------------------------------------------------------------------ design runs
@pytest.fixture(scope="module")
def scenario(tmp_path_factory):
    from p2s.outputs import results_json
    from p2s.pipeline import run
    folder = tmp_path_factory.mktemp("slabs")
    base = ProjectDoc.model_validate(json.loads(SAMPLE_DOC.read_text()))
    st, _ = frame(base)
    framed = base.model_copy(update={"structure": st}).to_json()
    cache = {}

    def make(name, edit=lambda st: None, basis=None):
        if name not in cache:
            d = copy.deepcopy(framed)
            edit(d["structure"])
            d["basis"].update(basis or {})
            f = folder / f"{name}.json"
            f.write_text(json.dumps(d))
            job = run(str(f), log=lambda *a: None)
            cache[name] = (job, json.loads(json.dumps(results_json.build(job))), d)
        return cache[name]
    return make


def _force_rows(st):
    for k in ("S1", "S2", "S4", "S5"):                     # the two 2-span rows either side of the lift S3
        st["slabs"][k]["type"] = "slab.one_way"


def _slab(r, sid, level="First"):
    return next(s for s in r["slabs"] if s["id"] == sid and s["level"] == level)


def test_forced_rows_are_two_continuous_strips_broken_by_the_lift(scenario):
    job, r, _ = scenario("rows", _force_rows)
    assert r["summary"]["all_pass"] and r["summary"]["converged"]
    for ids in (("S1", "S2"), ("S4", "S5")):
        for k, sid in enumerate(ids):
            s = _slab(r, sid)
            c = s["continuous"]
            assert c["chain"] == list(ids) and c["index"] == k and len(c["spans"]) == 2
            assert s["case"].startswith("one-way, continuous over 2 spans")
            assert s["classification"]["spanning"].startswith("one-way")
    assert not any(s["id"] == "S3" for s in r["slabs"])                                   # the lift is not a slab
    assert all("continuous" not in s for s in r["slabs"] if s["id"] not in ("S1", "S2", "S4", "S5"))


def test_the_strip_moments_are_the_three_moment_solution_of_the_panel_loads(scenario):
    job, r, _ = scenario("rows", _force_rows)
    loads = {(pl["level"], pl["panel"]): pl for pl in job.model.panel_loads}
    pans = {p.id: p for p in job.scheme.panels}
    for level in ("First", "Terrace"):
        s1, s2 = _slab(r, "S1", level), _slab(r, "S2", level)
        L1, L2 = (pans[i].x1 - pans[i].x0 for i in ("S1", "S2"))                         # spans along X, centre to centre
        w1 = 1.5 * (loads[(level, "S1")]["dead"] + loads[(level, "S1")]["live"])
        w2 = 1.5 * (loads[(level, "S2")]["dead"] + loads[(level, "S2")]["live"])
        H = (w1 * L1 ** 3 + w2 * L2 ** 3) / (8 * (L1 + L2))
        assert s1["Mu"]["x_sup"] == pytest.approx(H, abs=2e-3) and s2["Mu"]["x_sup"] == pytest.approx(H, abs=2e-3)
        va = w1 * L1 / 2 - H / L1
        x = va / w1                                                                      # where the shear is zero
        assert s1["Mu"]["x_mid"] == pytest.approx(va * x - w1 * x * x / 2, abs=2e-3)       # the export rounds to 1e-3
        vb = w2 * L2 / 2 - H / L2
        assert s2["Mu"]["x_mid"] == pytest.approx(vb ** 2 / (2 * w2), abs=2e-3)


def _area(bars: str) -> float:
    """mm2 per metre of '8 @ 125'."""
    dia, spacing = (float(x) for x in bars.split("@"))
    return math.pi * dia ** 2 / 4 * 1000 / spacing


def test_the_strip_steel_carries_its_moments_and_the_checks_say_what_was_done(scenario):
    from p2s.codes import is456
    job, r, _ = scenario("rows", _force_rows)
    for sid in ("S1", "S2"):
        s = _slab(r, sid)
        D = s["D"]
        dx = D - 30 - 5
        for key in ("x_mid", "x_sup"):
            ast = _area(s["steel"][key])
            assert ast >= is456.slab_min_steel(500, 1000, D) - 1e-9
            assert ast >= is456.ast_singly(s["Mu"][key] * 1e6, 25.0, 500.0, 1000, dx) - 1e-6
        text = " ".join(c["text"] for c in s["checks"])
        assert "continuous strip S1 + S2" in text and "live load on all spans" in text
        assert s["status"] == "ok"


def test_a_heavy_live_load_runs_the_patterns_and_the_moments_rise(scenario, monkeypatch):
    from p2s.codes import is875
    heavy = {k: (v * 4 if v else v) for k, v in dict(is875.IMPOSED).items()}
    monkeypatch.setattr(is875, "IMPOSED", heavy)
    job, r, _ = scenario("rows-heavy", _force_rows)
    _, r0, _ = scenario("rows", _force_rows)
    c = _slab(r, "S1")["continuous"]
    assert c["patterns"] and len(c["cases"]) >= 2 and c["cases"][0] == "all spans"
    assert _slab(r, "S1")["Mu"]["x_sup"] > _slab(r0, "S1")["Mu"]["x_sup"]
    assert "live-load patterns run" in " ".join(x["text"] for x in _slab(r, "S1")["checks"])
    # whatever arrangement governs, no arrangement of two spans is worse than the envelope
    pans = {p.id: p for p in job.scheme.panels}
    loads = {(pl["level"], pl["panel"]): pl for pl in job.model.panel_loads}
    L = [pans[i].x1 - pans[i].x0 for i in ("S1", "S2")]
    dead = [loads[("First", i)]["dead"] for i in ("S1", "S2")]
    live = [loads[("First", i)]["live"] for i in ("S1", "S2")]
    worst = 0.0
    for pat in itertools.product((0, 1), repeat=2):
        w = [1.5 * (d + l * p) for d, l, p in zip(dead, live, pat)]
        worst = max(worst, ct.hogging(L, w)[1])
    assert _slab(r, "S1")["Mu"]["x_sup"] == pytest.approx(worst, abs=2e-3)


def test_a_forced_one_way_panel_alone_uses_the_coefficients_and_loads_only_the_long_beams(scenario):
    def edit(st):
        st["slabs"]["S11"]["type"] = "slab.one_way"
    job, r, _ = scenario("single", edit)
    s = _slab(r, "S11")
    assert s["case"] == "one-way (IS 456 Table 12 coefficients), forced"
    assert "continuous" not in s and s["steel"]["y_mid"] != "-"                          # distribution steel
    pl = next(p for p in job.model.panel_loads if p["panel"] == "S11" and p["level"] == "First")
    assert pl["mode"] == "oneway"
    assert next(p for p in job.model.panel_loads if p["panel"] == "S12" and p["level"] == "First")["mode"] == "twoway"
    assert s.get("torsion_steel") is None                                                  # no corner mesh on a one-way slab
    assert r["summary"]["all_pass"]


def test_the_one_way_type_is_designed_and_two_way_still_planned():
    assert check_defaults({"slab": "slab.one_way"})["slab"] == "slab.one_way"
    with pytest.raises(ValueError, match="not designed"):
        check_defaults({"slab": "slab.two_way"})


def test_a_project_default_of_one_way_makes_every_slab_panel_one_way(tmp_path):
    from p2s.pipeline import run
    base = ProjectDoc.model_validate(json.loads(SAMPLE_DOC.read_text()))
    st, _ = frame(base)
    d = base.model_copy(update={"structure": st}).to_json()
    d["defaults"] = {"slab": "slab.one_way"}
    f = tmp_path / "one.json"
    f.write_text(json.dumps(d))
    job = run(str(f), log=lambda *a: None)
    slabs = [p for p in job.scheme.panels if p.kind == "slab"]
    assert slabs and all(p.spanning == "one_way" for p in slabs)
    assert all(pl["mode"] == "oneway" for pl in job.model.panel_loads if pl["kind"] == "slab")
    assert any("continuous" in s for s in job.slabs)                                       # rows of panels became strips


# ------------------------------------------------------------------------------------------------ sunken slabs
def _sink(st, depth=300):
    st["slabs"]["S2"]["params"] = {"sunk": depth}


def test_the_drop_is_a_parameter_with_a_range_and_not_for_a_cantilever():
    base = ProjectDoc.model_validate(json.loads(SAMPLE_DOC.read_text()))
    st, _ = frame(base)
    doc = base.model_copy(update={"structure": st})

    def codes(edit):
        d = doc.to_json()
        edit(d["structure"])
        return {n["code"] for n in errors(check(ProjectDoc.model_validate(d)))}
    assert not codes(lambda s: s["slabs"]["S2"].update(params={"sunk": 300}))
    assert "PARAM-RANGE" in codes(lambda s: s["slabs"]["S2"].update(params={"sunk": 700}))
    assert "PARAM-UNKNOWN" in codes(lambda s: s["slabs"]["CS1"].update(params={"sunk": 300}))


def test_a_set_drop_loads_the_slab_with_its_fill_and_zero_removes_the_toilet_default(scenario):
    job0, r0, _ = scenario("base-sunk", lambda st: None)
    job, r, _ = scenario("sunk", _sink)
    job_z, rz, _ = scenario("sunk-zero", lambda st: st["slabs"]["S2"].update(params={"sunk": 0}))
    dead = lambda j, p, lv="First": next(x for x in j.model.panel_loads if x["panel"] == p and x["level"] == lv)
    t = lambda j: j.model.slab_t["First"]
    basis = job.project.basis
    own = lambda j: 25.0 * t(j) + basis.floor_finish
    part = lambda j: dead(j, "S2")["partition"] / ((6.5 - 3.5) * (12.0 - 8.0))
    assert dead(job, "S2")["dead"] == pytest.approx(own(job) + 19.0 * 0.3 + part(job), abs=2e-3)
    assert dead(job0, "S2")["dead"] == pytest.approx(own(job0) + basis.sunk_fill + part(job0), abs=2e-3)   # auto toilet, as before
    assert dead(job_z, "S2")["dead"] == pytest.approx(own(job_z) + part(job_z), abs=2e-3)               # flush: no fill at all


def test_a_drop_makes_its_edges_steps_with_the_neighbours_noted_on_both_sides(scenario):
    job, r, _ = scenario("sunk", _sink)
    s2, s1 = _slab(r, "S2"), _slab(r, "S1")
    assert s2["sunk"] == 300.0 and "sunk" not in s1
    assert s2["steps"]["W"] == {"mm": 300.0, "panels": ["S1"]} and s2["steps"]["S"]["panels"] == ["S8"]
    assert s1["steps"]["E"] == {"mm": -300.0, "panels": ["S2"]}
    assert not s2["continuity"]["W"] and not s1["continuity"]["E"]
    assert any("step of 300 mm against S1" in c["text"] for c in s2["checks"])
    assert any("step of 300 mm against S2" in c["text"] for c in s1["checks"])
    assert "steps" not in _slab(r, "S4")                                                    # nothing else moved


def test_beams_round_a_drop_reach_below_the_soffit_of_its_slab(scenario):
    job, r, _ = scenario("sunk", _sink)
    t = job.model.slab_t["First"] * 1000
    need = 300 + t + 50
    around = [b for b in r["beams"] if any("sunk slab beside it" in c["text"] for lv in b["levels"] if lv["level"] == "First"
                                          for c in lv["checks"])]
    assert len(around) == 5                                                                 # the beams on S2's four sides and the line it shares
    for b in around:
        lv = next(l for l in b["levels"] if l["level"] == "First")
        assert lv["D"] >= need - 1e-6 and lv["status"] == "ok"
    assert r["summary"]["all_pass"]


def _west_beam(res):
    """The floor beam on S2's west edge: x = 3.5, from y = 8 to 12."""
    for b in res["beams"]:
        if abs(b["x1"] - 3.5) < 1e-6 and abs(b["x2"] - 3.5) < 1e-6 and min(b["y1"], b["y2"]) >= 8 - 1e-6 \
           and max(b["y1"], b["y2"]) <= 12 + 1e-6 and b["group"] == "floor":
            return b


def test_a_fixed_shallow_beam_beside_a_drop_fails_and_says_why(scenario):
    def edit(st):
        _sink(st)
        for b in st["beams"].values():
            if abs(b["x1"] - 3.5) < 1e-6 and abs(b["x2"] - 3.5) < 1e-6 and min(b["y1"], b["y2"]) >= 8 - 1e-6 \
               and max(b["y1"], b["y2"]) <= 12 + 1e-6 and b["group"] == "floor":
                b["params"] = {"D": 0.40}
    job, r, _ = scenario("sunk-fixed", edit)
    b = _west_beam(r)
    lv = next(l for l in b["levels"] if l["level"] == "First")
    assert lv["D"] == 400.0 and lv["status"] == "fail"                                      # a fixed size is never grown
    bad = [c["text"] for c in lv["checks"] if not c["ok"] and "sunk slab beside it" in c["text"]]
    assert bad and "needs at least 525 mm overall" in bad[0] and "has 400 mm" in bad[0]
    assert not r["summary"]["all_pass"]


def test_a_dropped_slab_gives_its_beam_no_flange(scenario):
    _, r0, _ = scenario("base-sunk", lambda st: None)
    _, r, _ = scenario("sunk", _sink)

    west = lambda res: next(l for l in _west_beam(res)["levels"] if l["level"] == "First")
    before, after = west(r0), west(r)
    assert before["flange"]["kind"] == "T"
    assert after["flange"]["kind"] == "L" and after["flange"]["bf"] < before["flange"]["bf"]       # only the flush side is a flange


def test_the_sunk_density_is_a_design_basis_field():
    from p2s.model import DesignBasis
    assert DesignBasis().sunk_density == 19.0
