"""Phase G2: the plate on Winkler springs (design/plate.py) and the beam on springs (design/bef.py).

Both are checked against closed forms: Navier's simply supported plate, Hetenyi's infinite beam on an elastic foundation (a
long strip of plate with a line load across it is that beam), the rigid-footing limit, and against their own statics (the
soil carries exactly the load, a patch load is exact, a uniform load on a plate over springs settles it uniformly)."""
import math

import numpy as np
import pytest
import scipy.sparse.linalg as spla

from p2s.design.bef import BeamOnSprings, mesh
from p2s.design.plate import Mesh, Plate, wood_armer

E_C, NU_C = 27.4e6, 0.2          # M25 concrete, kN/m2


# ------------------------------------------------------------------------------------------------ the plate
def _simply_supported(n, a=4.0, t=0.08, E=30e6, nu=0.3, q=10.0):
    m = Mesh(0, 0, a, a, n, n)
    pl = Plate(m, E, nu, t, ks=0.0)
    F = np.zeros(pl.n)
    F[0::3] = q * pl.trib
    K = pl.Kp.tolil()
    for j in range(n + 1):
        for i in range(n + 1):
            if i in (0, n) or j in (0, n):
                nd = m.node(i, j)
                K[3 * nd, 3 * nd] += 1e12                          # w held at the edges, rotations free
    u = spla.spsolve(K.tocsc(), F)
    D = E * t ** 3 / (12 * (1 - nu ** 2))
    return m, pl, u, D, q, a


def test_a_simply_supported_square_plate_matches_navier():
    m, pl, u, D, q, a = _simply_supported(16)
    c = m.node(8, 8)
    assert u[3 * c] == pytest.approx(0.00406 * q * a ** 4 / D, rel=0.02)              # centre deflection, thin plate: 0.00406 q a4 / D
    mom = pl.moments(u)
    assert mom["mx"][8, 8] == pytest.approx(0.0479 * q * a * a, rel=0.02)             # centre moment 0.0479 q a2
    assert mom["mx"][8, 8] == pytest.approx(mom["my"][8, 8], rel=1e-9)                # a square plate is symmetric
    assert abs(mom["mxy"][8, 8]) < 1e-9 * abs(mom["mx"][8, 8])                        # and has no twist at its centre


