"""Elastic supports: springs under nodes, and partial restraints (phase G1).

Checked on both solvers against closed forms (u = P/k, a cantilever on a rotational spring, a free beam on uniform
springs), against the fixed base a very stiff spring approaches, and against each other on a framed building. The Rust
checks are skipped when the p2s_core extension is not built."""
import numpy as np
import pytest

from p2s.analysis import frame3d
from p2s.analysis.frame3d import Diaphragm, Element, Frame, LoadCase, rect_section
from p2s.analysis.frame_io import dumps, loads

from test_frame3d import E, G, _portal

SOLVERS = [pytest.param("python"),
           pytest.param("rust", marks=pytest.mark.skipif(not frame3d.rust_available(), reason="p2s_core extension not built"))]


def _column(solver, k, L=3.0, load=(0, 0, 0, 0, 0, 0)):
    f = Frame(solver=solver)
    a, b = f.node(0, 0, 0), f.node(0, 0, L)
    sec = rect_section(0.3, 0.5)
    f.add(Element(a, b, E, G, sec, "column"))
    f.spring(a, k)
    f.restrain(a, [kk == 0 for kk in k])            # held where there is no spring
    c = LoadCase("P")
    c.add_nodal(b, list(load))
    return f, a, b, sec, c


@pytest.mark.parametrize("solver", SOLVERS)
def test_column_on_a_vertical_spring_settles_by_p_over_k(solver):
    P, k, L = 200.0, 8e4, 3.0
    f, a, b, sec, c = _column(solver, [0, 0, k, 0, 0, 0], L, [0, 0, -P, 0, 0, 0])
    u = f.solve([c], lateral=False)["P"]
    assert u[6 * a + 2] == pytest.approx(-P / k, rel=1e-9)
    assert u[6 * b + 2] == pytest.approx(-P / k - P * L / (E * sec.A), rel=1e-9)
    R = f.reactions(u, c, False)[a]
    assert R[2] == pytest.approx(P, rel=1e-9)                                  # the spring takes the whole load
    assert np.abs(R[[0, 1, 3, 4, 5]]).max() < 1e-9                             # and nothing at the other DOFs


@pytest.mark.parametrize("solver", SOLVERS)
def test_cantilever_on_a_rotational_spring(solver):
    H, kr, L = 15.0, 6e4, 3.0
    f, a, b, sec, c = _column(solver, [0, 0, 0, 0, kr, 0], L, [H, 0, 0, 0, 0, 0])
    u = f.solve([c], lateral=False)["P"]
    theta = H * L / kr
    assert abs(u[6 * a + 4]) == pytest.approx(theta, rel=1e-9)
    assert u[6 * b] == pytest.approx(H * L ** 3 / (3 * E * sec.Iz) + theta * L, rel=1e-9)    # flexure + the rigid rotation
    R = f.reactions(u, c, False)[a]
    assert abs(R[4]) == pytest.approx(H * L, rel=1e-9)


