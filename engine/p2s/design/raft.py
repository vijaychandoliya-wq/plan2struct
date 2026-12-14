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

Not done, and said so in the record: the flexible raft (plate on springs, where the pressure concentrates under the
columns), column base moments in the strip moments (they are in the soil pressure only), groundwater uplift
(IS 2950 cl 4.4), beam-and-slab rafts, openings, thickness zones and a non-rectangular outline.

Constants marked VERIFY are practice values to check against the licensed codes.
"""
from __future__ import annotations

import math

import numpy as np

from ..codes import is456
from . import combined as cb
from . import soil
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
    presses, for each of the four directions. Each case: column loads P, and the pressure plane (P, Mx, My)."""
    D, L, E = ld.D, ld.L, ld.E
    cases = [("1.5(DL+LL)", 1.5 * (D + L)[:, 2], 1.5 * float(np.abs((D + L)[:, 3]).sum()), 1.5 * float(np.abs((D + L)[:, 4]).sum()))]
    for dx, dy in SEIS_DIRS:
        lever = dx * (ld.x - plan.xc) + dy * (ld.y - plan.yc)
        s = np.where(lever >= 0, 1.0, -1.0)
        for nm, f, base in (("1.2(DL+LL", 1.2, D + L), ("1.5(DL", 1.5, D)):
            P = f * base[:, 2] + s * f * E[:, 2]
            bx = f * float(np.abs(base[:, 3]).sum()) + f * float(E[:, 3].sum())
            by = f * float(np.abs(base[:, 4]).sum()) + f * float(E[:, 4].sum())
            cases.append((f"{nm}{'+' if (dx, dy) in ((1, 0), (0, 1)) else '-'}E{'x' if dx else 'y'})", P, bx, by))
    out = []
    for name, P, bx, by in cases:
        mx, my = _couples(ld, plan, P, base_x=bx, base_y=by)
        out.append({"name": name, "P": P, "Mx": mx, "My": my})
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
def _punch(plan: Plan, ld: Loads, cases, grids, i: int, d_m: float):
    """(tau_v N/mm2 with the moment-transfer factor, the case name) at column i at its governing case, for depth d."""
    x, y, b, dc = ld.x[i], ld.y[i], ld.b[i], ld.d[i]
    xa, xb = max(x - b / 2 - d_m / 2, plan.x0), min(x + b / 2 + d_m / 2, plan.x1)
    ya, yb = max(y - dc / 2 - d_m / 2, plan.y0), min(y + dc / 2 + d_m / 2, plan.y1)
    clipped = [x - b / 2 - d_m / 2 < plan.x0 - 1e-9, x + b / 2 + d_m / 2 > plan.x1 + 1e-9,
               y - dc / 2 - d_m / 2 < plan.y0 - 1e-9, y + dc / 2 + d_m / 2 > plan.y1 + 1e-9]
    n_cut = sum(clipped)
    b0 = ((0 if clipped[0] else yb - ya) + (0 if clipped[1] else yb - ya) + (0 if clipped[2] else xb - xa) + (0 if clipped[3] else xb - xa))
    beta = BETA_PUNCH[0 if n_cut == 0 else 1 if n_cut == 1 else 2]
    worst, name = 0.0, ""
    for case, (xs, ys, Q) in zip(cases, grids):
        ix = int(np.clip(round((x - plan.x0) / plan.Lx * len(xs) - 0.5), 0, len(xs) - 1))
        iy = int(np.clip(round((y - plan.y0) / plan.Ly * len(ys) - 0.5), 0, len(ys) - 1))
        q = float(Q[iy, ix])
        v = case["P"][i] - q * (xb - xa) * (yb - ya)
        tau = beta * max(v, 0.0) * 1e3 / (b0 * 1e3 * d_m * 1e3) if b0 > 0 else math.inf
        if tau > worst:
            worst, name = tau, case["name"]
    return worst, name, n_cut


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

    checks = []
    # bearing
    names = ", ".join(c.id for c in cols) if n <= 8 else f"{cols[0].id} ... {cols[-1].id}"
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
    Ec = is456.ec(fck) * 1e3
    lam = soil.lam(ks, Ec, D / 1000)
    lim_sp = RIGID_LAMBDA / lam
    spacing = 0.0
    for ax, coords in (("x", ld.x), ("y", ld.y)):
        ls = sorted(set(round(float(v), 1) for v in coords))
        spacing = max([spacing] + [b - a for a, b in zip(ls, ls[1:])])
    rigid = spacing <= lim_sp
    checks.append({"ok": rigid, "warn": not rigid, "text": f"rigid method: largest column spacing {spacing:.2f} m vs 1.75/lambda = {lim_sp:.2f} m "
                   f"(lambda {lam:.3f}/m, IS 2950 App. C)" + ("" if rigid else "; the raft is flexible: pressure concentrates under the columns and the "
                                                              "rigid-method moments are not safe; check by a plate on springs (not yet available)")})
    # flexure
    for ax in ("x", "y"):
        st = steel[ax]
        d = dm[ax]
        mlim = is456.mu_lim(fck, fy, 1000.0, d) / 1e6
        okf = math.isfinite(st["bottom"]) and math.isfinite(st["top"])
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
    qu = max(float(g[2].max()) for g in grids)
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
        "detail": {"raft": {"method": "rigid", "projection": proj, "d": {"x": dx, "y": dy}, "strips": {k: strip_json(v) for k, v in strips.items()},
                            "steel": {k: {f: (None if not math.isfinite(v) else v) for f, v in vv.items()} for k, vv in steel.items()},
                            "bars": {k: {f: (list(b[:2]) if b else None) for f, b in vv.items()} for k, vv in bars.items()},
                            "settlement": {"average": s_avg, "max": s_max, "limit": lim["max"], "tilt": tilt, "limit_tilt": lim["diff"],
                                           "ks": ks, "ks_plate": k1, "assumed": assumed},
                            "rigidity": {"spacing": spacing, "limit": lim_sp, "lambda": lam, "rigid": rigid}}},
        "quantities": cb._quantities([poly], D, None),
        "reason": reason, "kind": "raft",
    }
    if not ok:
        rec["status"] = "fail"
    return rec
