"""Solver against closed-form results and against PyNite on a small 3D frame."""
import numpy as np
import pytest

from p2s.analysis.frame3d import Diaphragm, Element, Frame, LoadCase, rect_section

E = 25e6          # kN/m2
G = E / 2.4


def test_cantilever_tip_load():
    f = Frame()
    a, b = f.node(0, 0, 0), f.node(0, 0, 3)
    f.fixed.add(a)
    sec = rect_section(0.3, 0.5)
    f.add(Element(a, b, E, G, sec, "column"))
    c = LoadCase("P")
    c.add_nodal(b, [10, 0, 0, 0, 0, 0])
    u = f.solve([c], lateral=False)["P"]
    # column local y = global X, so bending under X load is about local z: Iz = d b^3/12
    assert u[6 * b] == pytest.approx(10 * 3 ** 3 / (3 * E * sec.Iz), rel=1e-9)


def test_fixed_beam_udl_moments():
    f = Frame()
    a, b = f.node(0, 0, 3), f.node(6, 0, 3)
    f.fixed.update({a, b})
    m = f.node(3, 0, 3)
    f.fixed.discard(m)
    e1 = f.add(Element(a, m, E, G, rect_section(0.3, 0.5), "beam"))
    e2 = f.add(Element(m, b, E, G, rect_section(0.3, 0.5), "beam"))
    c = LoadCase("W")
    c.add_dist(e1, 0, 3, -20, -20)
    c.add_dist(e2, 0, 3, -20, -20)
    u = f.solve([c], lateral=False)["W"]
    s = f.stations(e1, f.end_forces(u, e1, False, c), np.array([0.0, 3.0]), c)
    wl2 = 20 * 36
    assert s["My"][0] == pytest.approx(-wl2 / 12, rel=1e-6)    # hogging at the support
    assert s["My"][1] == pytest.approx(wl2 / 24, rel=1e-6)     # sagging at mid-span


def _portal(with_diaphragm=False):
    """2 x 1 bay, 2 storey frame with square members so local-axis conventions cannot differ."""
    f = Frame()
    xs, ys, zs = [0.0, 4.0, 8.0], [0.0, 5.0], [0.0, 3.0, 6.0]
    nid = {}
    for z in zs:
        for y in ys:
            for x in xs:
                nid[(x, y, z)] = f.node(x, y, z)
                if z == 0:
                    f.fixed.add(nid[(x, y, z)])
    col, beam = rect_section(0.4, 0.4), rect_section(0.35, 0.35)
    members = []
    for (x, y, z), n in nid.items():
        if z > 0:
            members.append(("c", f.add(Element(nid[(x, y, z - 3.0)], n, E, G, col, "column")), (x, y, z - 3.0), (x, y, z)))
    for z in zs[1:]:
        for y in ys:
            for x0, x1 in zip(xs, xs[1:]):
                members.append(("b", f.add(Element(nid[(x0, y, z)], nid[(x1, y, z)], E, G, beam, "beam")), (x0, y, z), (x1, y, z)))
        for x in xs:
            members.append(("b", f.add(Element(nid[(x, 0.0, z)], nid[(x, 5.0, z)], E, G, beam, "beam")), (x, 0.0, z), (x, 5.0, z)))
    c = LoadCase("L")
    for kind, e, p, q in members:
        if kind == "b":
            c.add_dist(e, 0, f.length(e), -15, -15)
    for z in zs[1:]:
        c.add_nodal(nid[(0.0, 0.0, z)], [30 * z / 3, 10, 0, 0, 0, 0])
    return f, nid, members, c


def test_against_pynite():
    Pynite = pytest.importorskip("Pynite")
    f, nid, members, c = _portal()
    u = f.solve([c], lateral=False)["L"]

    m = Pynite.FEModel3D()
    for (x, y, z), n in nid.items():
        m.add_node(f"N{n}", x, y, z)
        if z == 0:
            m.def_support(f"N{n}", True, True, True, True, True, True)
    m.add_material("c", E, G, 0.2, 0.0)
    for name, s in (("col", rect_section(0.4, 0.4)), ("beam", rect_section(0.35, 0.35))):
        m.add_section(name, s.A, s.Iy, s.Iz, s.J)
    for kind, e, p, q in members:
        m.add_member(f"M{e}", f"N{nid[p]}", f"N{nid[q]}", "c", "col" if kind == "c" else "beam")
        if kind == "b":
            m.add_member_dist_load(f"M{e}", "FZ", -15, -15, case="L")
    for z in (3.0, 6.0):
        m.add_node_load(f"N{nid[(0.0, 0.0, z)]}", "FX", 30 * z / 3, case="L")
        m.add_node_load(f"N{nid[(0.0, 0.0, z)]}", "FY", 10, case="L")
    m.add_load_combo("C", {"L": 1.0})
    m.analyze_linear(check_statics=False)
    for n in nid.values():
        node = m.nodes[f"N{n}"]
        for k, attr in enumerate(("DX", "DY", "DZ", "RX", "RY", "RZ")):
            ref = getattr(node, attr)["C"]
            assert u[6 * n + k] == pytest.approx(ref, abs=1e-7 + 1e-5 * abs(ref)), (n, attr)


def test_rigid_diaphragm_shares_translation_and_modal_runs():
    f, nid, members, c = _portal()
    for z in (3.0, 6.0):
        nodes = [n for (x, y, zz), n in nid.items() if zz == z]
        f.diaphragms.append(Diaphragm(f"L{z}", z, nodes, (4.0, 2.5), mass=50.0, inertia=50.0 * (8 ** 2 + 5 ** 2) / 12))
    lc = LoadCase("EX", master={1: np.array([100.0, 0, 0])})
    u = f.solve([lc], lateral=True)["EX"]
    top = [n for (x, y, z), n in nid.items() if z == 6.0]
    ux = [u[6 * n] for n in top]
    assert max(ux) - min(ux) < 1e-9 and ux[0] > 0
    w, phi, mass = f.modal()
    T = 2 * np.pi / w
    assert T[0] > T[1] > 0