@pytest.mark.parametrize("solver", SOLVERS)
def test_a_free_beam_on_uniform_springs_settles_evenly_without_bending(solver):
    L, n, w, kl = 6.0, 12, 20.0, 5e3
    h = L / n
    f = Frame(solver=solver)
    nodes = [f.node(h * i, 0, 0) for i in range(n + 1)]
    els = [f.add(Element(nodes[i], nodes[i + 1], E, G, rect_section(0.3, 0.5), "beam")) for i in range(n)]
    c = LoadCase("W")
    for i, nd in enumerate(nodes):
        trib = h / 2 if i in (0, n) else h
        f.spring(nd, [0, 0, kl * trib, 0, 0, 0])
        c.add_nodal(nd, [0, 0, -w * trib, 0, 0, 0])
    f.restrain(nodes[0], [True, True, False, True, False, True])           # no sliding or twisting
    u = f.solve([c], lateral=False)["W"]
    assert all(u[6 * nd + 2] == pytest.approx(-w / kl, rel=1e-9) for nd in nodes)
    ef = f.end_forces(u, els[n // 2], False, c)
    assert np.abs(ef).max() < 1e-6


@pytest.mark.parametrize("solver", SOLVERS)
def test_a_very_stiff_spring_is_a_fixed_base(solver):
    f, nid, _, c = _portal()
    f.solver = solver
    fixed = f.solve([c], lateral=False)["L"]
    base = sorted(f.fixed)
    f.fixed.clear()
    for n in base:
        f.spring(n, [1e13] * 6)
    soft = f.solve([c], lateral=False)["L"]
    assert np.abs(soft - fixed).max() < 1e-8 * np.abs(fixed).max() + 1e-12


@pytest.mark.parametrize("solver", SOLVERS)
def test_reactions_at_springs_balance_the_applied_load(solver):
    f, nid, _, c = _portal()
    f.solver = solver
    base = sorted(f.fixed)
    f.fixed.clear()
    for n in base:
        f.restrain(n, [True, True, False, False, False, True])             # the soil cannot move it sideways, but it can sink and tilt
        f.spring(n, [0, 0, 5e5, 8e5, 8e5, 0])
    u = f.solve([c], lateral=False)["L"]
    R = f.reactions(u, c, False)
    assert sorted(R) == base
    total = np.zeros(3)
    for e, el in enumerate(f.elements):
        pass
    applied = np.zeros(3)
    for e, pcs in c.dist.items():
        for a_, b_, qa, qb in pcs:
            applied[2] += (b_ - a_) * (qa + qb) / 2
    for n, v in c.nodal.items():
        applied += np.asarray(v)[:3]
    total = sum(r[:3] for r in R.values())
    assert total == pytest.approx(-applied, rel=1e-9, abs=1e-7)             # reactions oppose the load
    # the soil takes load in proportion to how far each spring sank
    for n in base:
        assert R[n][2] == pytest.approx(-5e5 * u[6 * n + 2], rel=1e-8)
        assert R[n][3] == pytest.approx(-8e5 * u[6 * n + 3], rel=1e-8)


def test_springs_shed_base_moment_into_settlement():
    f, nid, _, c = _portal()
    u0 = f.solve([c], lateral=False)["L"]
    base = sorted(f.fixed)
    m_fixed = sum(abs(r[3]) + abs(r[4]) for r in f.reactions(u0, c, False).values())
    f.fixed.clear()
    for n in base:
        f.restrain(n, [True, True, False, False, False, True])
        f.spring(n, [0, 0, 2e5, 3e4, 3e4, 0])
    u1 = f.solve([c], lateral=False)["L"]
    m_soft = sum(abs(r[3]) + abs(r[4]) for r in f.reactions(u1, c, False).values())
    assert m_soft < 0.8 * m_fixed                                           # a base that can turn takes less moment
    assert all(u1[6 * n + 2] < 0 for n in base)                             # and the supports settle
    assert sum(f.reactions(u1, c, False)[n][2] for n in base) == pytest.approx(sum(f.reactions(u0, c, False)[n][2] for n in base), rel=1e-9)


@pytest.mark.skipif(not frame3d.rust_available(), reason="p2s_core extension not built")
def test_python_and_rust_agree_on_a_building_on_springs_and_restraints():
    out = {}
    for solver in frame3d.SOLVERS:
        f, nid, _, c = _portal()
        f.solver = solver
        for z in (3.0, 6.0):
            nodes = [n for (x, y, zz), n in nid.items() if zz == z]
            f.diaphragms.append(Diaphragm(f"L{z}", z, nodes, (4.0, 2.5), mass=50.0, inertia=50.0 * 89 / 12))
        ex = LoadCase("EX", master={0: np.array([40.0, 0, 5.0]), 1: np.array([100.0, -20.0, 10.0])})
        base = sorted(f.fixed)
        f.fixed.clear()
        for i, n in enumerate(base):
            f.restrain(n, [True, True, False, False, False, True])
            f.spring(n, [0, 0, 4e5 + 1e4 * i, 2e4 * (1 + i), 3e4, 0])
        out[solver] = (f.solve([c], lateral=False)["L"], f.solve([ex], lateral=True)["EX"],
                       f.reactions(f.solve([c], lateral=False)["L"], c, False), f.modal()[0])
    py, rs = out["python"], out["rust"]
    for a, b in ((py[0], rs[0]), (py[1], rs[1]), (py[3], rs[3])):
        assert np.abs(a - b).max() / np.abs(b).max() < 1e-10
    assert py[2].keys() == rs[2].keys()
    for n in py[2]:
        assert np.allclose(py[2][n], rs[2][n], rtol=1e-9, atol=1e-7)


def test_the_frame_file_keeps_springs_and_restraints():
    f, nid, _, c = _portal()
    base = sorted(f.fixed)
    f.fixed.clear()
    for n in base:
        f.restrain(n, [True, False, False, False, False, True])
        f.spring(n, [0, 1.5e5, 2e5, 0, 0, 0])
    g, cases = loads(dumps(f, [(c, False)]))
    assert g.restraints == f.restraints
    assert all(np.array_equal(g.springs[n], f.springs[n]) for n in base) and not g.fixed
    assert np.array_equal(g.solve([cases[0][0]], False)["L"], f.solve([c], False)["L"])


def test_a_spring_does_not_act_where_the_node_is_held():
    f = Frame(solver="python")
    a, b = f.node(0, 0, 0), f.node(0, 0, 3)
    f.add(Element(a, b, E, G, rect_section(0.3, 0.3), "column"))
    f.fixed.add(a)
    f.spring(a, [1.0] * 6)                                                  # ignored: the node is already held
    c = LoadCase("P")
    c.add_nodal(b, [0, 0, -10, 0, 0, 0])
    u = f.solve([c], False)["P"]
    assert u[6 * a + 2] == 0.0
    assert f.reacting(a) == (True,) * 6
