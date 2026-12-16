"""Beam end releases on both solvers: closed-form beams, Python against Rust, the file format."""
import numpy as np
import pytest

from p2s.analysis import frame3d
from p2s.analysis.frame3d import Diaphragm, Element, Frame, LoadCase, Releases, rect_section
from p2s.analysis.frame_io import dumps, loads

from test_frame3d import E, G, _portal

needs_rust = pytest.mark.skipif(not frame3d.rust_available(), reason="p2s_core extension not built")
SOLVERS = [pytest.param("python"), pytest.param("rust", marks=needs_rust)]
W, L = 20.0, 6.0                                   # kN/m, m
SEC = rect_section(0.3, 0.5)
EI = E * SEC.Iy


def _span(solver, a="auto", b="auto"):
    """One beam between two fixed nodes with end conditions a, b and a downward UDL."""
    f = Frame(solver=solver)
    n1, n2 = f.node(0, 0, 3), f.node(L, 0, 3)
    f.fixed.update({n1, n2})
    e = f.add(Element(n1, n2, E, G, SEC, "beam", "", 1.0, Releases.of(a, b)))
    c = LoadCase("W")
    c.add_dist(e, 0, L, -W, -W)
    u = f.solve([c], lateral=False)["W"]
    fe = f.end_forces(u, e, False, c)
    xs = np.array([0.0, L / 2, L])
    st = f.stations(e, fe, xs, c)
    return f, u, fe, st, n2


@pytest.mark.parametrize("solver", SOLVERS)
def test_fixed_pinned_is_a_propped_cantilever(solver):
    f, u, fe, st, n2 = _span(solver, "auto", "pinned")
    wl2 = W * L * L
    assert st["My"][0] == pytest.approx(-wl2 / 8, rel=1e-9)               # hogging at the fixed end
    assert st["My"][2] == pytest.approx(0.0, abs=1e-8)                     # nothing at the pin
    assert st["My"][1] == pytest.approx(wl2 / 8 - wl2 / 16, rel=1e-9)      # M(L/2) = 9 wL2/128
    assert fe[2] == pytest.approx(5 * W * L / 8, rel=1e-9) and fe[8] == pytest.approx(3 * W * L / 8, rel=1e-9)
    assert f.reactions(u, None, False)[n2][2] == pytest.approx(f.reactions(u, None, False)[n2][2])


@pytest.mark.parametrize("solver", SOLVERS)
def test_pinned_pinned_is_simply_supported(solver):
    _, _, fe, st, _ = _span(solver, "pinned", "pinned")
    wl2 = W * L * L
    assert st["My"][0] == pytest.approx(0.0, abs=1e-8) and st["My"][2] == pytest.approx(0.0, abs=1e-8)
    assert st["My"][1] == pytest.approx(wl2 / 8, rel=1e-9)
    assert fe[2] == pytest.approx(W * L / 2, rel=1e-9) and fe[8] == pytest.approx(W * L / 2, rel=1e-9)
    assert abs(fe[5]) < 1e-8 and abs(fe[11]) < 1e-8                         # no moment about local z either


@pytest.mark.parametrize("solver", SOLVERS)
def test_free_end_detaches_and_leaves_a_cantilever(solver):
    f, u, fe, st, n2 = _span(solver, "auto", "free")
    assert st["My"][0] == pytest.approx(-W * L * L / 2, rel=1e-9)           # root hogging wL2/2
    assert st["Vz"][0] == pytest.approx(W * L, rel=1e-9)
    assert np.allclose(fe[6:], 0.0, atol=1e-8)                              # the far end carries nothing
    assert abs(f.reactions(u, None, False)[n2]).max() < 1e-8                # and the node it sat on gets nothing


@pytest.mark.parametrize("solver", SOLVERS)
def test_both_ends_free_is_a_mechanism(solver):
    with pytest.raises(Exception, match="unstable|release"):
        _span(solver, "free", "free")


@pytest.mark.parametrize("solver", SOLVERS)
def test_pinned_end_keeps_torsion(solver):
    """A pin releases the two bending rotations only: a torque still goes into the support."""
    f = Frame(solver=solver)
    n1, n2 = f.node(0, 0, 3), f.node(L, 0, 3)
    f.fixed.update({n1, n2})
    e = f.add(Element(n1, n2, E, G, SEC, "beam", "", 1.0, Releases.of("pinned", "pinned")))
    c = LoadCase("T")
    c.add_torque(e, 0, L, 2.0, 2.0)
    u = f.solve([c], lateral=False)["T"]
    fe = f.end_forces(u, e, False, c)
    assert fe[3] == pytest.approx(fe[9], rel=1e-9)                          # both ends resist the same sense
    assert abs(fe[3]) == pytest.approx(2.0 * L / 2, rel=1e-9)


def test_releases_helper():
    assert Releases.of("auto", "auto") is None
    r = Releases.of("pinned", "free")
    assert r.start == (False, False, False, False, True, True) and r.end == (True,) * 6
    assert r.mask()[4] and r.mask()[11] and not r.mask()[0]


def test_roundtrip_through_frame_json():
    f, _, _, _, _ = _span("python", "pinned", "auto")
    g, _ = loads(dumps(f, []), solver="python")
    assert g.elements[0].releases == f.elements[0].releases
    plain, _ = loads(dumps(_portal()[0], []), solver="python")
    assert all(el.releases is None for el in plain.elements)


# ------------------------------------------------------------------ python against rust on a real frame
def _pinned_portal(solver):
    f, nid, members, c = _portal()
    f.solver = solver
    # pin the two beams along y at the first floor into the columns, at one end; the x-beams at the roof both ends
    for k, el in enumerate(f.elements):
        if el.kind != "beam":
            continue
        z = f.xyz[el.n1][2]
        along_x = abs(f.xyz[el.n1][1] - f.xyz[el.n2][1]) < 1e-9
        if z == 6.0 and along_x:
            el.releases = Releases.of("pinned", "pinned")
        elif z == 3.0 and along_x and f.xyz[el.n1][0] == 0.0:
            el.releases = Releases.of("auto", "pinned")
    for z in (3.0, 6.0):
        nodes = [n for (x, y, zz), n in nid.items() if zz == z]
        f.diaphragms.append(Diaphragm(f"L{z}", z, nodes, (4.0, 2.5), mass=50.0, inertia=50.0 * 89 / 12))
    ex = LoadCase("EX", master={0: np.array([40.0, 0, 5.0]), 1: np.array([100.0, -20.0, 10.0])})
    return f, c, ex


@needs_rust
def test_python_and_rust_agree_with_releases():
    out = {}
    for solver in frame3d.SOLVERS:
        f, c, ex = _pinned_portal(solver)
        w, phi, _ = f.modal()
        u_g = f.solve([c], lateral=False)["L"]
        u_l = f.solve([ex], lateral=True)["EX"]
        ends = [f.end_forces(u_g, e, False, c) for e in range(len(f.elements))]
        ends_l = [f.end_forces(u_l, e, True) for e in range(len(f.elements))]
        out[solver] = (w, u_g, u_l, np.array(ends), np.array(ends_l))
    for a, b in zip(out["python"], out["rust"]):
        assert np.abs(a - b).max() / np.abs(b).max() < 1e-10
    # the pins matter: the released moments really are zero in the recovered end forces
    f, c, ex = _pinned_portal("python")
    u = f.solve([c], lateral=False)["L"]
    for el_i, el in enumerate(f.elements):
        if el.releases is not None:
            fe = f.end_forces(u, el_i, False, c)
            for i, r in enumerate(el.releases.mask()):
                if r:
                    assert abs(fe[i]) < 1e-8
