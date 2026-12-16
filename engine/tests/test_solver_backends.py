"""The Python and Rust solvers give the same answers.

The Rust solver is the p2s_core extension (core/crates/p2s-py). These tests are skipped when
it is not built. The suite runs on rust when it is built; set P2S_SOLVER=python for the other.
"""
import numpy as np
import pytest

from p2s.analysis import frame3d
from p2s.analysis.frame3d import Diaphragm, Element, Frame, LoadCase, rect_section
from p2s.analysis.frame_io import dumps, loads

from test_frame3d import E, G, _portal

needs_rust = pytest.mark.skipif(not frame3d.rust_available(), reason="p2s_core extension not built")


def _rel(a, b):
    return float(np.abs(np.asarray(a) - np.asarray(b)).max() / np.abs(np.asarray(b)).max())


def _with_diaphragms(solver):
    f, nid, members, c = _portal()
    f.solver = solver
    for z in (3.0, 6.0):
        nodes = [n for (x, y, zz), n in nid.items() if zz == z]
        f.diaphragms.append(Diaphragm(f"L{z}", z, nodes, (3.0, 2.0), mass=50.0, inertia=50.0 * 89 / 12))
    ex = LoadCase("EX", master={0: np.array([40.0, 0, 5.0]), 1: np.array([100.0, -20.0, 10.0])})
    return f, c, ex


@needs_rust
def test_static_cases_match():
    out = {}
    for solver in frame3d.SOLVERS:
        f, c, ex = _with_diaphragms(solver)
        out[solver] = (f.solve([c], lateral=False)["L"], f.solve([ex], lateral=True)["EX"])
    for py, rs in zip(out["python"], out["rust"]):
        assert _rel(rs, py) < 1e-11


@needs_rust
def test_modal_and_expansion_match():
    res = {}
    for solver in frame3d.SOLVERS:
        f, _, _ = _with_diaphragms(solver)
        w, phi, m = f.modal()
        res[solver] = (w, phi, m, np.array([f.expand(phi[:, k]) for k in range(len(w))]))
    (w0, p0, m0, u0), (w1, p1, m1, u1) = res["python"], res["rust"]
    assert _rel(w1, w0) < 1e-11
    assert np.array_equal(m0, m1)
    for k in range(len(w0)):
        s = np.sign(p0[:, k] @ p1[:, k])        # mode shapes are unique up to sign
        assert _rel(s * p1[:, k], p0[:, k]) < 1e-9
        assert _rel(s * u1[k], u0[k]) < 1e-9


def _sample_model():
    from p2s.analysis.build import build_model
    from p2s.project import load_project
    from p2s.scheme import generate, preliminary_column_sizes
    from pathlib import Path

    folder = Path(__file__).resolve().parents[2] / "samples" / "g4-from-dxf"
    project = load_project(folder)
    scheme = generate(project)
    preliminary_column_sizes(scheme, project, sum(1 for lv in project.levels if lv.kind in ("floor", "roof")))
    return build_model(project, scheme, None)


@needs_rust
def test_sample_building_matches():
    model = _sample_model()
    f = model.frame
    cases = [model.cases["DL"], model.cases["LL"]]
    lateral = [model.cases["WLX"], model.cases["WLY"]]
    f.solver = "python"
    py = {**f.solve(cases, False), **f.solve(lateral, True)}
    w0 = f.modal()[0]
    f.solver = "rust"
    rs = {**f.solve(cases, False), **f.solve(lateral, True)}
    w1 = f.modal()[0]
    for k in py:
        assert _rel(rs[k], py[k]) < 1e-10, k
    assert _rel(w1, w0) < 1e-10


@needs_rust
def test_result_vectors_match():
    """run.py's flat result vector (beam stations, column end forces, reactions, drifts)."""
    from p2s.analysis import run

    model = _sample_model()
    f = model.frame
    lay = run._layout(model)
    rust_vector = run._rust_vector(model, lay)
    for names, lateral in ((("DL", "LL"), False), (("WLX", "WLY"), True)):
        cases = [model.cases[k] for k in names]
        for k, u in f.solve(cases, lateral).items():
            py = run._vector(model, lay, u, model.cases[k], lateral)
            assert _rel(rust_vector(u, model.cases[k], lateral), py) < 1e-12, k
    w, phi, _ = f.modal()
    u = f.expand(phi[:, 0])                         # a mode shape: no case, cracked
    assert _rel(rust_vector(u, None, True), run._vector(model, lay, u, None, True)) < 1e-12


@needs_rust
def test_recovery_rejects_bad_input():
    import p2s_core

    f, c, _ = _with_diaphragms("rust")
    text = dumps(f, [])
    with pytest.raises(ValueError, match="not a support"):
        p2s_core.Recovery(text, beams=[], columns=[], reactions=[(len(f.xyz) - 1, 0)], drift=[], size=6)
    with pytest.raises(ValueError, match="needs 12 values"):
        p2s_core.Recovery(text, beams=[], columns=[(0, 4)], reactions=[], drift=[], size=12)
    rec = p2s_core.Recovery(text, beams=[], columns=[(0, 0)], reactions=[], drift=[], size=12)
    with pytest.raises(ValueError, match="expected"):
        rec.vector(b"\0" * 8, None, False)


