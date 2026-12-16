"""Rafts: one slab under many columns, by the rigid (conventional) method of IS 2950 (Part 1):1981 cl 5.1.1.

The raft is a rectangle round the columns. Under the column loads the soil pressure is linear (a rigid raft on soil
that behaves as a Winkler bed): q = P / A + Mx y / Ix + My x / Iy about the plan centroid. The raft is then cut into
strips along X and along Y, bounded by the mid-lines between the column lines, and each strip is a free beam loaded by
its share of the soil pressure and by its columns. Because the strips do not carry exactly the soil pressure that
belongs to them, each strip is brought to equilibrium as ACI 336.2R does for the conventional rigid method: the soil
load and the column loads are both scaled to their average, and the residual moment is taken out with a linear load
that has no net force. Moment and shear diagrams follow by statics; a positive moment is tension at the bottom, which
is under the columns, and a negative one is tension at the top, between them.

Checked: bearing on the net SBC (service loads; +25 % on the effective area for seismic combinations, as the pads),
eccentricity of the resultant (cl 4.5.2, advisory), settlement against IS 1904 (Winkler, from ks of design/soil.py),
rigidity (Appendix C: column spacing < 1.75 / lambda, advisory), flexure per metre in both directions and on both faces,
one-way shear at d from the column faces, punching at each column (cl 31.6.3), minimum steel (cl 26.5.2.1).

The flexible raft (IS 2950 cl 5.2): when the column spacing is over 1.75 / lambda (or `method` is "flexible") the raft is a
Reissner-Mindlin plate on compression-only Winkler springs (design/plate.py), loaded by the columns' axial forces and base
moments over their footprints. Design moments are Wood-Armer moments averaged over a design strip (the column strip, half
the band, as ACI 318 8.4); one-way shear is the plate shear across the band at d from the column faces; punching uses the
soil pressure of the plate under each column; bearing is the plate's peak pressure; settlement and its differential come
from the plate's deflection. The rigid method runs first, and the record keeps its depth for comparison.

Not done, and said so in the record: column base moments in the rigid strip moments (they are in the soil pressure only),
groundwater uplift (IS 2950 cl 4.4), beam-and-slab rafts, openings, thickness zones and a non-rectangular outline.

Constants marked VERIFY are practice values to check against the licensed codes.
"""
from __future__ import annotations

import math

import numpy as np

from ..codes import is456
from . import combined as cb
from . import soil
from .plate import Mesh, Plate, wood_armer
from .common import BAR_AREA, ceil_to, slab_bars

SELF_WEIGHT = cb.SELF_WEIGHT        # raft and backfill, as a factor on the column loads (as the pads)
SEISMIC_INC = cb.SEISMIC_INC
MIN_PROJ = 0.30                     # m beyond the outer column faces (VERIFY: practice 0.3 to 1.0)
MAX_PROJ = 2.0                      # m; a raft that needs more is a deeper problem
D_START = 400.0                     # mm
D_MAX = 1500.0                      # mm; a thicker raft is a beam-and-slab raft or piles
D_STEP = 50.0
LINE_TOL = 1.0                      # m: columns this close across a strip direction belong to the same column line
CELL = 0.1                          # m, the pressure grid
ECC_LIMIT = 0.02                    # IS 2950 cl 4.5.2: eccentricity of the load resultant, as a fraction of the raft width (VERIFY)
BETA_PUNCH = (1.15, 1.40, 1.50)     # interior, edge, corner: EC2 6.4.3 (IS 456 has no moment-transfer factor; VERIFY)
MIN_STEEL = 0.0012                  # cl 26.5.2.1 for fy 500, per face, of b D
MASS_STEEL = 360.0                  # mm2/m on each face when D > 1000 mm (plan note on cl 34.5.2; VERIFY)
RIGID_LAMBDA = 1.75
SEIS_DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))
NU_CONCRETE = 0.2                   # Poisson's ratio of the raft (IS 456 cl 6.2.... advisory: 0.2 for flexural design)
FLEX_H = 0.4                        # m: element size of the plate model, coarsened so there are at most FLEX_NODES nodes
FLEX_NODES = 4000
STRIP_FRACTION = 0.5                # the column strip is this fraction of the band (ACI 318 8.4.1.5: 0.25 l2 each side)
FLEX_D_STEP = 100.0                 # mm: the depth search of the flexible raft goes in these steps, then tries 50 mm less


class Plan:
    """The raft outline and its section properties."""

    def __init__(self, x0, y0, x1, y1):
        self.x0, self.y0, self.x1, self.y1 = x0, y0, x1, y1
        self.Lx, self.Ly = x1 - x0, y1 - y0
        self.A = self.Lx * self.Ly
        self.xc, self.yc = (x0 + x1) / 2, (y0 + y1) / 2
        self.Ix = self.Lx * self.Ly ** 3 / 12          # about the X axis: pressure that varies with y
        self.Iy = self.Ly * self.Lx ** 3 / 12

    def poly(self):
        return cb.rect_poly(self.x0, self.y0, self.x1, self.y1)


class Loads:
    """The columns' positions and their reactions on the raft, as arrays."""

    def __init__(self, cols):
        self.cols = cols
        self.x = np.array([c.x for c in cols])
        self.y = np.array([c.y for c in cols])
        self.b = np.array([c.b for c in cols])
        self.d = np.array([c.d for c in cols])
        self.D, self.L, self.E = cb._stack(cols)        # n x 6 each; E are magnitudes


# ------------------------------------------------------------------------------------------ bearing
def _couples(ld: Loads, plan: Plan, P, extra_y=0.0, extra_x=0.0, base_x=0.0, base_y=0.0):
    """(Mx, My) about the plan centroid for column loads P: the exact moments of the loads, then the seismic couple
    and the base moments added in the direction that hurts (as the combined footings do)."""
    mx = float((P * (ld.y - plan.yc)).sum())
    my = float((P * (ld.x - plan.xc)).sum())
    return math.copysign(abs(mx) + extra_y + base_x, mx or 1.0), math.copysign(abs(my) + extra_x + base_y, my or 1.0)