def test_the_plate_converges_as_the_mesh_is_refined():
    errs = []
    for n in (8, 16, 32):
        m, pl, u, D, q, a = _simply_supported(n)
        errs.append(abs(u[3 * m.node(n // 2, n // 2)] / (q * a ** 4 / D) - 0.00406) / 0.00406)
    assert max(errs) < 0.02 and errs[-1] < 0.015


def test_a_uniform_load_on_a_plate_over_springs_settles_it_uniformly_with_no_moment():
    m = Mesh(0, 0, 6.0, 4.0, 12, 8)
    ks, q = 8000.0, 40.0
    pl = Plate(m, E_C, NU_C, 0.5, ks)
    F = np.zeros(pl.n)
    F[0::3] = q * pl.trib
    r = pl.solve(F)
    assert np.allclose(r["u"][0::3], q / ks, rtol=1e-9) and not r["lifted"]
    mom = pl.moments(r["u"])
    assert np.abs(mom["mx"]).max() < 1e-6 * q and np.abs(mom["mxy"]).max() < 1e-6 * q


def test_a_long_strip_with_a_line_load_is_hetenyis_infinite_beam():
    """Poisson's ratio 0 and a strip 1 m wide: the plate is a beam of EI = E t3 / 12 on springs of kb = ks."""
    t, ks, P = 0.8, 8000.0, 1000.0
    nx, ny, L = 320, 4, 40.0
    m = Mesh(0, 0, L, 1.0, nx, ny)
    pl = Plate(m, 30e6, 0.0, t, ks)
    lam = (ks / (4 * 30e6 * t ** 3 / 12)) ** 0.25
    i = nx // 2
    F = np.zeros(pl.n)
    for j in range(ny + 1):
        F[3 * m.node(i, j)] += P * (0.5 if j in (0, ny) else 1.0) / ny
    r = pl.solve(F, tension_only=False)                                              # an infinite beam does lift: compare the linear solution
    w = r["u"][3 * m.node(i, ny // 2)]
    assert w == pytest.approx(P * lam / (2 * ks), rel=0.015)
    mom = pl.moments(r["u"])
    assert mom["mx"][ny // 2, i] == pytest.approx(P / (4 * lam), rel=0.04)            # the peak of a point load, on a 0.125 m mesh
    # a little way from the load the moment is smooth and matches to a percent: M = P / 4 lam exp(-lam x)(cos lam x - sin lam x)
    x = 4 * (L / nx)
    ref = P / (4 * lam) * math.exp(-lam * x) * (math.cos(lam * x) - math.sin(lam * x))
    assert mom["mx"][ny // 2, i + 4] == pytest.approx(ref, rel=0.03)
    assert (r["q"] * pl.trib).sum() == pytest.approx(P, rel=1e-6)                     # the springs carry the load


def test_a_patch_load_is_exact_in_force_and_in_moment():
    m = Mesh(0, 0, 8.0, 6.0, 20, 15)
    pl = Plate(m, E_C, NU_C, 0.6, 10000.0)
    F = np.zeros(pl.n)
    x0, y0, x1, y1 = 2.13, 1.77, 2.61, 2.37                                           # a column that falls between mesh lines
    P, Mx, My = 1200.0, 90.0, -45.0
    pl.patch_load(F, x0, y0, x1, y1, P, Mx, My)
    xs, ys = np.meshgrid(m.xs, m.ys)
    fw = F[0::3].reshape(ys.shape)
    assert fw.sum() == pytest.approx(P, rel=1e-12)
    xc, yc = (x0 + x1) / 2, (y0 + y1) / 2
    assert (fw * (ys - yc)).sum() == pytest.approx(Mx, rel=1e-9)                       # the pressure is higher at +y for a positive Mx
    assert (fw * (xs - xc)).sum() == pytest.approx(My, rel=1e-9)


def test_the_soil_carries_exactly_the_column_loads_with_and_without_lift_off():
    m = Mesh(0, 0, 12.0, 8.0, 24, 16)
    pl = Plate(m, E_C, NU_C, 0.7, 6000.0)
    F = np.zeros(pl.n)
    pl.patch_load(F, 1.0, 1.0, 1.4, 1.4, 2000.0)                                      # a heavy corner column, the rest of the raft light
    pl.patch_load(F, 10.6, 6.6, 11.0, 7.0, 200.0)
    for tension_only in (False, True):
        r = pl.solve(F, tension_only=tension_only)
        assert (r["q"] * pl.trib).sum() == pytest.approx(2200.0, rel=1e-9)
        if tension_only:
            assert (r["q"] >= 0).all()


def test_the_soil_takes_no_tension_so_a_corner_load_on_a_stiff_plate_lifts_the_far_side():
    m = Mesh(0, 0, 10.0, 4.0, 20, 8)
    pl = Plate(m, E_C, NU_C, 1.5, 3000.0)                                             # stiff plate on soft soil
    F = np.zeros(pl.n)
    pl.patch_load(F, 0.0, 1.8, 0.4, 2.2, 1500.0)                                      # at one end
    free = pl.solve(F, tension_only=False)
    cut = pl.solve(F, tension_only=True)
    assert free["u"][0::3].min() < 0 and cut["lifted"]                                # the linear solution pulls the far end up
    assert (cut["q"] >= 0).all() and (cut["q"] * pl.trib).sum() == pytest.approx(1500.0, rel=1e-7)
    assert cut["u"][0::3].max() > free["u"][0::3].max()                                # the part still in contact settles more


def test_a_symmetric_layout_gives_a_symmetric_plate():
    m = Mesh(-5.0, -3.0, 10.0, 6.0, 20, 12)
    pl = Plate(m, E_C, NU_C, 0.6, 9000.0)
    F = np.zeros(pl.n)
    for x in (-3.0, 3.0):
        for y in (-1.5, 1.5):
            pl.patch_load(F, x - 0.2, y - 0.2, x + 0.2, y + 0.2, 1000.0)
    w = pl.solve(F)["u"][0::3].reshape(m.ny + 1, m.nx + 1)
    assert np.allclose(w, w[:, ::-1], atol=1e-12) and np.allclose(w, w[::-1, :], atol=1e-12)


# ------------------------------------------------------------------------------------------------ Wood-Armer
def test_wood_armer_pure_bending_needs_steel_in_that_direction_only():
    bx, by, tx, ty = wood_armer(10.0, 0.0, 0.0)
    assert (bx, by, tx, ty) == (10.0, 0.0, 0.0, 0.0)
    bx, by, tx, ty = wood_armer(-6.0, -2.0, 0.0)
    assert (bx, by, tx, ty) == (0.0, 0.0, 6.0, 2.0)


def test_wood_armer_pure_twist_puts_the_twisting_moment_on_every_layer():
    assert wood_armer(0.0, 0.0, 5.0) == (5.0, 5.0, 5.0, 5.0)                          # |mxy| on both faces, both directions
    assert wood_armer(0.0, 0.0, -5.0) == (5.0, 5.0, 5.0, 5.0)


def test_wood_armer_with_one_layer_going_slack_gives_the_standard_reduced_values():
    bx, by, tx, ty = wood_armer(-8.0, 4.0, 3.0)
    assert bx == 0.0 and by == pytest.approx(4.0 + 9.0 / 8.0)                          # bottom: x layer slack, y takes my + mxy^2 / |mx|
    assert tx == pytest.approx(8.0 + 9.0 / 4.0) and ty == 0.0


def test_wood_armer_arrays_and_never_negative():
    rng = np.random.default_rng(3)
    mx, my, mxy = rng.normal(0, 50, (3, 40, 25))
    out = wood_armer(mx, my, mxy)
    assert all(o.shape == mx.shape and (o >= 0).all() for o in out)
    bx, by, tx, ty = out
    assert (bx + tx >= np.abs(mx) - 1e-9).all() and (by + ty >= np.abs(my) - 1e-9).all()      # the layers carry at least the bending moment


# ------------------------------------------------------------------------------------------------ the beam on springs
EI, KB = 27e6 * 0.6 ** 3 / 12, 8000.0


def test_the_beam_on_springs_matches_hetenyis_infinite_beam():
    lam = (KB / (4 * EI)) ** 0.25
    L = 40.0
    x = mesh(L, [L / 2], 0.1)
    i = int(np.argmin(abs(x - L / 2)))
    P = np.zeros(len(x))
    P[i] = 500.0
    s = BeamOnSprings(x, EI, KB).solve(P, tension_only=False)
    assert s["w"][i] == pytest.approx(500 * lam / (2 * KB), rel=1e-3)
    assert s["Mb"][i] == pytest.approx(500 / (4 * lam), rel=1e-4)
    assert s["Va"][i] - s["Vb"][i] == pytest.approx(-500.0, abs=1e-6)                 # the shear drops by the column load across it
    assert abs(s["Vb"][0]) < 1e-6 and abs(s["Va"][-1]) < 1e-6                         # a free beam ends with no shear
    assert abs(s["Mb"][0]) < 1e-2 and abs(s["Ma"][-1]) < 1e-2                         # nor moment


def test_a_couple_makes_the_moment_jump_up_across_the_column():
    x = mesh(20.0, [10.0], 0.1)
    i = int(np.argmin(abs(x - 10.0)))
    C = np.zeros(len(x))
    C[i] = 100.0
    s = BeamOnSprings(x, EI, KB).solve(np.zeros(len(x)), C, tension_only=False)
    assert s["Ma"][i] - s["Mb"][i] == pytest.approx(100.0, abs=1e-3)


def test_a_stiff_beam_gives_the_linear_pressure_of_the_loads():
    x = mesh(10.0, [2.0, 8.0], 0.1)
    P = np.zeros(len(x))
    P[np.argmin(abs(x - 2))], P[np.argmin(abs(x - 8))] = 300.0, 100.0
    k = 5000.0
    s = BeamOnSprings(x, 1e12, k).solve(P)
    q = k * s["w"]
    I = 10.0 ** 3 / 12
    M0 = 300 * (2 - 5) + 100 * (8 - 5)                                                # the couple of the loads about the centre
    assert q[0] == pytest.approx(400 / 10 + M0 * (0 - 5) / I, abs=0.15)
    assert q[-1] == pytest.approx(400 / 10 + M0 * (10 - 5) / I, abs=0.15)


def test_the_beam_soil_reaction_equals_the_loads_and_never_pulls():
    x = mesh(12.0, [1.0, 6.0, 11.0], 0.1)
    bm = BeamOnSprings(x, 1e9, 4000.0)                                                # stiff: a heavy end load tips it
    P = np.zeros(len(x))
    P[np.argmin(abs(x - 1.0))], P[np.argmin(abs(x - 6.0))], P[np.argmin(abs(x - 11.0))] = 900.0, 100.0, 50.0
    free = bm.solve(P, tension_only=False)
    cut = bm.solve(P, tension_only=True)
    assert free["w"].min() < 0 and cut["lifted"]
    q = 4000.0 * np.maximum(cut["w"], 0.0)
    h = np.diff(x)
    assert float(((q[:-1] + q[1:]) / 2 * h).sum()) == pytest.approx(1050.0, rel=0.02)         # trapezoid of the nodal pressure
    assert abs(cut["Va"][-1]) < 1e-2                                                  # and the shear closes at the free end