@needs_rust
def test_rust_errors_map_to_python_exceptions():
    import p2s_core

    f = Frame(solver="rust")
    a, b = f.node(0, 0, 0), f.node(0, 0, 0)
    f.fixed.add(a)
    f.add(Element(a, b, E, G, rect_section(0.3, 0.3), "column"))
    with pytest.raises(ZeroDivisionError):          # what the Python solver raises
        f.solve([LoadCase("P")], lateral=False)

    f = Frame(solver="rust")                        # no supports at all
    a, b = f.node(0, 0, 0), f.node(3, 0, 0)
    f.add(Element(a, b, E, G, rect_section(0.3, 0.3), "beam"))
    with pytest.raises(p2s_core.UnstableError):
        f.solve([LoadCase("P")], lateral=False)


def _same(rust, py, exact):
    """Rust and Python kernel output agree: bit for bit where that is known to hold, else to
    rounding (1e-13 of the largest value, a few units in the last place)."""
    rust, py = np.asarray(rust, float), np.asarray(py, float)
    if exact:
        return np.array_equal(rust, py)
    return rust.shape == py.shape and float(np.abs(rust - py).max()) <= 1e-13 * float(np.abs(py).max())


@needs_rust
def test_is456_kernels_match():
    """The Rust IS 456 kernels give the Python numbers.

    On Apple silicon (aarch64) they are bit-identical: the port copies numpy.interp, the fused
    multiply-add numpy's compiled interp uses there, and numpy's pairwise summation. Other
    platforms' numpy builds round some sums differently in the last bit, so there they are
    checked to rounding."""
    import itertools
    import platform

    import p2s_core
    from p2s.codes import is456
    from p2s.design import columns

    exact = platform.machine().lower() in ("arm64", "aarch64")
    k = p2s_core.is456
    for ast, asc, fck, fy, (b, d) in itertools.product(
            (300.0, 942.5, 2400.0, 6000.0), (0.0, 402.1, 1500.0), (20, 25, 30), (250, 415, 500),
            ((230.0, 450.0), (300.0, 600.0))):
        args = (ast, asc, fck, fy, b, d - 50, 50.0)
        assert _same(k.moment_capacity(*args), is456.moment_capacity(*args), exact), args
    for b, d in ((300.0, 300.0), (300.0, 450.0), (400.0, 600.0), (750.0, 750.0)):
        for n, dia, kx, ky in columns.layouts(b, d, 40.0):
            for fck, fy in ((25, 500), (30, 415)):
                for (P, M), (rp, rm) in zip(columns.curves(b, d, 40.0, n, dia, kx, ky, fck, fy),
                                            columns.rust_curves(b, d, 40.0, n, dia, kx, ky, fck, fy)):
                    assert _same(np.frombuffer(rp, "<f8"), P, exact), (b, d, n, dia)
                    assert _same(np.frombuffer(rm, "<f8"), M, exact), (b, d, n, dia)


def _diff(x, y, path=""):
    """Where two design results differ beyond float rounding."""
    if isinstance(x, dict):
        if x.keys() != y.keys():
            return [f"{path}: keys differ"]
        return [d for k in x for d in _diff(x[k], y[k], f"{path}.{k}")]
    if isinstance(x, (list, tuple)):
        if len(x) != len(y):
            return [f"{path}: length {len(x)} vs {len(y)}"]
        return [d for i, (p, q) in enumerate(zip(x, y)) for d in _diff(p, q, f"{path}[{i}]")]
    if isinstance(x, np.ndarray):
        return [] if np.allclose(x, y, rtol=1e-9, atol=1e-12) else [f"{path}: arrays differ"]
    if isinstance(x, (float, np.floating)) or isinstance(y, (float, np.floating)):
        return [] if abs(float(x) - float(y)) <= 1e-9 * max(abs(float(x)), abs(float(y)), 1.0) else [f"{path}: {x} vs {y}"]
    return [] if x == y else [f"{path}: {x!r} vs {y!r}"]


@needs_rust
def test_pipeline_designs_match_on_both_solvers(job, monkeypatch):
    """The whole pipeline on the other solver gives the same designs as the session's run."""
    from conftest import SAMPLE
    from p2s.pipeline import run

    other = "python" if job.model.frame.solver == "rust" else "rust"
    monkeypatch.setenv("P2S_SOLVER", other)
    alt = run(SAMPLE, log=lambda *a: None)
    assert alt.model.frame.solver == other
    for name in ("beams", "columns", "scwb", "slabs", "footings", "notes", "history"):
        assert not _diff(getattr(job, name), getattr(alt, name), name), name


def test_frame_json_round_trip():
    f, c, ex = _with_diaphragms("python")
    g, cases = loads(dumps(f, [(c, False), (ex, True)]), solver="python")
    assert [(lc.name, lat) for lc, lat in cases] == [("L", False), ("EX", True)]
    for (lc, lat), orig in zip(cases, (c, ex)):
        assert _rel(g.solve([lc], lat)[lc.name], f.solve([orig], lat)[orig.name]) < 1e-14


def test_solver_choice(monkeypatch):
    monkeypatch.setenv("P2S_SOLVER", "python")
    assert Frame().solver == "python"
    for unset in ("auto", ""):
        monkeypatch.setenv("P2S_SOLVER", unset)
        assert Frame().solver == ("rust" if frame3d.rust_available() else "python")
    monkeypatch.delenv("P2S_SOLVER")
    assert Frame().solver == ("rust" if frame3d.rust_available() else "python")
    monkeypatch.setenv("P2S_SOLVER", "fortran")
    with pytest.raises(ValueError):
        Frame()
    with pytest.raises(ValueError):
        Frame(solver="fortran")
