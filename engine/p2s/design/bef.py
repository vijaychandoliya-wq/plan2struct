"""A beam on Winkler springs (beam on elastic foundation), for the strip footing under a column line (phase G2) and as the
1-D check of the plate of design/plate.py.

Euler-Bernoulli elements with two DOFs per node, the settlement w (down, m) and the slope theta = dw/dx, and a consistent
foundation matrix k b L / 420 [...] on each element (k kN/m3, b the width). Loads are nodal: the column forces P (down,
kN) and the couples C (kN.m) of the column base moments. The soil takes no tension: an element whose settlement is negative
loses its spring and the beam is solved again until none is left in tension.

Sign conventions are those of design/combined.py so that the two can be used in place of each other:
  M   sagging (tension at the bottom) positive;  V = dM/dx, so V is the soil force to the left less the column loads to the left
  a couple C at a column makes M jump up by C across it (as in combined._diagram)
M is the curvature of the cubic, EI w'' (linear in an element). V is not taken from the beam stiffness (that is right at the
middle of an element but steps by k b w h across a node); it is the soil force integrated from the left end less the loads, so it
closes to zero at the far end by the equilibrium of the finite element solution.

The closed forms the tests use are Hetenyi's infinite beam (w = P lam / 2kb, M = P / 4 lam, lam = (kb / 4EI)^(1/4)) and the
rigid-beam limit (EI large: the pressure is the straight line of the loads).
"""
from __future__ import annotations

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla


def mesh(L: float, points, h: float = 0.1) -> np.ndarray:
    """Node positions on [0, L]: every point asked for (column centres) and enough more that no element is longer than h."""
    pts = np.unique(np.round(np.clip(np.concatenate([[0.0, L], np.asarray(points, float)]), 0.0, L), 6))
    out = [pts[0]]
    for a, b in zip(pts[:-1], pts[1:]):
        n = max(int(np.ceil((b - a) / h - 1e-9)), 1)
        out.extend(a + (b - a) * np.arange(1, n + 1) / n)
    return np.array(out)