def _service_cases(ld: Loads, plan: Plan):
    """DL+LL, then DL+LL and DL under the seismic overturning. The axial forces of the columns under a horizontal
    seismic action sum to zero, so only their couple about the centroid matters: sum of E |lever|."""
    D, L, E = ld.D, ld.L, ld.E
    g, d = (D + L)[:, 2], D[:, 2]
    ey = float((E[:, 2] * np.abs(ld.y - plan.yc)).sum())
    ex = float((E[:, 2] * np.abs(ld.x - plan.xc)).sum())
    bx, by = float(E[:, 3].sum()), float(E[:, 4].sum())
    out = []
    gx, gy = float(np.abs((D + L)[:, 3]).sum()), float(np.abs((D + L)[:, 4]).sum())
    mx, my = _couples(ld, plan, g, base_x=gx, base_y=gy)
    out.append({"name": "DL+LL", "P": float(g.sum()), "Mx": mx, "My": my, "inc": 1.0, "seis": False})
    for nm, base in (("DL+LL", g), ("DL", d)):
        dx_, dy_ = (float(np.abs(D[:, 3]).sum()), float(np.abs(D[:, 4]).sum())) if nm == "DL" else (gx, gy)
        mx, my = _couples(ld, plan, base, extra_y=ey, extra_x=ex, base_x=dx_ + bx, base_y=dy_ + by)
        out.append({"name": f"{nm}±E", "P": float(base.sum()), "Mx": mx, "My": my, "inc": SEISMIC_INC, "seis": True})
    return out


def _bearing(plan: Plan, cases, sbc: float):
    """Worst ratio of pressure to allowable, whether every case passes, the DL+LL result, and the seismic uplift flag."""
    worst, ok, first = 0.0, True, None
    for c in cases:
        P = SELF_WEIGHT * c["P"]
        if P <= 0:
            return math.inf, False, first
        if not c["seis"]:
            qa = P / plan.A
            qx = abs(c["Mx"]) * plan.Ly / 2 / plan.Ix
            qy = abs(c["My"]) * plan.Lx / 2 / plan.Iy
            qmax, qmin = qa + qx + qy, qa - qx - qy
            bad = qmin < 0
            first = {"q_max": qmax, "q_min": qmin, "q_avg": qa, "ex": abs(c["My"]) / P, "ey": abs(c["Mx"]) / P}
        else:
            ex, ey = abs(c["My"]) / P, abs(c["Mx"]) / P
            bad = ex > plan.Lx / 4 or ey > plan.Ly / 4
            qmax = P / ((plan.Lx - 2 * ex) * (plan.Ly - 2 * ey)) if 2 * ex < plan.Lx and 2 * ey < plan.Ly else math.inf
        ratio = qmax / (sbc * c["inc"])
        worst = max(worst, ratio)
        if ratio > 1.0 or bad:
            ok = False
    return worst, ok, first


# ------------------------------------------------------------------------------------------ factored loads and strips
def _factored(ld: Loads, plan: Plan):
    """Gravity 1.5(DL+LL), then 1.2(DL+LL) and 1.5 DL with the seismic axial forces up on the side the overturning
    presses, for each of the four directions. Each case: column loads P, the pressure plane (Mx, My) of the rigid method,
    and the columns' own base moments mx_col, my_col (magnitudes; the plate applies them in the sense of the couple)."""
    D, L, E = ld.D, ld.L, ld.E
    cases = [("1.5(DL+LL)", 1.5 * (D + L)[:, 2], 1.5 * np.abs((D + L)[:, 3]), 1.5 * np.abs((D + L)[:, 4]))]
    for dx, dy in SEIS_DIRS:
        lever = dx * (ld.x - plan.xc) + dy * (ld.y - plan.yc)
        s = np.where(lever >= 0, 1.0, -1.0)
        for nm, f, base in (("1.2(DL+LL", 1.2, D + L), ("1.5(DL", 1.5, D)):
            P = f * base[:, 2] + s * f * E[:, 2]
            mx_col, my_col = f * np.abs(base[:, 3]) + f * E[:, 3], f * np.abs(base[:, 4]) + f * E[:, 4]
            cases.append((f"{nm}{'+' if (dx, dy) in ((1, 0), (0, 1)) else '-'}E{'x' if dx else 'y'})", P, mx_col, my_col))
    out = []
    for name, P, mx_col, my_col in cases:
        mx, my = _couples(ld, plan, P, base_x=float(mx_col.sum()), base_y=float(my_col.sum()))
        out.append({"name": name, "P": P, "Mx": mx, "My": my, "mx_col": mx_col, "my_col": my_col})
    return out


def _service_columns(ld: Loads, plan: Plan):
    """The service cases with each column's load, for the plate: DL+LL, then DL+LL and DL with the seismic axial forces up on
    the side the overturning presses, for each of the four directions. Loads carry the raft and backfill weight
    (SELF_WEIGHT) as the pads do. Each: name, P, mx_col, my_col (base moment magnitudes), inc (allowable factor), seis."""
    D, L, E = ld.D, ld.L, ld.E
    g = D + L
    out = [{"name": "DL+LL", "P": SELF_WEIGHT * g[:, 2], "mx_col": np.abs(g[:, 3]), "my_col": np.abs(g[:, 4]), "inc": 1.0, "seis": False}]
    for dx, dy in SEIS_DIRS:
        lever = dx * (ld.x - plan.xc) + dy * (ld.y - plan.yc)
        sgn = np.where(lever >= 0, 1.0, -1.0)
        for nm, base in (("DL+LL", g), ("DL", D)):
            out.append({"name": f"{nm}{'+' if (dx, dy) in ((1, 0), (0, 1)) else '-'}E{'x' if dx else 'y'}",
                        "P": SELF_WEIGHT * (base[:, 2] + sgn * E[:, 2]), "mx_col": np.abs(base[:, 3]) + E[:, 3],
                        "my_col": np.abs(base[:, 4]) + E[:, 4], "inc": SEISMIC_INC, "seis": True})
    return out


def _field(plan: Plan, case):
    """The soil pressure net of the raft's own weight (kN/m2) on a grid of cells: cell centres xs, ys and Q[iy, ix].
    A plane, cut at zero where the plane goes negative (a seismic case that lifts one side), and scaled to carry the
    total column load."""
    nx, ny = max(int(round(plan.Lx / CELL)), 2), max(int(round(plan.Ly / CELL)), 2)
    xs = plan.x0 + (np.arange(nx) + 0.5) * plan.Lx / nx
    ys = plan.y0 + (np.arange(ny) + 0.5) * plan.Ly / ny
    P = float(case["P"].sum())
    cell = plan.Lx / nx * plan.Ly / ny
    # the second moments of the cells themselves, so that the plane carries the resultant exactly
    Ix = float(((ys - plan.yc) ** 2).sum() * nx * cell)
    Iy = float(((xs - plan.xc) ** 2).sum() * ny * cell)
    Q = P / plan.A + case["Mx"] * (ys[:, None] - plan.yc) / Ix + case["My"] * (xs[None, :] - plan.xc) / Iy
    Q = np.maximum(Q, 0.0)
    tot = float(Q.sum() * cell)
    if tot > 0:
        Q *= P / tot
    return xs, ys, Q


