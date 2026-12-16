"""Pattern loading through the analysis (phase F1): continuous beams of 3 and 4 equal spans against hand coefficients
and a three-moment solution that shares no code with p2s, and the pattern combinations of design.common."""
from types import SimpleNamespace

import numpy as np
import pytest

from p2s.analysis import frame3d, patterns
from p2s.analysis.frame3d import Element, Frame, LoadCase, Releases, rect_section
from p2s.design.common import combos
from p2s.model import Beam

E = 25e6
G = E / 2.4
L = 5.0
WD, WL = 10.0, 8.0                 # kN/m: live over 3/4 of dead, so the patterns are needed
SEC = rect_section(0.3, 0.6)
STUB = frame3d.Section(1e4, 1e-3, 1e-3, 1e-3)       # a vertical support, pinned under the beam: carries load, no moment


def _line(n, solver="python"):
    """n equal spans on simple supports; returns the model stand-in and the solved cases."""
    f = Frame(solver=solver)
    xs = [i * L for i in range(n + 1)]
    nodes = [f.node(x, 0, 3.0) for x in xs]
    elems, dl, ll = [], LoadCase("DL"), LoadCase("LL")
    for i in range(n):
        rel = Releases(start=Releases.pinned_end() if i == 0 else (False,) * 6,
                       end=Releases.pinned_end() if i == n - 1 else (False,) * 6)
        e = f.add(Element(nodes[i], nodes[i + 1], E, G, SEC, "beam", f"B{i + 1}", 1.0,
                          rel if rel.any() else None))
        elems.append(e)
        dl.add_dist(e, 0, L, -WD, -WD)
        ll.add_dist(e, 0, L, -WL, -WL)
    for i, nd in enumerate(nodes):
        if i in (0, n):
            f.fixed.add(nd)                                    # end pins: the node held, the beam end released
        else:
            g = f.node(xs[i], 0, 0.0)
            f.fixed.add(g)
            f.add(Element(g, nd, E, G, STUB, "column", f"S{i}", 1.0, Releases.of("auto", "pinned")))
    scheme = SimpleNamespace(
        beams=[Beam(f"B{i + 1}", xs[i], 0.0, xs[i + 1], 0.0, 0.3, 0.6, "floor", line="H-A") for i in range(n)],
        columns=[SimpleNamespace(x=x, y=0.0) for x in xs])
    m = SimpleNamespace(frame=f, scheme=scheme, beam_el={f"L1:B{i + 1}": e for i, e in enumerate(elems)},
                        cases={"DL": dl, "LL": ll})
    return m, elems


def _moments(m, elems, names, n_st=41):
    """Factored 1.5(DL+LL) response per pattern: moment (sagging +) at n_st stations of each span, kNm."""
    f = m.frame
    cases = [m.cases["DL"], *[m.cases[k] for k in names]]
    u = f.solve(cases, lateral=False)
    out = {}
    for k in names:
        rows = []
        for e in elems:
            xs = np.linspace(0, L, n_st)
            fd = 1.5 * (f.end_forces(u["DL"], e, False, m.cases["DL"]) + f.end_forces(u[k], e, False, m.cases[k]))
            mm = f.stations(e, fd, xs, None)["My"]
            # stations() takes the distributed load from the case; do both cases and add
            md = f.stations(e, f.end_forces(u["DL"], e, False, m.cases["DL"]), xs, m.cases["DL"])["My"]
            ml = f.stations(e, f.end_forces(u[k], e, False, m.cases[k]), xs, m.cases[k])["My"]
            rows.append(1.5 * (md + ml))
        out[k] = np.array(rows)
    return out


def _three_moment(loads):
    """Support moments (hogging negative) of equal spans on simple supports under per-span UDLs, EI constant."""
    n = len(loads)
    A = np.zeros((n - 1, n - 1))
    b = np.zeros(n - 1)
    for i in range(1, n):                         # interior support i
        A[i - 1, i - 1] = 2 * (L + L)
        if i > 1:
            A[i - 1, i - 2] = L
        if i < n - 1:
            A[i - 1, i] = L
        b[i - 1] = -(loads[i - 1] * L ** 3 + loads[i] * L ** 3) / 4
    return np.r_[0.0, np.linalg.solve(A, b), 0.0]


def _span_moments(loads, support):
    out = []
    for i, w in enumerate(loads):
        x = np.linspace(0, L, 41)
        ma, mb = support[i], support[i + 1]
        out.append(ma + (mb - ma) * x / L + w * x * (L - x) / 2)
    return np.array(out)


def _envelope(n):
    m, elems = _line(n)
    ps = patterns.build(m)
    assert ps.cases, "this live load should need patterns"
    base = _moments(m, elems, ["LL"])["LL"]
    pats = _moments(m, elems, ps.names)
    stack = np.stack([base] + list(pats.values()))
    return m, ps, stack.max(axis=0), stack.min(axis=0)


