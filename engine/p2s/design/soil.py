"""Soil data for the foundations on springs: subgrade modulus, settlement limits, and the spring stiffness of a footing.

Soil data are the weak point of any foundation design. The basis carries the geotechnical report's plate-load subgrade
modulus `ks` (kN/m3, 300 mm plate) when the user has one; when it is 0 the engine derives a value from the safe bearing
capacity and says so (a footing designed on it is marked "assumed soil data"). Every constant here is marked VERIFY.

  - IS 2950 (Part 1) Appendix B: the plate value ks1 is scaled to the width B of the foundation, for sand
    ks = ks1 ((B + 0.3) / 2B)^2 and for clay ks = ks1 (0.3 / B);
  - IS 1904:1986 Table 1: the settlement a raft may have, and its differential settlement as a fraction of the span.
"""
from __future__ import annotations

import math

import numpy as np

KS_PER_SBC = 120.0      # ks1 = 120 x SBC (Bowles: ks = 40 x FS x q_allowable, FS = 3). VERIFY; replaced by a plate-load value
MIN_WIDTH = 0.3         # m: the plate; a foundation narrower than this takes the plate value

# IS 1904:1986 Table 1 as transcribed in the plan (VERIFY against the licensed copy): rafts, by soil.
#   max      largest settlement, mm
#   diff     differential settlement between adjacent columns, as a fraction of their distance
LIMITS = {"granular": {"max": 75.0, "diff": 0.0025, "label": "sand and hard clay"},
          "cohesive": {"max": 125.0, "diff": 0.0033, "label": "plastic clay"}}


def plate_ks(basis) -> tuple[float, bool]:
    """(ks1 in kN/m3 for a 300 mm plate, assumed?). `assumed` is True when it was derived from the SBC."""
    ks = float(getattr(basis, "ks", 0.0) or 0.0)
    if ks > 0.0:
        return ks, False
    return KS_PER_SBC * float(basis.sbc), True


def ks_for(basis, B: float) -> float:
    """Subgrade modulus for a foundation of width B (m), kN/m3 (IS 2950 Appendix B)."""
    k1, _ = plate_ks(basis)
    B = max(B, MIN_WIDTH)
    if getattr(basis, "soil_kind", "granular") == "cohesive":
        return k1 * MIN_WIDTH / B
    return k1 * ((B + MIN_WIDTH) / (2.0 * B)) ** 2


def limits(basis) -> dict:
    return LIMITS["cohesive" if getattr(basis, "soil_kind", "granular") == "cohesive" else "granular"]


def pad_springs(basis, Bx: float, By: float) -> list[float]:
    """Spring stiffnesses (kN/m, kN.m/rad) at the centre of a footing Bx x By on Winkler soil: vertical k A, and the
    rotation about each horizontal axis k I (I of the contact area about that axis). The horizontal DOFs and the twist
    are not sprung: the caller holds them."""
    k = ks_for(basis, min(Bx, By))
    A = Bx * By
    return [0.0, 0.0, k * A, k * Bx * By ** 3 / 12.0, k * By * Bx ** 3 / 12.0, 0.0]


def bands(values, tol: float) -> list[list[int]]:
    """Indices of `values` grouped into lines: sorted, a new line starts where the gap exceeds `tol`."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    out: list[list[int]] = []
    for i in order:
        if out and values[i] - values[out[-1][-1]] <= tol:
            out[-1].append(i)
        else:
            out.append([i])
    return out


def lam(ks: float, Ec: float, D: float) -> float:
    """IS 2950 Appendix C: lambda = (k B / 4 E I)^(1/4) for a strip of width B; B cancels, I = B D^3 / 12.
    ks in kN/m3, Ec in kN/m2, D in m. Returns 1/m."""
    return (3.0 * ks / (Ec * D ** 3)) ** 0.25


def settle(q: float, ks: float) -> float:
    """Winkler settlement of a footing under the net pressure q (kN/m2): q / ks, in mm."""
    return 1000.0 * q / ks if ks > 0 else math.inf


CELL = 0.1              # m: the grid the contact area is cut into to find each column's patch of soil
SPRING_TOL = 0.05       # two sets of base springs agree when every vertical stiffness is within 5 %


def _inside(poly, X, Y):
    """Even-odd test of grid points against a polygon [[x, y], ...]."""
    ins = np.zeros(X.shape, bool)
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if y1 == y2:
            continue
        cross = ((y1 > Y) != (y2 > Y)) & (X < (x2 - x1) * (Y - y1) / (y2 - y1) + x1)
        ins ^= cross
    return ins


def base_springs(basis, footings, col_xy: dict) -> dict:
    """Spring stiffness under each column from the sizes of its footing: {column id: [6 values]}.

    The contact area of every outline is cut into cells and each cell goes to the nearest column of its footing; a column
    then rests on its own patch of soil: kz = ks A, and the rotations k sum(dA (y - yc)^2) and k sum(dA (x - xc)^2) about
    the column. A pad gives the usual k A, k I of the pad (and the parallel-axis term when the column is off its centre).
    This is the flexible-foundation idealisation: the patches are independent of each other, so the stiffness of a raft or
    a strip footing between its columns is not in it, and the coupling of kz with the rotations is left out."""
    out: dict = {}
    for f in footings:
        if f.get("type") == "fdn.pile.cap":        # the piles carry the load, not the soil under the cap: the base stays fixed (pile-head springs: not modelled)
            continue
        ids = [c for c in (f.get("columns") or [f["column"]]) if c in col_xy]
        if not ids:
            continue
        for poly in f.get("outlines") or []:
            xs, ys = [p[0] for p in poly], [p[1] for p in poly]
            x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
            k = ks_for(basis, min(x1 - x0, y1 - y0))
            nx, ny = max(int(math.ceil((x1 - x0) / CELL)), 4), max(int(math.ceil((y1 - y0) / CELL)), 4)
            dx, dy = (x1 - x0) / nx, (y1 - y0) / ny
            X, Y = np.meshgrid(x0 + (np.arange(nx) + 0.5) * dx, y0 + (np.arange(ny) + 0.5) * dy)
            m = _inside(poly, X, Y)
            if not m.any():
                continue
            px, py = X[m], Y[m]
            cx = np.array([col_xy[c][0] for c in ids])
            cy = np.array([col_xy[c][1] for c in ids])
            own = np.argmin((px[:, None] - cx[None, :]) ** 2 + (py[:, None] - cy[None, :]) ** 2, axis=1)
            dA = dx * dy
            for j, c in enumerate(ids):
                sel = own == j
                if not sel.any():
                    continue
                a = float(sel.sum()) * dA
                ix = float(((py[sel] - cy[j]) ** 2).sum()) * dA        # about the column's X axis (rotation rx)
                iy = float(((px[sel] - cx[j]) ** 2).sum()) * dA
                v = out.setdefault(c, np.zeros(6))
                v[2] += k * a
                v[3] += k * ix
                v[4] += k * iy
    return {c: [float(x) for x in v] for c, v in out.items()}


def springs_agree(a: dict | None, b: dict) -> bool:
    """True when every column of `b` has a vertical spring within SPRING_TOL of the one in `a`."""
    if not a or set(a) != set(b):
        return False
    return all(abs(b[c][2] - a[c][2]) <= SPRING_TOL * max(a[c][2], 1e-9) for c in b)