def _lines(coords, tol):
    """Column lines: groups of columns with coordinates within tol, as (mean coordinate, member indices)."""
    return [(float(np.mean([coords[i] for i in g])), g) for g in soil.bands(list(coords), tol)]


def _bounds(lines, lo, hi):
    """Strip edges: mid-way between neighbouring column lines, and the raft edges."""
    mids = [(a[0] + b[0]) / 2 for a, b in zip(lines, lines[1:])]
    edges = [lo] + [min(max(m, lo), hi) for m in mids] + [hi]
    return list(zip(edges, edges[1:]))


def _strip(plan: Plan, ld: Loads, case, grid, axis: str, lines, k: int, band) -> dict | None:
    """One strip of the raft along `axis` ('x' or 'y'): the band of the k-th column line. Returns the stations u,
    the shear V and the moment M (positive = tension at the bottom) per case, and the width."""
    xs, ys, Q = grid
    along = xs if axis == "x" else ys
    across = ys if axis == "x" else xs
    u0, u1 = (plan.x0, plan.x1) if axis == "x" else (plan.y0, plan.y1)
    lo, hi = band
    rows = (across >= lo) & (across < hi) if hi < (plan.y1 if axis == "x" else plan.x1) - 1e-9 else (across >= lo)
    B = float(hi - lo)
    if B <= 1e-9 or not rows.any():
        return None
    du = (u1 - u0) / len(along)
    dv = (plan.Ly if axis == "x" else plan.Lx) / len(across)
    w = (Q[rows, :].sum(axis=0) if axis == "x" else Q[:, rows].sum(axis=1)) * dv           # kN/m on the strip
    members = lines[k][1]
    pu = np.array([(ld.x if axis == "x" else ld.y)[i] for i in members])
    Pi = np.array([case["P"][i] for i in members])
    soil_tot, col_tot = float(w.sum() * du), float(Pi.sum())
    mean = (soil_tot + col_tot) / 2
    if soil_tot <= 1e-9 or col_tot <= 1e-9:
        return None
    w = w * mean / soil_tot
    Pi = Pi * mean / col_tot
    um = (u0 + u1) / 2
    r = float((Pi * (pu - um)).sum() - (w * (along - um)).sum() * du)                      # residual couple, kN.m
    w = w + r * (along - um) / float(((along - um) ** 2).sum() * du)
    nu = len(along)
    V = np.cumsum(w) * du - w * du / 2
    for p, f in zip(pu, Pi):
        V = V - f * (along >= p)
    M = np.cumsum(V) * du - V * du / 2
    closure = (float(w.sum() * du - Pi.sum()),
               float((Pi * (pu - um)).sum() - (w * (along - um)).sum() * du))               # force and moment left over: zero
    return {"u": along, "V": V, "M": M, "B": B, "P": Pi, "pos": pu, "cols": members, "u0": u0, "u1": u1, "nu": nu, "closure": closure,
            "soil": w}


def _strip_envelope(plan: Plan, ld: Loads, cases, grids, axis: str) -> list[dict]:
    """Over every factored case: each strip's moments, and its shear at d from each column face (as a function of d)."""
    coords = ld.y if axis == "x" else ld.x
    lines = _lines(coords, LINE_TOL)
    lo, hi = (plan.y0, plan.y1) if axis == "x" else (plan.x0, plan.x1)
    bands = _bounds(lines, lo, hi)
    out = []
    for k, band in enumerate(bands):
        rec = {"line": lines[k][0], "band": band, "width": band[1] - band[0], "columns": [ld.cols[i].id for i in lines[k][1]],
               "Mpos": 0.0, "Mneg": 0.0, "runs": []}
        for case, grid in zip(cases, grids):
            s = _strip(plan, ld, case, grid, axis, lines, k, band)
            if s is None:
                continue
            rec["Mpos"] = max(rec["Mpos"], float(s["M"].max()))
            rec["Mneg"] = min(rec["Mneg"], float(s["M"].min()))
            rec["runs"].append(s)
        out.append(rec)
    return out


def _shear_at(rec: dict, ld: Loads, axis: str, d: float) -> float:
    """Largest shear (kN) in the strip at d from the faces of its columns, over the cases."""
    worst = 0.0
    size = ld.b if axis == "x" else ld.d
    for s in rec["runs"]:
        for i, p in zip(s["cols"], s["pos"]):
            h = size[i] / 2 + d
            for at in (p - h, p + h):
                if s["u0"] <= at <= s["u1"]:
                    j = min(max(int(round((at - s["u0"]) / ((s["u1"] - s["u0"]) / s["nu"]) - 0.5)), 0), s["nu"] - 1)
                    worst = max(worst, abs(float(s["V"][j])))
    return worst


# ------------------------------------------------------------------------------------------ punching
def _punch(plan: Plan, ld: Loads, cases, grids, i: int, d_m: float, qat=None):
    """(tau_v N/mm2 with the moment-transfer factor, the case name) at column i at its governing case, for depth d.
    `qat(k, xa, xb, ya, yb)` is the mean soil pressure of case k over the critical rectangle (the plate gives one); else it is
    the pressure of the grid cell under the column."""
    x, y, b, dc = ld.x[i], ld.y[i], ld.b[i], ld.d[i]
    xa, xb = max(x - b / 2 - d_m / 2, plan.x0), min(x + b / 2 + d_m / 2, plan.x1)
    ya, yb = max(y - dc / 2 - d_m / 2, plan.y0), min(y + dc / 2 + d_m / 2, plan.y1)
    clipped = [x - b / 2 - d_m / 2 < plan.x0 - 1e-9, x + b / 2 + d_m / 2 > plan.x1 + 1e-9,
               y - dc / 2 - d_m / 2 < plan.y0 - 1e-9, y + dc / 2 + d_m / 2 > plan.y1 + 1e-9]
    n_cut = sum(clipped)
    b0 = ((0 if clipped[0] else yb - ya) + (0 if clipped[1] else yb - ya) + (0 if clipped[2] else xb - xa) + (0 if clipped[3] else xb - xa))
    beta = BETA_PUNCH[0 if n_cut == 0 else 1 if n_cut == 1 else 2]
    worst, name = 0.0, ""
    for k, case in enumerate(cases):
        if qat is not None:
            q = qat(k, xa, xb, ya, yb)
        else:
            xs, ys, Q = grids[k]
            ix = int(np.clip(round((x - plan.x0) / plan.Lx * len(xs) - 0.5), 0, len(xs) - 1))
            iy = int(np.clip(round((y - plan.y0) / plan.Ly * len(ys) - 0.5), 0, len(ys) - 1))
            q = float(Q[iy, ix])
        v = case["P"][i] - q * (xb - xa) * (yb - ya)
        tau = beta * max(v, 0.0) * 1e3 / (b0 * 1e3 * d_m * 1e3) if b0 > 0 else math.inf
        if tau > worst:
            worst, name = tau, case["name"]
    return worst, name, n_cut


