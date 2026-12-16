"""A thick plate (Reissner-Mindlin) on Winkler springs, for the flexible raft of phase G2.

A rectangular mesh of 4-node elements, three DOFs per node: the settlement w (down, m) and the rotations of the normal
bx, by (rad), so that in-plane displacements are u = z bx, v = z by with z measured down. The shear strains are
interpolated as in MITC4 (Bathe and Dvorkin), which keeps the thin plate free of shear locking. The soil is a spring at
every node, ks x the area the node owns (lumped), so the soil pressure is never negative at a node that has settled.

  w, bx, by    settlement and rotations                 kN, m, kN.m, rad throughout
  mx, my, mxy  bending and twisting moments per metre   mx > 0 is tension at the bottom (sagging)
  qx, qy       shear forces per metre

The raft is a rectangle, so every element has the same stiffness: it is built once and scattered. One factorisation
serves every load case; a case that lifts part of the plate off the soil is solved again with those springs removed
(the soil takes no tension). `wood_armer` turns (mx, my, mxy) into the design moments for bars along X and Y.

Written for this project rather than taking PyNite as a runtime dependency (PyNite is a dev oracle: tests/test_plate.py
compares against it and against closed forms).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla

KAPPA = 5.0 / 6.0           # shear correction factor of a solid rectangular section
_GP = 1.0 / math.sqrt(3.0)
_XI = np.array([-1.0, 1.0, 1.0, -1.0])
_ETA = np.array([-1.0, -1.0, 1.0, 1.0])


@dataclass
class Mesh:
    """nx x ny elements over [x0, x0 + Lx] x [y0, y0 + Ly]. Node (i, j) is number j (nx + 1) + i; three DOFs each."""
    x0: float
    y0: float
    Lx: float
    Ly: float
    nx: int
    ny: int

    @property
    def dx(self) -> float:
        return self.Lx / self.nx

    @property
    def dy(self) -> float:
        return self.Ly / self.ny

    @property
    def n_nodes(self) -> int:
        return (self.nx + 1) * (self.ny + 1)

    @property
    def xs(self) -> np.ndarray:
        return self.x0 + self.dx * np.arange(self.nx + 1)

    @property
    def ys(self) -> np.ndarray:
        return self.y0 + self.dy * np.arange(self.ny + 1)

    def node(self, i: int, j: int) -> int:
        return j * (self.nx + 1) + i

    def element_nodes(self) -> np.ndarray:
        """(n_elements, 4) node numbers, counter-clockwise from the lower left."""
        i, j = np.meshgrid(np.arange(self.nx), np.arange(self.ny))
        i, j = i.ravel(), j.ravel()
        return np.stack([self.node(i, j), self.node(i + 1, j), self.node(i + 1, j + 1), self.node(i, j + 1)], axis=1)

    def tributary(self) -> np.ndarray:
        """Area owned by each node, m2 (a quarter of every element round it)."""
        a = np.zeros((self.ny + 1, self.nx + 1))
        q = self.dx * self.dy / 4.0
        a[:-1, :-1] += q
        a[:-1, 1:] += q
        a[1:, :-1] += q
        a[1:, 1:] += q
        return a.ravel()


def _shape(xi, eta):
    N = 0.25 * (1 + _XI * xi) * (1 + _ETA * eta)
    dxi = 0.25 * _XI * (1 + _ETA * eta)
    deta = 0.25 * _ETA * (1 + _XI * xi)
    return N, dxi, deta


def _bending(xi, eta, hx, hy):
    """B of the curvatures (kx, ky, kxy), 3 x 12, DOF order per node (w, bx, by)."""
    _, dxi, deta = _shape(xi, eta)
    B = np.zeros((3, 12))
    for a in range(4):
        B[0, 3 * a + 1] = dxi[a] / hx
        B[1, 3 * a + 2] = deta[a] / hy
        B[2, 3 * a + 1] = deta[a] / hy
        B[2, 3 * a + 2] = dxi[a] / hx
    return B


def _shear(xi, eta, hx, hy):
    """B of the shear strains (gx, gy), 2 x 12, with the MITC4 tying points A(0, 1) C(0, -1) for gx and D(1, 0) B(-1, 0) for gy."""
    def gxi(x_, e_):                       # w,xi + hx bx at a tying point
        _, dxi, _ = _shape(x_, e_)
        N, _, _ = _shape(x_, e_)
        r = np.zeros(12)
        for a in range(4):
            r[3 * a] = dxi[a]
            r[3 * a + 1] = hx * N[a]
        return r

    def geta(x_, e_):
        _, _, deta = _shape(x_, e_)
        N, _, _ = _shape(x_, e_)
        r = np.zeros(12)
        for a in range(4):
            r[3 * a] = deta[a]
            r[3 * a + 2] = hy * N[a]
        return r
    gx = 0.5 * (1 + eta) * gxi(0.0, 1.0) + 0.5 * (1 - eta) * gxi(0.0, -1.0)
    gy = 0.5 * (1 + xi) * geta(1.0, 0.0) + 0.5 * (1 - xi) * geta(-1.0, 0.0)
    return np.stack([gx / hx, gy / hy])


def element_matrices(dx: float, dy: float, E: float, nu: float, t: float):
    """(Ke 12 x 12, gauss data) of one rectangular element; the data are what the recovery needs."""
    hx, hy = dx / 2.0, dy / 2.0
    D = E * t ** 3 / (12.0 * (1.0 - nu ** 2))
    Db = D * np.array([[1.0, nu, 0.0], [nu, 1.0, 0.0], [0.0, 0.0, (1.0 - nu) / 2.0]])
    G = E / (2.0 * (1.0 + nu))
    Ds = KAPPA * G * t * np.eye(2)
    K = np.zeros((12, 12))
    gps = []
    for xi in (-_GP, _GP):
        for eta in (-_GP, _GP):
            Bb, Bs = _bending(xi, eta, hx, hy), _shear(xi, eta, hx, hy)
            K += (Bb.T @ Db @ Bb + Bs.T @ Ds @ Bs) * hx * hy
            gps.append((xi, eta, Bb, Bs))
    return K, gps, Db, Ds


class Plate:
    """A plate and its soil: build once, then `solve` any number of load cases."""

    def __init__(self, mesh: Mesh, E: float, nu: float, t: float, ks: float):
        self.mesh, self.E, self.nu, self.t, self.ks = mesh, E, nu, t, ks
        self.ke, self.gps, self.Db, self.Ds = element_matrices(mesh.dx, mesh.dy, E, nu, t)
        self.en = mesh.element_nodes()
        self.dofs = (3 * self.en[:, :, None] + np.arange(3)[None, None, :]).reshape(len(self.en), 12)
        rows = np.repeat(self.dofs, 12, axis=1).ravel()
        cols = np.tile(self.dofs, (1, 12)).ravel()
        vals = np.tile(self.ke.ravel(), len(self.en))
        n = 3 * mesh.n_nodes
        self.n = n
        self.Kp = sp.coo_matrix((vals, (rows, cols)), shape=(n, n)).tocsc()
        self.trib = mesh.tributary()
        self._lu = {}

    # ------------------------------------------------------------------ solving
    def _soil(self, on: np.ndarray) -> sp.csc_matrix:
        k = np.zeros(self.n)
        k[0::3] = self.ks * self.trib * on
        return sp.diags(k, format="csc")

    def _factor(self, on: np.ndarray):
        key = on.tobytes()
        if key not in self._lu:
            if len(self._lu) > 6:
                self._lu.clear()
            self._lu[key] = spla.splu((self.Kp + self._soil(on)).tocsc())
        return self._lu[key]

    def solve(self, F: np.ndarray, tension_only: bool = True, max_iter: int = 40) -> dict:
        """F: nodal load vector (3 per node, kN and kN.m; downward force positive). Returns u, the soil pressure at the
        nodes (kN/m2, never negative when tension_only) and whether it lifted."""
        on = np.ones(self.mesh.n_nodes)
        lifted = False
        for _ in range(max_iter):
            u = self._factor(on).solve(F)
            w = u[0::3]
            bad = (w < -1e-12) & (on > 0)
            if not tension_only or not bad.any():
                break
            on[bad] = 0.0
            lifted = True
        q = self.ks * on * u[0::3]
        return {"u": u, "q": q, "on": on > 0, "lifted": lifted}

    # ------------------------------------------------------------------ recovery
    def moments(self, u: np.ndarray) -> dict:
        """Smoothed nodal moments and shears: each element's Gauss-point values are extrapolated to its corners and the
        corner values at a node averaged. Returns arrays of shape (ny + 1, nx + 1)."""
        ue = u[self.dofs]                                              # (ne, 12)
        mx = np.zeros((len(self.en), 4)); my = np.zeros_like(mx); mxy = np.zeros_like(mx)
        qx = np.zeros_like(mx); qy = np.zeros_like(mx)
        # corner values by bilinear extrapolation of the 2 x 2 Gauss values (corner xi = +-1 is +-sqrt(3) in Gauss coordinates)
        S = math.sqrt(3.0)
        gp_vals = []
        for xi, eta, Bb, Bs in self.gps:
            k = ue @ Bb.T                                              # (ne, 3)
            m = k @ self.Db.T
            g = ue @ Bs.T                                              # (ne, 2)
            q = g @ self.Ds.T
            gp_vals.append((xi, eta, m, q))
        for c, (cx, cy) in enumerate(zip(_XI, _ETA)):
            for xi, eta, m, q in gp_vals:
                w = 0.25 * (1 + cx * S * np.sign(xi)) * (1 + cy * S * np.sign(eta))
                mx[:, c] += w * m[:, 0]; my[:, c] += w * m[:, 1]; mxy[:, c] += w * m[:, 2]
                qx[:, c] += w * q[:, 0]; qy[:, c] += w * q[:, 1]
        nn = self.mesh.n_nodes
        cnt = np.bincount(self.en.ravel(), minlength=nn).astype(float)
        out = {}
        for name, a in (("mx", mx), ("my", my), ("mxy", mxy), ("qx", qx), ("qy", qy)):
            s = np.bincount(self.en.ravel(), weights=a.ravel(), minlength=nn) / cnt
            out[name] = s.reshape(self.mesh.ny + 1, self.mesh.nx + 1)
        return out

    # ------------------------------------------------------------------ loads
    def patch_load(self, F: np.ndarray, x0: float, y0: float, x1: float, y1: float, P: float, Mx: float = 0.0, My: float = 0.0):
        """Add a column's load to F: the force P (down, kN) spread uniformly over the rectangle (x0, y0)-(x1, y1), and the
        moments Mx (about the X axis) and My (about the Y axis) as a linearly varying pressure over it. The rectangle is
        cut to the cells it covers, so the loads of neighbouring columns do not overlap and the total is exact."""
        m = self.mesh
        a, b = (x1 - x0), (y1 - y0)
        area = a * b
        if area <= 0:
            return
        xc, yc = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
        # pressure p(x, y) = P/A + Mx y'/Iy' ... with Ix = a b^3 / 12 about the X axis and Iy = b a^3 / 12 about Y
        Ix, Iy = a * b ** 3 / 12.0, b * a ** 3 / 12.0
        # integrate bilinear shape functions over the patch with a fine Gauss rule per element it touches
        i0 = max(int(math.floor((x0 - m.x0) / m.dx + 1e-9)), 0)
        i1 = min(int(math.ceil((x1 - m.x0) / m.dx - 1e-9)), m.nx)
        j0 = max(int(math.floor((y0 - m.y0) / m.dy + 1e-9)), 0)
        j1 = min(int(math.ceil((y1 - m.y0) / m.dy - 1e-9)), m.ny)
        g = np.array([-0.906179845938664, -0.538469310105683, 0.0, 0.538469310105683, 0.906179845938664])
        gw = np.array([0.236926885056189, 0.478628670499366, 0.568888888888889, 0.478628670499366, 0.236926885056189])
        for j in range(j0, j1):
            for i in range(i0, i1):
                ex0, ex1 = m.x0 + i * m.dx, m.x0 + (i + 1) * m.dx
                ey0, ey1 = m.y0 + j * m.dy, m.y0 + (j + 1) * m.dy
                lx0, lx1, ly0, ly1 = max(ex0, x0), min(ex1, x1), max(ey0, y0), min(ey1, y1)
                if lx1 <= lx0 or ly1 <= ly0:
                    continue
                nodes = (m.node(i, j), m.node(i + 1, j), m.node(i + 1, j + 1), m.node(i, j + 1))
                for gx, wx in zip(g, gw):
                    x = 0.5 * (lx0 + lx1) + 0.5 * (lx1 - lx0) * gx
                    for gy, wy in zip(g, gw):
                        y = 0.5 * (ly0 + ly1) + 0.5 * (ly1 - ly0) * gy
                        p = P / area + My * (x - xc) / Iy + Mx * (y - yc) / Ix
                        dA = wx * wy * 0.25 * (lx1 - lx0) * (ly1 - ly0)
                        s, t_ = (x - ex0) / m.dx, (y - ey0) / m.dy
                        N = ((1 - s) * (1 - t_), s * (1 - t_), s * t_, (1 - s) * t_)
                        for nd, n_ in zip(nodes, N):
                            F[3 * nd] += p * n_ * dA


# ---------------------------------------------------------------------------------------------- design moments
def wood_armer(mx, my, mxy):
    """Design moments (>= 0) for bars along X and Y, bottom and top, from the moments of the plate (Wood 1968, Armer 1968).

    mx, my, mxy: moments per metre, mx > 0 tension at the bottom; arrays of any shape. Returns (bx, by, tx, ty): the moment
    per metre the bottom bars along X, the bottom bars along Y, the top bars along X and the top bars along Y must carry."""
    mx, my, a = np.asarray(mx, float), np.asarray(my, float), np.abs(np.asarray(mxy, float))

    def face(px, py):
        x, y = px + a, py + a
        low_x, low_y = x < 0, y < 0
        y2 = np.where(low_x, py + a * a / np.maximum(np.abs(px), 1e-12), y)
        x2 = np.where(low_y, px + a * a / np.maximum(np.abs(py), 1e-12), x)
        X = np.where(low_x, 0.0, np.where(low_y, x2, x))
        Y = np.where(low_y, 0.0, np.where(low_x, y2, y))
        return np.maximum(X, 0.0), np.maximum(Y, 0.0)
    bx, by = face(mx, my)
    tx, ty = face(-mx, -my)
    return bx, by, tx, ty