def test_a_line_with_light_live_load_needs_no_patterns():
    m, _ = _line(3)
    m.cases["LL"].dist = {e: [(a, b, qa * 0.5, qb * 0.5) for a, b, qa, qb in p] for e, p in m.cases["LL"].dist.items()}
    assert patterns.build(m).cases == []


def test_lines_spans_and_pattern_cases():
    m, _ = _line(3)
    ps = patterns.build(m)
    ln = ps.lines[0]
    assert (ln.level, ln.line, len(ln.spans), ln.cantilevers) == ("L1", "H-A", 3, [])
    assert ln.dead == [WD] * 3 and ln.live == [WL] * 3 and ln.ratio == pytest.approx(0.8)
    assert [p["spans"] for p in ln.patterns][:4] == [(0, 1), (1, 2), (0, 2), (1,)]
    # LLPk carries the live load on its loaded spans and nowhere else
    case = ps.cases[0]
    assert sorted(case.dist) == [m.beam_el["L1:B1"], m.beam_el["L1:B2"]]
    assert ps.for_key("L1:B3")[1] == 2


@pytest.mark.parametrize("n", [3, 4])
def test_the_envelope_matches_the_three_moment_solution(n):
    _, ps, hi, lo = _envelope(n)
    # every arrangement the code allows, solved independently: dead on all spans, live as in the pattern rules
    arrangements = [tuple(p["spans"]) for p in ps.lines[0].patterns] + [tuple(range(n))]
    ref = []
    for spans in arrangements:
        w = [WD + (WL if i in spans else 0.0) for i in range(n)]
        ref.append(1.5 * _span_moments(w, _three_moment(w)))
    ref = np.stack(ref)
    assert np.allclose(hi, ref.max(axis=0), atol=1e-4, rtol=1e-6)
    assert np.allclose(lo, ref.min(axis=0), atol=1e-4, rtol=1e-6)


def test_three_equal_spans_against_the_textbook_coefficients():
    """Hogging at B: 0.100 wd L^2 + 0.117 wl L^2 (live on AB and BC); sagging in the end span 0.080 / 0.101 (live on
    AB and CD); in the middle span 0.025 / 0.075 (live on BC alone). Textbook values, to their three digits."""
    _, _, hi, lo = _envelope(3)
    k = 1.5 * L * L
    assert -lo[0, -1] == pytest.approx(k * (0.100 * WD + 0.117 * WL), rel=0.005)          # support B, end of span 1
    assert hi[0].max() == pytest.approx(k * (0.080 * WD + 0.101 * WL), rel=0.005)         # end span
    assert hi[1].max() == pytest.approx(k * (0.025 * WD + 0.075 * WL), rel=0.01)          # middle span
    # the envelope is what full live load on every span would never reach
    m, elems = _line(3)
    full = _moments(m, elems, ["LL"])["LL"]
    assert -lo[0, -1] > -full[0, -1] * 1.03 and hi[1].max() > full[1].max() * 1.5


def test_four_spans_dead_load_alone_matches_the_exact_fractions():
    """For four equal spans the dead-load support moments are 3/28 wL^2 and 1/14 wL^2."""
    w = [WD] * 4
    s = _three_moment(w)
    assert -s[1] == pytest.approx(3 / 28 * WD * L * L) and -s[2] == pytest.approx(WD * L * L / 14)
    m, elems = _line(4)
    ml = _moments(m, elems, ["LL"])["LL"]
    full = _span_moments([WD + WL] * 4, _three_moment([WD + WL] * 4)) * 1.5
    assert np.allclose(ml, full, atol=1e-6)


@pytest.mark.parametrize("n", [3, 4, 5])
def test_the_envelope_reaches_the_worst_support_and_span_moments_of_every_arrangement(n):
    """What cl 22.4.1 is for: the largest hogging at each support and the largest sagging in each span, against the
    brute-force worst over all 2^n ways of putting the live load on the spans (three-moment equation)."""
    import itertools
    _, ps, hi, lo = _envelope(n)
    worst_sag = np.zeros(n)
    worst_hog = np.zeros(n - 1)
    for mask in itertools.product((0, 1), repeat=n):
        w = [WD + WL * on for on in mask]
        sup = _three_moment(w)
        mm = 1.5 * _span_moments(w, sup)
        worst_sag = np.maximum(worst_sag, mm.max(axis=1))
        worst_hog = np.maximum(worst_hog, -1.5 * sup[1:-1])
    assert np.allclose(np.maximum(hi, 0).max(axis=1), worst_sag, atol=1e-4, rtol=1e-6)
    assert np.allclose(-lo[:-1, -1], worst_hog, atol=1e-4, rtol=1e-6)
    assert len(ps.cases) <= n + 2