# ------------------------------------------------------------------------------------------ the flexible raft
def _mesh(plan: Plan) -> Mesh:
    h = FLEX_H
    while True:
        nx, ny = max(int(math.ceil(plan.Lx / h - 1e-9)), 4), max(int(math.ceil(plan.Ly / h - 1e-9)), 4)
        if (nx + 1) * (ny + 1) <= FLEX_NODES:
            return Mesh(plan.x0, plan.y0, plan.Lx, plan.Ly, nx, ny)
        h *= 1.15


def _bilinear(F, mesh: Mesh, x, y):
    """A nodal field F (ny + 1, nx + 1) at points (x, y), clipped to the mesh."""
    fx = np.clip((np.asarray(x, float) - mesh.x0) / mesh.dx, 0, mesh.nx)
    fy = np.clip((np.asarray(y, float) - mesh.y0) / mesh.dy, 0, mesh.ny)
    i0, j0 = np.minimum(fx.astype(int), mesh.nx - 1), np.minimum(fy.astype(int), mesh.ny - 1)
    tx, ty = fx - i0, fy - j0
    return F[j0, i0] * (1 - tx) * (1 - ty) + F[j0, i0 + 1] * tx * (1 - ty) + F[j0 + 1, i0 + 1] * tx * ty + F[j0 + 1, i0] * (1 - tx) * ty


def _band_mean(F, mesh: Mesh, axis: str, lo: float, hi: float):
    """The mean of a nodal field across the band lo..hi (across a strip along `axis`): one value per node along the strip."""
    if axis == "x":
        m = max(int(math.ceil((hi - lo) / mesh.dy)) * 2, 4)
        pos = np.clip((lo + (np.arange(m) + 0.5) * (hi - lo) / m - mesh.y0) / mesh.dy, 0, mesh.ny)
        j0 = np.minimum(pos.astype(int), mesh.ny - 1)
        t = (pos - j0)[:, None]
        return (F[j0, :] * (1 - t) + F[j0 + 1, :] * t).mean(axis=0)
    m = max(int(math.ceil((hi - lo) / mesh.dx)) * 2, 4)
    pos = np.clip((lo + (np.arange(m) + 0.5) * (hi - lo) / m - mesh.x0) / mesh.dx, 0, mesh.nx)
    i0 = np.minimum(pos.astype(int), mesh.nx - 1)
    t = (pos - i0)[None, :]
    return (F[:, i0] * (1 - t) + F[:, i0 + 1] * t).mean(axis=1)


class FlexRaft:
    """The raft as a plate on Winkler springs, for one outline and one thickness: build, then `solve` any case."""

    def __init__(self, basis, ld: Loads, plan: Plan, D_mm: float):
        self.ld, self.plan, self.D = ld, plan, D_mm
        self.ks = soil.ks_for(basis, min(plan.Lx, plan.Ly))
        self.mesh = _mesh(plan)
        self.plate = Plate(self.mesh, is456.ec(basis.fck_footing) * 1e3, NU_CONCRETE, D_mm / 1000.0, self.ks)

    def solve(self, case) -> dict:
        """One case: the soil pressure q and settlement w at the nodes, as (ny + 1, nx + 1) arrays, and the plate's u."""
        ld, m = self.ld, self.mesh
        P = np.asarray(case["P"], float)
        sx = math.copysign(1.0, float((P * (ld.y - self.plan.yc)).sum()) or 1.0)
        sy = math.copysign(1.0, float((P * (ld.x - self.plan.xc)).sum()) or 1.0)
        F = np.zeros(3 * m.n_nodes)
        for i in range(len(P)):
            self.plate.patch_load(F, ld.x[i] - ld.b[i] / 2, ld.y[i] - ld.d[i] / 2, ld.x[i] + ld.b[i] / 2, ld.y[i] + ld.d[i] / 2,
                                  float(P[i]), sx * float(case["mx_col"][i]), sy * float(case["my_col"][i]))
        r = self.plate.solve(F)
        shape = (m.ny + 1, m.nx + 1)
        return {"u": r["u"], "q": r["q"].reshape(shape), "w": r["u"][0::3].reshape(shape), "lifted": bool(r["lifted"])}

    def service(self, scases, sbc: float) -> dict:
        """Bearing of every service case (the plate's peak pressure against the allowable), and the DL+LL pressures and
        settlement, with the differential settlement between adjacent columns."""
        worst, ok, first = 0.0, True, None
        for c in scases:
            r = self.solve(c)
            ratio = float(r["q"].max()) / (sbc * c["inc"])
            worst = max(worst, ratio)
            ok = ok and ratio <= 1.0 + 1e-9
            if first is None:
                first = r
                first["case"] = c
        ld, m = self.ld, self.mesh
        wc = _bilinear(first["w"], m, ld.x, ld.y)
        slope = 0.0
        for i in range(len(wc)):
            dist = np.hypot(ld.x - ld.x[i], ld.y - ld.y[i])
            dist[i] = np.inf
            near = dist <= 1.5 * dist.min()
            if near.any():
                slope = max(slope, float((np.abs(wc[near] - wc[i]) / dist[near]).max()))
        wmm = 1000.0 * first["w"]
        return {"worst": worst, "ok": ok, "q_max": float(first["q"].max()), "q_min": float(first["q"].min()),
                "w_avg": float(wmm.mean()), "w_max": float(wmm.max()), "tilt": slope, "lifted": first["lifted"]}

    def design(self, basis, fcs, cols, ax_lines) -> dict:
        """Every factored case on this thickness: the Wood-Armer design strips, the one-way shear at d from the column faces
        and the soil pressure under each column. ax_lines: {axis: [(line coordinate, member indices, (lo, hi) band)]}."""
        ld, m, plan = self.ld, self.mesh, self.plan
        cover = basis.cover_footing
        dd = {"x": (self.D - cover - 12.0) / 1000.0, "y": (self.D - cover - 24.0) / 1000.0}
        res = [self.solve(c) for c in fcs]
        mom = [self.plate.moments(r["u"]) for r in res]
        wa = [wood_armer(mm["mx"], mm["my"], mm["mxy"]) for mm in mom]           # (bx, by, tx, ty) at the nodes
        strips = {"x": [], "y": []}
        shear = {"x": (0.0, ""), "y": (0.0, "")}
        for ax in ("x", "y"):
            bi, ti = (0, 2) if ax == "x" else (1, 3)
            qk = "qx" if ax == "x" else "qy"
            size = ld.b if ax == "x" else ld.d
            pos = ld.x if ax == "x" else ld.y
            for line, members, (lo, hi) in ax_lines[ax]:
                W = hi - lo
                cs_lo, cs_hi = max(lo, line - STRIP_FRACTION * W / 2), min(hi, line + STRIP_FRACTION * W / 2)
                wcs = cs_hi - cs_lo
                bot = top = 0.0
                for w_ in wa:
                    bot = max(bot, float(_band_mean(w_[bi], m, ax, cs_lo, cs_hi).max()))
                    top = max(top, float(_band_mean(w_[ti], m, ax, cs_lo, cs_hi).max()))
                strips[ax].append({"line": line, "width": wcs, "band": [lo, hi], "columns": [ld.cols[i].id for i in members],
                                   "Mpos": bot * wcs, "Mneg": -top * wcs})
                # one-way shear across the whole band at d from each column face (the force there, per metre of band)
                for k, mm in enumerate(mom):
                    along = m.xs if ax == "x" else m.ys
                    for i in members:
                        for side in (-1.0, 1.0):
                            at = pos[i] + side * (size[i] / 2 + dd[ax])
                            if not (along[0] <= at <= along[-1]):
                                continue
                            v = abs(float(np.interp(at, along, _band_mean(mm[qk], m, ax, lo, hi))))
                            if v > shear[ax][0]:
                                shear[ax] = (v, f"{ax.upper()} strip at {line:.2f} m, {fcs[k]['name']}")
        cell = [0.25 * (r["q"][:-1, :-1] + r["q"][:-1, 1:] + r["q"][1:, :-1] + r["q"][1:, 1:]) for r in res]

        def qat(k, xa, xb, ya, yb):
            gx, gy = np.meshgrid(np.linspace(xa, xb, 5), np.linspace(ya, yb, 5))
            return float(_bilinear(res[k]["q"], m, gx, gy).mean())
        return {"strips": strips, "shear": shear, "qat": qat, "qu": max(float(r["q"].max()) for r in res),
                "lifted": sum(r["lifted"] for r in res), "cell_q": cell}