class BeamOnSprings:
    """One beam, stiffness EI (kN.m2) and soil stiffness kb (kN/m per m of length); build once, solve any number of cases."""

    def __init__(self, x: np.ndarray, EI: float, kb: float):
        self.x = np.asarray(x, float)
        self.EI, self.kb = float(EI), float(kb)
        self.ne = len(self.x) - 1
        self.L = np.diff(self.x)
        self.n = 2 * len(self.x)
        self._lu: dict = {}
        ke, ks = [], []
        for L in self.L:
            ke.append(EI / L ** 3 * np.array([[12, 6 * L, -12, 6 * L], [6 * L, 4 * L * L, -6 * L, 2 * L * L],
                                               [-12, -6 * L, 12, -6 * L], [6 * L, 2 * L * L, -6 * L, 4 * L * L]]))
            ks.append(kb * L / 420.0 * np.array([[156, 22 * L, 54, -13 * L], [22 * L, 4 * L * L, 13 * L, -3 * L * L],
                                                  [54, 13 * L, 156, -22 * L], [-13 * L, -3 * L * L, -22 * L, 4 * L * L]]))
        self.ke, self.ks = np.array(ke), np.array(ks)
        e = np.arange(self.ne)
        self.dofs = np.stack([2 * e, 2 * e + 1, 2 * e + 2, 2 * e + 3], axis=1)

    def _matrix(self, on: np.ndarray) -> sp.csc_matrix:
        K = self.ke + self.ks * on[:, None, None]
        rows = np.repeat(self.dofs, 4, axis=1).ravel()
        cols = np.tile(self.dofs, (1, 4)).ravel()
        return sp.coo_matrix((K.ravel(), (rows, cols)), shape=(self.n, self.n)).tocsc()

    def _factor(self, on: np.ndarray):
        key = on.tobytes()
        if key not in self._lu:
            if len(self._lu) > 8:
                self._lu.clear()
            self._lu[key] = spla.splu(self._matrix(on))
        return self._lu[key]

    def solve(self, P: np.ndarray, C: np.ndarray | None = None, tension_only: bool = True, max_iter: int = 40) -> dict:
        """P, C: force (down) and couple at every node (arrays of len(x)). Returns the DOFs u, the element spring switches
        `on`, the nodal settlement w and M and V on both sides of every node, and whether any spring was dropped."""
        F = np.zeros(self.n)
        F[0::2] = P
        if C is not None:
            F[1::2] = np.asarray(C, float)             # a couple C makes M jump up by C across the node
        on = np.ones(self.ne)
        lifted = False
        for _ in range(max_iter):
            u = self._factor(on).solve(F)
            w = u[0::2]
            bad = (0.5 * (w[:-1] + w[1:]) < -1e-12) & (on > 0)
            if not tension_only or not bad.any():
                break
            on[bad] = 0.0
            lifted = True
        return {"u": u, "on": on, **self._recover(u, on, P), "lifted": lifted}

    def _soil_integral(self, ue: np.ndarray, s, L) -> np.ndarray:
        """Integral of the settlement cubic from the left end of an element to the fraction s of it (m x m)."""
        w1, t1, w2, t2 = ue.T
        return L * ((s - s ** 3 + s ** 4 / 2) * w1 + L * (s ** 2 / 2 - 2 * s ** 3 / 3 + s ** 4 / 4) * t1
                    + (s ** 3 - s ** 4 / 2) * w2 + L * (-s ** 3 / 3 + s ** 4 / 4) * t2)

    def _recover(self, u: np.ndarray, on: np.ndarray, P: np.ndarray) -> dict:
        ue = u[self.dofs]                               # (ne, 4): w1, th1, w2, th2
        L = self.L
        w1, t1, w2, t2 = ue.T
        EI = self.EI
        curv0 = (-6 * w1 - 4 * L * t1 + 6 * w2 - 2 * L * t2) / L ** 2          # w'' at the left end
        curv1 = (6 * w1 + 2 * L * t1 - 6 * w2 + 4 * L * t2) / L ** 2           # w'' at the right end
        Ml, Mr = -EI * curv0, -EI * curv1                                       # M at the left and right ends of each element
        n = len(self.x)
        Mb, Ma = np.zeros(n), np.zeros(n)               # M before and after each node
        Mb[1:], Ma[:-1] = Mr, Ml
        Mb[0], Ma[-1] = Ml[0], Mr[-1]
        soil = self.kb * on * self._soil_integral(ue, np.ones(self.ne), L)      # soil force of each element
        cum = np.concatenate([[0.0], np.cumsum(soil)])
        Pc = np.cumsum(np.asarray(P, float))
        Vb = cum - np.concatenate([[0.0], Pc[:-1]])
        Va = cum - Pc
        return {"w": u[0::2], "Mb": Mb, "Ma": Ma, "Vb": Vb, "Va": Va, "M_ends": (Ml, Mr), "ue": ue}

    # ---------------------------------------------------------------------------------------------- fields
    def field(self, s: dict, g: np.ndarray) -> dict:
        """Settlement, M and V at the positions g: w by the cubic of the element, M linear in it, V from the soil force
        integrated along it. At a node, V_before / V_after (and M_before / M_after) are the two sides of it."""
        x, on = self.x, s["on"]
        e = np.clip(np.searchsorted(x, g, side="right") - 1, 0, self.ne - 1)      # the element to the right of g
        e_b = np.clip(np.searchsorted(x, g, side="left") - 1, 0, self.ne - 1)     # the element to the left

        def at(el):
            L = self.L[el]
            sx = (g - x[el]) / L
            ue = s["ue"][el]
            w1, t1, w2, t2 = ue.T
            N1, N2, N3, N4 = 1 - 3 * sx ** 2 + 2 * sx ** 3, L * (sx - 2 * sx ** 2 + sx ** 3), 3 * sx ** 2 - 2 * sx ** 3, L * (-sx ** 2 + sx ** 3)
            Ml, Mr = s["M_ends"]
            V = s["Va"][el] + self.kb * on[el] * self._soil_integral(ue, sx, L)
            return N1 * w1 + N2 * t1 + N3 * w2 + N4 * t2, Ml[el] + (Mr[el] - Ml[el]) * sx, V
        w, M_a, V_a = at(e)
        _, M_b, V_b = at(e_b)
        return {"w": w, "M_after": M_a, "M_before": M_b, "V_after": V_a, "V_before": V_b}