def test_four_spans_textbook_support_moments():
    """Four equal spans: dead 3/28 and 1/14 wL^2 at B and C; live 0.121 (spans 1, 2 and 4 loaded) and 0.107 (2 and 3)."""
    _, _, hi, lo = _envelope(4)
    k = 1.5 * L * L
    assert -lo[0, -1] == pytest.approx(k * (3 / 28 * WD + 0.121 * WL), rel=0.003)
    assert -lo[1, -1] == pytest.approx(k * (1 / 14 * WD + 0.107 * WL), rel=0.003)


def test_python_and_rust_solve_the_pattern_cases_alike():
    if not frame3d.rust_available():
        pytest.skip("p2s_core extension not built")
    out = {}
    for solver in frame3d.SOLVERS:
        m, elems = _line(4, solver)
        ps = patterns.build(m)
        out[solver] = np.stack(list(_moments(m, elems, ps.names).values()))
    assert np.abs(out["python"] - out["rust"]).max() < 1e-8


def test_pattern_combinations_swap_the_live_load():
    rng = np.random.default_rng(1)
    vec = {k: rng.normal(size=5) for k in ("DL", "LL", "EX", "EY", "WLX", "WLY", "LLP1", "LLP2")}
    plain, with_p = combos(vec), combos(vec, ["LLP1", "LLP2"])
    assert all(np.array_equal(a["g"], b["g"]) and a["name"] == b["name"] for a, b in zip(plain, with_p))
    extra = with_p[len(plain):]
    carriers = [c for c in plain if "LL" in c["name"]]
    assert len(extra) == 2 * len(carriers) and all(c["pattern"] in ("LLP1", "LLP2") for c in extra)
    g = next(c for c in extra if c["name"] == "1.5(DL+LL) [LLP2]")
    assert np.allclose(g["g"], 1.5 * (vec["DL"] + vec["LLP2"]))
    s = next(c for c in extra if c["name"].startswith("1.2(DL+LL±EX+0.3EY)") and c["name"].endswith("[LLP1]"))
    assert np.allclose(s["g"], 1.2 * (vec["DL"] + vec["LLP1"])) and s["f"] == 1.2
    assert not any("pattern" in c for c in plain)


# ---------------------------------------------------------------------------------------- a whole building
@pytest.fixture(scope="module")
def heavy(tmp_path_factory):
    """The sample with a heavy imposed load (a storage floor: 10 kN/m2), with and without the patterns."""
    import copy
    import json
    from pathlib import Path

    from p2s.codes import is875
    from p2s.doc import ProjectDoc
    from p2s.frame import frame
    from p2s.pipeline import run

    doc = ProjectDoc.model_validate(json.loads((Path(__file__).resolve().parents[2] / "viewer" / "public" / "sample" /
                                                "project.json").read_text()))
    st, _ = frame(doc)
    f = tmp_path_factory.mktemp("heavy") / "p.json"
    f.write_text(json.dumps(doc.model_copy(update={"structure": st}).to_json()))
    old = dict(is875.IMPOSED)
    is875.IMPOSED.update({k: (v * 4 if v else v) for k, v in old.items()})
    try:
        with_p = run(str(f), log=lambda *a: None)
        real = patterns.live_patterns
        patterns.live_patterns = lambda *a, **k: []
        try:
            without = run(str(f), log=lambda *a: None)
        finally:
            patterns.live_patterns = real
    finally:
        is875.IMPOSED.clear()
        is875.IMPOSED.update(old)
    return with_p, without


def test_heavy_live_load_runs_patterns_and_raises_beam_moments(heavy):
    a, b = heavy
    ps = a.results.patterns
    assert ps.cases and ps.patterned() and not b.results.patterns.cases
    assert all(ln.ratio > 0.75 for ln in ps.patterned())
    note = next(n for n in a.model.notes if n["code"] == "LD-PATTERN")
    assert note["severity"] == "info" and "live-load patterns run on them" in note["message"]
    raised = 0
    for key, d in a.beams.items():
        if d["pattern"]:
            e = b.beams[key]
            assert d["Mu"]["M"]["sag"] >= e["Mu"]["M"]["sag"] - 1e-6 and d["Mu"]["L"]["hog"] >= e["Mu"]["L"]["hog"] - 1e-6
            assert d["pattern"]["sag"][1] >= d["pattern"]["sag"][0] - 1e-9
            raised += d["Mu"]["M"]["sag"] > e["Mu"]["M"]["sag"] * 1.02 or d["Mu"]["R"]["hog"] > e["Mu"]["R"]["hog"] * 1.02
            assert any("live-load patterns" in c["text"] for c in d["checks"])
    assert raised, "patterns should govern somewhere with this much imposed load"