def _flexible(basis, ld: Loads, cols, plan0: Plan, outline, proj0: float, fixed_proj: bool, fixed: dict, D_ref: float,
              fcs_for, lines) -> dict:
    """The plate-on-springs design: the projection grows until the plate's peak pressure bears; the depth goes up (in
    FLEX_D_STEP, then one 50 mm step back) until flexure, shear and punching pass. Returns the pieces `design_raft` reports."""
    sbc, fck, fy, cover = basis.sbc, basis.fck_footing, basis.fy, basis.cover_footing
    tcmax = is456.tau_c_max(fck)
    fixed_D = "D" in fixed
    n = len(cols)
    proj, plan = proj0, plan0
    for _ in range(8):
        # ---- plan size with the plate (at the rigid depth)
        while True:
            fl = FlexRaft(basis, ld, plan, D_ref)
            sv = fl.service(_service_columns(ld, plan), sbc)
            if sv["ok"] or fixed_proj or proj + 0.1 > MAX_PROJ + 1e-9:
                break
            proj = round(proj + 0.1, 3)
            plan = outline(proj)
        fcs = fcs_for(plan)
        ax_lines = {ax: _axis_lines(plan, ld, ax) for ax in ("x", "y")}

        def attempt(D):
            fl = FlexRaft(basis, ld, plan, D)
            ds = fl.design(basis, fcs, cols, ax_lines)
            dx, dy = D - cover - 12.0, D - cover - 24.0
            dm = {"x": dx, "y": dy}
            bad, steel = [], {}
            for ax in ("x", "y"):
                bot = max((s_["Mpos"] / s_["width"] for s_ in ds["strips"][ax]), default=0.0)
                top = max((-s_["Mneg"] / s_["width"] for s_ in ds["strips"][ax]), default=0.0)
                ab, at = _steel(basis, bot, dm[ax], D), _steel(basis, top, dm[ax], D)
                steel[ax] = {"bottom": ab, "top": at, "Mbot": bot, "Mtop": top}
                if math.isinf(ab) or math.isinf(at):
                    bad.append(f"bending in {ax.upper()} exceeds the singly reinforced limit")
            shear = {}
            for ax in ("x", "y"):
                v, where = ds["shear"][ax]
                t = v / dm[ax]
                a = min(steel[ax]["bottom"], steel[ax]["top"])
                tc = is456.tau_c(100 * a / (1000 * dm[ax]), fck) if math.isfinite(a) else 0.0
                shear[ax] = (t, tc, where)
                if t > tc or t > tcmax:
                    bad.append(f"one-way shear in {ax.upper()}")
            dpunch = (dx + dy) / 2 / 1000
            pw = (0.0, "", "", 0, 0.0, 1.0)
            for i in range(n):
                tau, nm, cut = _punch(plan, ld, fcs, None, i, dpunch, qat=ds["qat"])
                tp = is456.punching_shear_strength(fck, ld.b[i] * 1000, ld.d[i] * 1000)
                if tau / tp > pw[0]:
                    pw = (tau / tp, cols[i].id, nm, cut, tau, tp)
            if pw[0] > 1.0:
                bad.append("punching")
            return {"D": D, "dx": dx, "dy": dy, "steel": steel, "shear": shear, "pw": pw, "bad": bad, "ds": ds, "fl": fl}

        if fixed_D:
            r = attempt(float(fixed["D"]))
        else:
            D = max(D_START, float(basis.footing_thickness_min * 1000))
            r = attempt(D)
            while r["bad"] and D + FLEX_D_STEP <= D_MAX + 1e-9:
                D += FLEX_D_STEP
                r = attempt(D)
            if not r["bad"] and D - FLEX_D_STEP / 2 >= max(D_START, float(basis.footing_thickness_min * 1000)) and D > D_START:
                lower = attempt(D - FLEX_D_STEP / 2)
                if not lower["bad"]:
                    r = lower
        # ---- bearing at the depth the design found: if the plate's peak pressure now exceeds the allowable, widen and again
        sv = r["fl"].service(_service_columns(ld, plan), sbc)
        if sv["ok"] or fixed_proj or proj + 0.1 > MAX_PROJ + 1e-9:
            break
        proj = round(proj + 0.1, 3)
        plan = outline(proj)
    return {"plan": plan, "proj": proj, "fcs": fcs, "service": sv, **r}


def _axis_lines(plan: Plan, ld: Loads, axis: str):
    """[(line coordinate, member indices, (lo, hi) band)] for the strips along `axis` (see _strip_envelope)."""
    coords = ld.y if axis == "x" else ld.x
    lines = _lines(coords, LINE_TOL)
    lo, hi = (plan.y0, plan.y1) if axis == "x" else (plan.x0, plan.x1)
    bands = _bounds(lines, lo, hi)
    return [(ln[0], ln[1], b) for ln, b in zip(lines, bands)]


# ------------------------------------------------------------------------------------------ the design
def _steel(basis, mu_per_m: float, d: float, D: float):
    """Steel per metre (mm2/m) for a moment in kN.m/m at depth d (mm), never below the minimum for the face."""
    fck, fy = basis.fck_footing, basis.fy
    amin = max(MIN_STEEL * 1000 * D, MASS_STEEL if D > 1000 else 0.0)
    if mu_per_m <= 0:
        return amin
    mu = mu_per_m * 1e6
    if mu > is456.mu_lim(fck, fy, 1000.0, d):
        return math.inf
    return max(is456.ast_singly(mu, fck, fy, 1000.0, d), amin)


def design_raft(basis, cols, fixed: dict, plot, ident: str, reason: str = "") -> dict:
    """The record of a raft under `cols` (cb.Col), or {"failed": why}. `fixed` may carry D (mm) and proj (m)."""
    if len(cols) < 2:
        return {"id": ident, "columns": [c.id for c in cols], "failed": "a raft takes two or more columns"}
    sbc, fck, fy, cover = basis.sbc, basis.fck_footing, basis.fy, basis.cover_footing
    ld = Loads(cols)
    n = len(cols)
    xmin, xmax = float((ld.x - ld.b / 2).min()), float((ld.x + ld.b / 2).max())
    ymin, ymax = float((ld.y - ld.d / 2).min()), float((ld.y + ld.d / 2).max())

    g = (ld.D + ld.L)[:, 2]
    xr, yr = float((g * ld.x).sum() / g.sum()), float((g * ld.y).sum() / g.sum())     # the DL+LL resultant

    def outline(proj):
        # centred on the load resultant (IS 2950 cl 4.5.2): the lighter side is extended to match the heavier one
        hx, hy = max(xr - xmin, xmax - xr) + proj, max(yr - ymin, ymax - yr) + proj
        x0, x1, y0, y1 = xr - hx, xr + hx, yr - hy, yr + hy
        if plot is not None:
            x0, x1, y0, y1 = max(x0, plot.x0), min(x1, plot.x1), max(y0, plot.y0), min(y1, plot.y1)
        return Plan(x0, y0, x1, y1)

    # ---- plan size: grow the projection until every service case bears
    fixed_proj = "proj" in fixed
    proj = float(fixed.get("proj", MIN_PROJ))
    while True:
        plan = outline(proj)
        scases = _service_cases(ld, plan)
        worst, ok, first = _bearing(plan, scases, sbc)
        if ok or fixed_proj or proj + 0.1 > MAX_PROJ + 1e-9:
            break
        proj = round(proj + 0.1, 3)
    clamped = plot is not None and (plan.x0 <= plot.x0 + 1e-9 or plan.x1 >= plot.x1 - 1e-9 or plan.y0 <= plot.y0 + 1e-9
                                    or plan.y1 >= plot.y1 - 1e-9)

    # ---- the factored soil pressure and the strips (they do not depend on the depth: the soil load is net of the raft)
    fcs = _factored(ld, plan)
    grids = [_field(plan, c) for c in fcs]
    strips = {ax: _strip_envelope(plan, ld, fcs, grids, ax) for ax in ("x", "y")}

    # ---- depth
    fixed_D = "D" in fixed
    D = float(fixed["D"]) if fixed_D else D_START
    D = max(D, float(basis.footing_thickness_min * 1000)) if not fixed_D else D
    tcmax = is456.tau_c_max(fck)
    while True:
        dx = D - cover - 12.0
        dy = dx - 12.0
        dm = {"x": dx, "y": dy}
        bad: list[str] = []
        steel = {}
        for ax in ("x", "y"):
            d = dm[ax]
            bot = max((s["Mpos"] / s["width"] for s in strips[ax]), default=0.0)
            top = max((-s["Mneg"] / s["width"] for s in strips[ax]), default=0.0)
            ab, at = _steel(basis, bot, d, D), _steel(basis, top, d, D)
            steel[ax] = {"bottom": ab, "top": at, "Mbot": bot, "Mtop": top}
            if math.isinf(ab) or math.isinf(at):
                bad.append(f"bending in {ax.upper()} exceeds the singly reinforced limit")
        # one-way shear
        shear = {}
        for ax in ("x", "y"):
            d = dm[ax]
            worst_t, where = 0.0, ""
            for s in strips[ax]:
                v = _shear_at(s, ld, ax, d / 1000)
                t = v * 1e3 / (s["width"] * 1000 * d)
                a = min(steel[ax]["bottom"], steel[ax]["top"])
                tc = is456.tau_c(100 * a / (1000 * d), fck) if math.isfinite(a) else 0.0
                if t / max(tc, 1e-9) > worst_t:
                    worst_t, where = t / max(tc, 1e-9), f"{ax.upper()} strip at {s['line']:.2f} m"
                    shear[ax] = (t, tc, where)
            shear.setdefault(ax, (0.0, 1.0, ""))
            if shear[ax][0] > shear[ax][1] or shear[ax][0] > tcmax:
                bad.append(f"one-way shear in {ax.upper()}")
        # punching
        dpunch = (dx + dy) / 2 / 1000
        pw = (0.0, "", "", 0)
        for i in range(n):
            tau, nm, cut = _punch(plan, ld, fcs, grids, i, dpunch)
            tp = is456.punching_shear_strength(fck, ld.b[i] * 1000, ld.d[i] * 1000)
            if tau / tp > pw[0]:
                pw = (tau / tp, cols[i].id, nm, cut, tau, tp)
        if pw[0] > 1.0:
            bad.append("punching")
        if not bad or fixed_D or D + D_STEP > D_MAX + 1e-9:
            break
        D += D_STEP

    # ---- rigid or flexible (IS 2950 cl 5.1.1, 5.2.1, App. C): the rigid method first; the plate on springs when the spacing is
    # over 1.75 / lambda or when the user asks for it
    Ec = is456.ec(fck) * 1e3
    ks = soil.ks_for(basis, min(plan.Lx, plan.Ly))
    lam = soil.lam(ks, Ec, D / 1000)
    lim_sp = RIGID_LAMBDA / lam
    spacing = 0.0
    for ax, coords in (("x", ld.x), ("y", ld.y)):
        ls = sorted(set(round(float(v), 1) for v in coords))
        spacing = max([spacing] + [b - a for a, b in zip(ls, ls[1:])])
    rigid = spacing <= lim_sp
    method = fixed.get("method", "auto")
    flex = method == "flexible" or (method == "auto" and not rigid)
    D_rigid, steel_rigid = D, steel
    fl = None
    if flex:
        fl = _flexible(basis, ld, cols, plan, outline, proj, fixed_proj, fixed, D, lambda pl: _factored(ld, pl), None)
        plan, proj, fcs = fl["plan"], fl["proj"], fl["fcs"]
        D, dx, dy, steel, shear, pw, bad = fl["D"], fl["dx"], fl["dy"], fl["steel"], fl["shear"], fl["pw"], fl["bad"]
        dm = {"x": dx, "y": dy}
        strips = fl["ds"]["strips"]
        sv = fl["service"]
        # the pressure of the rigid plane stays the figure for the resultant's eccentricity; the plate gives the rest
        worst, ok = sv["worst"], sv["ok"]
        first = dict(_bearing(plan, _service_cases(ld, plan), sbc)[2] or {}, q_max=sv["q_max"], q_min=sv["q_min"], q_avg=SELF_WEIGHT * float(g.sum()) / plan.A)
        clamped = plot is not None and (plan.x0 <= plot.x0 + 1e-9 or plan.x1 >= plot.x1 - 1e-9 or plan.y0 <= plot.y0 + 1e-9
                                        or plan.y1 >= plot.y1 - 1e-9)
        ks = soil.ks_for(basis, min(plan.Lx, plan.Ly))
        lam = soil.lam(ks, Ec, D / 1000)
        lim_sp = RIGID_LAMBDA / lam
        rigid = spacing <= lim_sp

    checks = []
    # bearing
    names = ", ".join(c.id for c in cols) if n <= 8 else f"{cols[0].id} ... {cols[-1].id}"
    if flex:
        checks.append({"ok": ok and worst <= 1.0, "text": f"max soil pressure {worst * 100:.0f} % of allowable (SBC {sbc:.0f} kN/m2; plate on Winkler springs, "
                       f"no tension in the soil, seismic +25 %; raft {plan.Lx:.2f} x {plan.Ly:.2f} m, projection {proj:.2f} m, {n} columns {names})"})
    else:
        checks.append({"ok": ok and worst <= 1.0, "text": f"max soil pressure {worst * 100:.0f} % of allowable (SBC {sbc:.0f} kN/m2; seismic +25 % on "
                       f"effective area; raft {plan.Lx:.2f} x {plan.Ly:.2f} m, projection {proj:.2f} m, {n} columns {names})"})
    # eccentricity
    ex, ey = (first["ex"], first["ey"]) if first else (0.0, 0.0)
    ecc_ok = ex <= ECC_LIMIT * plan.Lx + 1e-9 and ey <= ECC_LIMIT * plan.Ly + 1e-9
    checks.append({"ok": ecc_ok, "warn": not ecc_ok, "text": f"load resultant {ex * 1000:.0f} mm (X) and {ey * 1000:.0f} mm (Y) off the raft centroid; "
                   f"IS 2950 cl 4.5.2 asks for at most {ECC_LIMIT * 100:g} % of the width"
                   + ("" if ecc_ok else "; widen the projection on the lighter side")})
    # settlement
    Bmin = min(plan.Lx, plan.Ly)
    ks = soil.ks_for(basis, Bmin)
    k1, assumed = soil.plate_ks(basis)
    lim = soil.limits(basis)
    if flex:
        s_avg, s_max, tilt = sv["w_avg"], sv["w_max"], sv["tilt"]
        checks.append({"ok": s_max <= lim["max"], "text": f"settlement {s_avg:.0f} mm average, {s_max:.0f} mm at the worst point (plate on Winkler springs, "
                       f"ks = {ks:.0f} kN/m3 for {Bmin:.1f} m wide) vs {lim['max']:.0f} mm for {lim['label']} (IS 1904 Table 1, VERIFY)"})
        checks.append({"ok": tilt <= lim["diff"], "text": f"differential settlement {tilt * 1000:.2f} mm per m between adjacent columns (plate on springs) "
                       f"vs {lim['diff'] * 1000:.2f} mm per m (IS 1904 Table 1, VERIFY)"})
    else:
        q_net = first["q_avg"] if first else 0.0
        s_avg = soil.settle(q_net, ks)
        s_max = soil.settle(first["q_max"], ks) if first else 0.0
        tilt = 0.0
        if first:
            qx = abs(scases[0]["My"]) / plan.Iy
            qy = abs(scases[0]["Mx"]) / plan.Ix
            tilt = math.hypot(qx, qy) / ks
        checks.append({"ok": s_max <= lim["max"], "text": f"settlement {s_avg:.0f} mm average, {s_max:.0f} mm at the worst corner (Winkler, q / ks with ks = "
                       f"{ks:.0f} kN/m3 for {Bmin:.1f} m wide) vs {lim['max']:.0f} mm for {lim['label']} (IS 1904 Table 1, VERIFY)"})
        checks.append({"ok": tilt <= lim["diff"], "text": f"differential settlement {tilt * 1000:.2f} mm per m (tilt of the rigid raft) vs {lim['diff'] * 1000:.2f} "
                       "mm per m (IS 1904 Table 1, VERIFY)"})
    if assumed:
        checks.append({"ok": True, "warn": True, "text": f"assumed soil data: ks of a 300 mm plate taken as {k1:.0f} kN/m3 = {soil.KS_PER_SBC:g} x SBC; "
                       "give the plate-load value of the geotechnical report in the design basis (ks)"})
    # rigidity
    if flex:
        why = "the spacing is over the limit" if not rigid else f"the rigid criteria are met but `method` is {method}"
        checks.append({"ok": True, "text": f"flexible raft: largest column spacing {spacing:.2f} m vs 1.75/lambda = {lim_sp:.2f} m "
                       f"(lambda {lam:.3f}/m, IS 2950 App. C); {why}, so the raft is a plate on springs (IS 2950 cl 5.2); the rigid method "
                       f"gave {D_rigid:.0f} mm"})
    else:
        checks.append({"ok": rigid, "warn": not rigid, "text": f"rigid method: largest column spacing {spacing:.2f} m vs 1.75/lambda = {lim_sp:.2f} m "
                       f"(lambda {lam:.3f}/m, IS 2950 App. C)" + ("" if rigid else "; the raft is flexible: pressure concentrates under the columns and the "
                                                                  "rigid-method moments are not safe; set `method` to auto or flexible for a plate on springs")})
    # flexure
    for ax in ("x", "y"):
        st = steel[ax]
        d = dm[ax]
        mlim = is456.mu_lim(fck, fy, 1000.0, d) / 1e6
        okf = math.isfinite(st["bottom"]) and math.isfinite(st["top"])
        if flex:
            checks.append({"ok": okf, "text": f"bending along {ax.upper()} (Wood-Armer, mean over the column strip): {st['Mbot']:.0f} kN.m/m bottom, {st['Mtop']:.0f} kN.m/m top; "
                           f"limit {mlim:.0f} kN.m/m at d = {d:.0f} mm"})
        else:
            checks.append({"ok": okf, "text": f"bending along {ax.upper()}: {st['Mbot']:.0f} kN.m/m at the columns (bottom), {st['Mtop']:.0f} kN.m/m between them (top); "
                           f"limit {mlim:.0f} kN.m/m at d = {d:.0f} mm"})
    # shear and punching
    for ax in ("x", "y"):
        t, tc, where = shear[ax]
        checks.append({"ok": t <= tc and t <= tcmax, "text": f"one-way shear along {ax.upper()} {t:.2f} <= tau_c {tc:.2f} N/mm2 at d from the column face ({where or 'no strip'}; cl 40.2)"})
    checks.append({"ok": pw[0] <= 1.0, "text": f"punching at {pw[1] or cols[0].id}: tau_v {pw[4]:.2f} <= ks tau_c {pw[5]:.2f} N/mm2 (cl 31.6.3.1; "
                   f"{['interior', 'edge', 'corner', 'corner'][pw[3]]} column, factor {BETA_PUNCH[min(pw[3], 2)]:.2f} for moment transfer, EC2 6.4.3; case {pw[2]})"})
    if D > 1000:
        checks.append({"ok": True, "warn": True, "text": f"D {D:.0f} mm over 1000: side-face steel {MASS_STEEL:.0f} mm2/m is taken as the minimum on each face"})
    if bad and not fixed_D and D + D_STEP > D_MAX + 1e-9:
        checks.append({"ok": False, "text": f"not met at the largest raft depth ({D_MAX:.0f} mm): " + "; ".join(bad) + "; a beam-and-slab raft or piles are needed"})
    if clamped and not ok:
        checks.append({"ok": False, "text": "the raft cannot grow past the plot line: bearing is not met"})
    if flex:
        checks.append({"ok": True, "warn": True, "text": "column base moments are in the plate load; groundwater uplift (IS 2950 cl 4.4) and openings are "
                       "not checked; one mesh over the raft from the governing column strip (zoned steel is for the detailer)"})
    else:
        checks.append({"ok": True, "warn": True, "text": "column base moments are in the soil pressure only, not in the strip moments; groundwater uplift "
                       "(IS 2950 cl 4.4) and openings are not checked"})

    # ---- bars
    def mesh(a):
        got = slab_bars(a, 200, dias=(12, 16, 20, 25)) if math.isfinite(a) else None
        return got

    bars = {"x": {"bottom": mesh(steel["x"]["bottom"]), "top": mesh(steel["x"]["top"])},
            "y": {"bottom": mesh(steel["y"]["bottom"]), "top": mesh(steel["y"]["top"])}}
    for k in ("x", "y"):
        for f in ("bottom", "top"):
            if bars[k][f] is None and math.isfinite(steel[k][f]):
                checks.append({"ok": False, "text": f"bars for {steel[k][f]:.0f} mm2/m along {k.upper()} ({f}) do not fit at 75 mm spacing"})
    fmt = lambda b: "-" if b is None else f"{b[0]} @ {b[1]:.0f}"
    bars_x = f"{fmt(bars['x']['bottom'])} bot, {fmt(bars['x']['top'])} top"
    bars_y = f"{fmt(bars['y']['bottom'])} bot, {fmt(bars['y']['top'])} top"
    legacy = {"x": list(bars["x"]["bottom"][:2]) if bars["x"]["bottom"] else None,
              "y": list(bars["y"]["bottom"][:2]) if bars["y"]["bottom"] else None}

    status = "ok" if all(c["ok"] or c.get("warn") for c in checks) else "fail"
    poly = [[round(x, 4), round(y, 4)] for x, y in plan.poly()]
    P1 = np.array([float((c.D + c.L)[2]) for c in cols])
    Pu = max(float(c["P"].sum()) for c in fcs)
    qu = fl["ds"]["qu"] if flex else max(float(g_[2].max()) for g_ in grids)
    q_hi = first["q_max"] if first else 0.0
    q_lo = first["q_min"] if first else 0.0

    def strip_json(rows):
        return [{"line": r["line"], "width": r["width"], "columns": r["columns"], "Mpos": r["Mpos"], "Mneg": r["Mneg"]} for r in rows]

    rec = {
        "id": ident, "column": cols[0].id, "columns": [c.id for c in cols], "type": "fdn.raft.flat",
        "x": plan.xc, "y": plan.yc, "Bx": plan.Lx, "By": plan.Ly, "D": D, "P_service": float(P1.sum()), "Pu": Pu, "qu": qu,
        "ast_x": max(steel["x"]["bottom"], steel["x"]["top"]), "ast_y": max(steel["y"]["bottom"], steel["y"]["top"]),
        "bars_x": bars_x, "bars_y": bars_y, "bars": legacy, "checks": checks, "status": status, "combined_with": [],
        "uplift": False, "unsized": bool(not ok), "outlines": [poly], "strap": None,
        "pressure": {"q_max": q_hi, "q_min": q_lo, "uniform": abs(q_hi - q_lo) < 1e-6 * max(q_hi, 1.0), "combo": "DL+LL"},
        "reactions": {"columns": [{"id": c.id, "P_service": float(p)} for c, p in zip(cols, P1)], "resultant": [plan.xc + ex, plan.yc + ey]},
        "detail": {"raft": {"method": "flexible" if flex else "rigid", "projection": proj, "d": {"x": dx, "y": dy}, "strips": {k: strip_json(v) for k, v in strips.items()},
                            "steel": {k: {f: (None if not math.isfinite(v) else v) for f, v in vv.items()} for k, vv in steel.items()},
                            "bars": {k: {f: (list(b[:2]) if b else None) for f, b in vv.items()} for k, vv in bars.items()},
                            "settlement": {"average": s_avg, "max": s_max, "limit": lim["max"], "tilt": tilt, "limit_tilt": lim["diff"],
                                           "ks": ks, "ks_plate": k1, "assumed": assumed},
                            "rigidity": {"spacing": spacing, "limit": lim_sp, "lambda": lam, "rigid": rigid},
                            **({"plate": {"nodes": [fl["fl"].mesh.nx + 1, fl["fl"].mesh.ny + 1], "element": [fl["fl"].mesh.dx, fl["fl"].mesh.dy],
                                          "nu": NU_CONCRETE, "strip_fraction": STRIP_FRACTION, "lifted_cases": fl["ds"]["lifted"],
                                          "rigid_D": D_rigid}} if flex else {})}},
        "quantities": cb._quantities([poly], D, None),
        "reason": reason, "kind": "raft",
    }
    if not ok:
        rec["status"] = "fail"
    return rec
