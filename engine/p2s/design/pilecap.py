"""Pile caps under one column: 2 to 6 bored piles, IS 2911 (Part 1/Sec 2):2010 and IS 456:2000 cl 34.

The engine picks the cheapest group that passes: pile diameter, length and count are tried (cost = pile volume) and
the first that passes every check is kept. A parameter the user fixed is never changed (the group is then reported
failing if it falls short). Capacity comes from the soil layers of the design basis (design/pile.py), or from a
load-test value `pile_capacity` when the basis has one.

  loads      the footing's service and factored cases of the pads: DL+LL, and DL+LL and DL with the seismic force
             up and down (+25 % on the safe load, IS 2911 6.9 and IS 1893); the cap and its fill add 10 % of the gravity
             load. The piles are a rigid group: Ri = P / n +- Mx yi / sum yi^2 +- My xi / sum xi^2 (both signs of each
             moment, whichever hurts), the shear shared equally.
  piles      safe compression and uplift (Annex B, 6.3.2), the lateral load against the deflection of Annex C, the
             working stress (7.3.5), the shaft steel for the axial load and the moment of the lateral load, and for a
             group of friction piles in clay the block failure (6.7.3). Spacing is 3 D (6.6.2). Settlement of the pile
             group is not checked.
  cap        45-degree dispersion is not used: the reactions act at the pile centres. Bending at the column face
             (cl 34.2.3.2) and a truss-model tie force (a strut from the quarter point of the column to each pile,
             lever arm 0.9 d; ACI 318 chapter 23 and EC2 6.5 style: IS 456 has no strut-and-tie method), the larger of
             the two governing; one-way shear at d from the column face with the pile reactions interpolated across
             +- D/2 (cl 34.2.4.1, 34.2.4.2); punching at d/2 round the column with the piles inside the perimeter
             taken off (cl 31.6) and round the worst pile; bearing at the column base (cl 34.4); overhang 150 mm,
             cover 60 mm, 75 mm of pile in the cap, 300 mm of cap above the pile tops (6.12, cl 34.1.2).

Constants marked VERIFY are practice values to check against the licensed codes.
"""
from __future__ import annotations

import math

import numpy as np

from ..codes import is456
from . import combined as cb
from . import pile as pl
from .common import BAR_AREA, ceil_to

OVERHANG = 0.15           # m, the cap beyond the outer pile edge (6.12.5)
CAP_COVER = 60.0          # mm to the main bars (6.12.6)
EMBED = 75.0              # mm of pile in the cap (6.12.7)
ABOVE_PILES = 300.0       # mm of cap above the pile tops (cl 34.1.2)
D_MIN, D_STEP, D_MAX = 400.0, 50.0, 3000.0
BAR_ALLOW = 12.0          # mm from the bottom bar's face to its centre (a 25 mm bar); the second layer is 20 mm higher
LEVER = 0.9               # z / d of the truss model. VERIFY
MIN_PILES, MAX_PILES = 2, 6
MIN_STEEL = 0.0012        # of b D, as the pads
BAR_DIAS = (12, 16, 20, 25, 32)
MIN_SPACING, MAX_SPACING, PREFER_SPACING = 100.0, 200.0, 150.0   # mm between the cap's bottom bars
ATTEMPTS = 25             # candidates designed in full before the best is reported failing


# ------------------------------------------------------------------------------------------ layout
def layout(n: int, s: float, axis: str) -> np.ndarray:
    """Pile centres about the column axis (m): n in 2..6 at spacing s, the long side along `axis`."""
    r3, a = math.sqrt(3.0), s / math.sqrt(2.0)
    pts = {2: [(-s / 2, 0), (s / 2, 0)],
           3: [(-s / 2, -s / (2 * r3)), (s / 2, -s / (2 * r3)), (0, s / r3)],
           4: [(-s / 2, -s / 2), (s / 2, -s / 2), (s / 2, s / 2), (-s / 2, s / 2)],
           5: [(-a, -a), (a, -a), (a, a), (-a, a), (0, 0)],
           6: [(-s, -s / 2), (0, -s / 2), (s, -s / 2), (-s, s / 2), (0, s / 2), (s, s / 2)]}[n]
    arr = np.array(pts, float)
    return arr[:, ::-1].copy() if axis == "y" else arr


def reactions(P: float, Mx: float, My: float, xy: np.ndarray) -> np.ndarray:
    """Pile loads (kN, compression positive) for every sign of the two moments: shape (4, n). Moment about X varies
    the load along Y, about Y along X; a pair has no stiffness about its own line, which is left to the tie beams."""
    n = len(xy)
    ix, iy = float((xy[:, 0] ** 2).sum()), float((xy[:, 1] ** 2).sum())
    rows = []
    for sx in (1.0, -1.0):
        for sy in (1.0, -1.0):
            r = np.full(n, P / n)
            if iy > 1e-9:
                r = r + sy * abs(Mx) * xy[:, 1] / iy
            if ix > 1e-9:
                r = r + sx * abs(My) * xy[:, 0] / ix
            rows.append(r)
    return np.array(rows)


# ------------------------------------------------------------------------------------------ load cases
def _hyp(base, e, s=1.0):
    return math.hypot(abs(float(base[0])) + s * float(e[0]), abs(float(base[1])) + s * float(e[1]))


def cases(basis, col) -> tuple[list, list]:
    """Service and factored cases of one column: P (column load), W (cap and fill), Mx, My, H, and the service increase."""
    D, L, E = (np.asarray(v, float) for v in (col.D, col.L, np.abs(col.E)))
    g = D + L
    W = (cb.SELF_WEIGHT - 1.0) * float(g[2])
    inc = 1.0 + float(basis.sbc_seismic_increase)
    svc = [{"name": "DL+LL", "P": float(g[2]), "W": W, "Mx": abs(float(g[3])), "My": abs(float(g[4])), "H": math.hypot(g[0], g[1]),
            "inc": 1.0}]
    fac = [{"name": "1.5(DL+LL)", "P": 1.5 * float(g[2]), "W": 1.5 * W, "Mx": 1.5 * abs(float(g[3])), "My": 1.5 * abs(float(g[4])),
            "H": 1.5 * math.hypot(g[0], g[1])}]
    for s, sg in ((1.0, "+"), (-1.0, "-")):
        for nm, base in (("DL+LL", g), ("DL", D)):
            svc.append({"name": f"{nm}{sg}E", "P": float(base[2]) + s * float(E[2]), "W": W, "Mx": abs(float(base[3])) + float(E[3]),
                        "My": abs(float(base[4])) + float(E[4]), "H": _hyp(base, E), "inc": inc})
        for nm, fg, base in (("1.2(DL+LL", 1.2, g), ("1.5(DL", 1.5, D)):
            fac.append({"name": f"{nm}{sg}E)", "P": fg * float(base[2]) + s * fg * float(E[2]), "W": fg * W,
                        "Mx": fg * abs(float(base[3])) + fg * float(E[3]), "My": fg * abs(float(base[4])) + fg * float(E[4]),
                        "H": fg * _hyp(base, E)})
    return svc, fac


# ------------------------------------------------------------------------------------------ the group
class Group:
    """One candidate: pile diameter (mm), length (m), count; its layout, capacity and lateral stiffness."""

    def __init__(self, ctx: dict, Dp: float, L: float, n: int):
        self.ctx, self.Dp, self.L, self.n = ctx, float(Dp), float(L), int(n)
        Dm = self.Dp / 1000.0
        self.spacing = ceil_to(pl.SPACING_FACTOR * Dm, 0.05)
        svc = ctx["svc"]
        self.axis = "x" if max(c["My"] for c in svc) >= max(c["Mx"] for c in svc) else "y"
        self.xy = layout(self.n, self.spacing, self.axis)
        self.cap = ctx["capacity"](self.Dp, self.L)
        self.head = "fixed" if self.n >= 3 else "free"
        self.lat = ctx["lateral"](self.Dp, self.L, self.head)
        hx, hy = float(np.abs(self.xy[:, 0]).max()), float(np.abs(self.xy[:, 1]).max())
        col = ctx["col"]
        self.Bx = max(ceil_to(2 * (hx + Dm / 2 + OVERHANG), 0.05), ceil_to(col.b + 2 * OVERHANG, 0.05))
        self.By = max(ceil_to(2 * (hy + Dm / 2 + OVERHANG), 0.05), ceil_to(col.d + 2 * OVERHANG, 0.05))

    @property
    def area(self) -> float:
        return math.pi * (self.Dp / 1000.0) ** 2 / 4.0

    def service(self) -> dict:
        """Worst utilisation of the piles over the service cases, with the loads behind it."""
        ctx, cap, lat = self.ctx, self.cap, self.lat
        out = {"comp": 0.0, "tens": 0.0, "lat": 0.0, "stress": 0.0, "Rmax": -math.inf, "Rmin": math.inf, "comp_case": "", "tens_case": "",
               "stress_limit": 0.25 * ctx["fck_p"] * 1e3 * self.area}
        rx = ctx["_rx"].get((self.Dp, self.n))
        if rx is None:
            rx = ctx["_rx"][(self.Dp, self.n)] = [(float((R := reactions(c["P"] + c["W"], c["Mx"], c["My"], self.xy)).max()), float(R.min()))
                                                  for c in ctx["svc"]]
        for c, (rmax, rmin) in zip(ctx["svc"], rx):
            u = rmax / (cap["Qsafe"] * c["inc"]) if cap["Qsafe"] > 0 else math.inf
            if u > out["comp"]:
                out["comp"], out["comp_case"] = u, c["name"]
            if rmax > out["Rmax"]:
                out["Rmax"] = rmax
            if rmin < out["Rmin"]:
                out["Rmin"] = rmin
            if rmin < 0:
                t = -rmin / (cap["Tsafe"] * c["inc"]) if cap["Tsafe"] > 0 else math.inf
                if t > out["tens"]:
                    out["tens"], out["tens_case"] = t, c["name"]
            out["stress"] = max(out["stress"], rmax / (out["stress_limit"] * c["inc"]))
            if lat is not None and lat.get("ok"):
                out["lat"] = max(out["lat"], (c["H"] / self.n) / (lat["H_allow"] * c["inc"]))
        out["worst"] = max(out["comp"], out["tens"], out["lat"], out["stress"])
        return out


# ------------------------------------------------------------------------------------------ the cap
def _share(x_pile: float, x_sec: float, Dp: float) -> float:
    """Part of a pile's reaction that acts on a section (cl 34.2.4.2): all of it when the centre is Dp / 2 or more
    beyond the section, none when Dp / 2 or more inside, a straight line between. Both distances run outward."""
    return min(max(0.5 + (x_pile - x_sec) / Dp, 0.0), 1.0)


def _bars(ast: float, width_mm: float):
    """(dia, n, spacing mm) for ast mm2 across width_mm of cap: the smallest bar that fits at 150 to 200 mm; failing
    that, the smallest that fits at 100 mm (spacing at least dia + 30). None when no bar fits."""
    avail = width_mm - 2 * CAP_COVER
    for floor in (PREFER_SPACING, MIN_SPACING):
        for dia in BAR_DIAS:
            n = max(math.ceil(ast / BAR_AREA[dia] - 1e-9), math.ceil(avail / MAX_SPACING) + 1, 2)
            sp = avail / (n - 1)
            if sp >= max(floor, dia + 30):
                return dia, n, sp
    return None


def _ring_cross(px: float, py: float, rho: float, hx: float, hy: float) -> float:
    """Length of the circle of radius rho about (px, py) that lies inside the cap |x| <= hx, |y| <= hy."""
    th = np.linspace(0.0, 2 * math.pi, 720, endpoint=False)
    x, y = px + rho * np.cos(th), py + rho * np.sin(th)
    return float(((np.abs(x) <= hx + 1e-9) & (np.abs(y) <= hy + 1e-9)).mean()) * 2 * math.pi * rho


def design_cap(basis, col, grp: Group, fcs: list, fixed_D: float | None) -> dict:
    """Depth, steel and checks of the cap on this group. Returns the numbers and the check rows."""
    fck, fy = float(basis.fck_footing), float(basis.fy)
    xy, Dm = grp.xy, grp.Dp / 1000.0
    hxc, hyc = col.b / 2, col.d / 2
    # column-only factored reactions, every sign: (case, row, pile)
    rows = [(c, reactions(c["P"], c["Mx"], c["My"], xy)) for c in fcs]
    Pu = max(c["P"] for c in fcs)
    D = fixed_D or max(D_MIN, ceil_to(basis.footing_thickness_min * 1000, D_STEP))
    out = None
    while True:
        d1 = D - CAP_COVER - BAR_ALLOW                     # the lower layer (the larger moment)
        d2 = d1 - 20.0
        # bending and ties about each axis: the layer with the larger moment is the lower one
        res = {}
        for ax, (h, ix, hnode) in {"x": (hxc, 0, hxc / 2), "y": (hyc, 1, hyc / 2)}.items():
            M = T = 0.0
            for c, R in rows:
                for r in R:
                    for sg in (1.0, -1.0):
                        pos = sg * xy[:, ix]
                        beyond = pos > h
                        M = max(M, float((r[beyond] * (pos[beyond] - h)).sum()))
                        tied = pos > hnode
                        T = max(T, float((r[tied] * (pos[tied] - hnode)).sum()))
            res[ax] = {"M": M, "T": T}
        low = "x" if res["x"]["M"] + res["x"]["T"] >= res["y"]["M"] + res["y"]["T"] else "y"
        dd = {low: d1, ("y" if low == "x" else "x"): d2}
        width = {"x": grp.By * 1000.0, "y": grp.Bx * 1000.0}          # the bars along X run across the cap's width in Y
        steel, mlim_ok = {}, True
        for ax in ("x", "y"):
            d, b = dd[ax], width[ax]
            Mu = res[ax]["M"] * 1e6
            mlim_ok = mlim_ok and Mu <= is456.mu_lim(fck, fy, b, d)
            a_bend = is456.ast_singly(Mu, fck, fy, b, d) if Mu <= is456.mu_lim(fck, fy, b, d) else math.inf
            Tf = res[ax]["T"] / (LEVER * d / 1000.0)                      # kN: the sum of R (x - quarter point) over the lever arm
            a_tie = Tf * 1e3 / (0.87 * fy)
            a_min = MIN_STEEL * b * D
            steel[ax] = {"d": d, "b": b, "Mu": res[ax]["M"], "T": Tf, "a_bend": a_bend, "a_tie": a_tie, "a_min": a_min,
                         "ast": max(a_bend, a_tie, a_min), "governs": ("bending" if a_bend >= max(a_tie, a_min) else ("truss tie" if a_tie >= a_min else "minimum steel"))}
        bars = {ax: (_bars(steel[ax]["ast"], width[ax]) if math.isfinite(steel[ax]["ast"]) else None) for ax in steel}
        # one-way shear at d from the column face, across the full width
        shear = {}
        for ax, (h, ix) in {"x": (hxc, 0), "y": (hyc, 1)}.items():
            d = dd[ax]
            xs = h + d / 1000.0
            V = 0.0
            for c, R in rows:
                for r in R:
                    for sg in (1.0, -1.0):
                        pos = sg * xy[:, ix]
                        V = max(V, float(sum(r[i] * _share(pos[i], xs, Dm) for i in range(len(pos)))))
            b = width[ax]
            tv = V * 1e3 / (b * d)
            pt = 100 * steel[ax]["ast"] / (b * d) if math.isfinite(steel[ax]["ast"]) else 3.0
            shear[ax] = {"V": V, "tau": tv, "tau_c": is456.tau_c(pt, fck), "pt": pt}
        tau_max = is456.tau_c_max(fck)
        # punching round the column at d/2, the piles inside taken off
        dm = (d1 + d2) / 2 / 1000.0
        b0 = 2 * ((col.b + dm) + (col.d + dm)) * 1e3
        hx_p, hy_p = hxc + dm / 2, hyc + dm / 2
        Vp = 0.0
        for c, R in rows:
            for r in R:
                inside = sum(r[i] * _share(hx_p, abs(xy[i, 0]), Dm) * _share(hy_p, abs(xy[i, 1]), Dm) for i in range(len(r)))
                Vp = max(Vp, c["P"] - float(inside))
        tp = Vp * 1e3 / (b0 * dm * 1e3)
        tpc = is456.punching_shear_strength(fck, col.b * 1e3, col.d * 1e3)
        # punching round the worst pile at d/2 from its edge, the cap edge cutting the perimeter
        Rw = max(float(r.max()) for _, R in rows for r in R)
        iw = max(range(len(xy)), key=lambda i: max(float(r[i]) for _, R in rows for r in R))
        rho = Dm / 2 + dm / 2
        pw = _ring_cross(xy[iw, 0], xy[iw, 1], rho, grp.Bx / 2, grp.By / 2) * 1e3
        tpile = Rw * 1e3 / (pw * dm * 1e3) if pw > 1e-6 else math.inf
        tpile_c = is456.punching_shear_strength(fck, grp.Dp, grp.Dp)
        hard = (mlim_ok and all(bars[a] for a in bars) and all(s["tau"] <= s["tau_c"] and s["tau"] <= tau_max for s in shear.values())
                and tp <= tpc and tpile <= tpile_c)
        out = {"D": D, "d1": d1, "d2": d2, "low": low, "steel": steel, "bars": bars, "shear": shear, "tau_max": tau_max,
               "punch": {"tau": tp, "tau_c": tpc, "Vp": Vp, "b0": b0}, "pile_punch": {"tau": tpile, "tau_c": tpile_c, "R": Rw, "b0": pw},
               "mlim_ok": mlim_ok, "Pu": Pu}
        if hard or fixed_D or D >= D_MAX:
            out["hard"] = hard
            return out
        D += D_STEP


# ------------------------------------------------------------------------------------------ design
def _context(basis, col, fixed: dict):
    """The data every candidate shares, or (None, why)."""
    ptype = str(fixed.get("pile", "bored"))
    if ptype != "bored":
        return None, f"only bored cast in-situ piles are designed (IS 2911 Part 1/Sec 2); {ptype} piles are planned"
    try:
        layers = pl.parse_layers(getattr(basis, "pile_layers", None))
    except ValueError as exc:
        return None, str(exc)
    Qtest = float(getattr(basis, "pile_capacity", 0.0) or 0.0)
    if not layers and Qtest <= 0:
        return None, "the design basis has no pile data: give pile_layers (the soil profile) or pile_capacity (the safe load of a tested pile)"
    profile = pl.Profile(layers) if layers else None
    fck_p = pl.fck_pile(basis)
    svc, fac = cases(basis, col)

    memo: dict = {}

    def capacity(Dp, L):
        key = (Dp, L)
        if key not in memo:
            memo[key] = _capacity(Dp, L)
        return memo[key]

    def _capacity(Dp, L):
        if profile is not None:
            c = pl.static_capacity(profile, Dp / 1000.0, L)
        else:
            Ap = math.pi * (Dp / 1000.0) ** 2 / 4
            c = {"Qb": 0.0, "Qs": 0.0, "Qu": 0.0, "Qsafe": 0.0, "Tsafe": 0.0, "W": pl.W_PILE * Ap * L, "friction_share": 0.0,
                 "tip_ok": True, "tip_why": "", "tip_basis": "", "slices": [], "fos": pl.FOS_STATIC}
        if Qtest > 0:
            c = {**c, "Qsafe": Qtest, "Qu": Qtest * pl.FOS_STATIC, "tested": True}
        return c

    lat_memo: dict = {}

    def lateral(Dp, L, head):
        key = (Dp, L, head)
        if key not in lat_memo:
            lat_memo[key] = pl.lateral(profile, Dp / 1000.0, L, fck_p, head) if profile is not None else None
        return lat_memo[key]

    return {"col": col, "svc": svc, "fac": fac, "profile": profile, "layers": layers, "Qtest": Qtest, "fck_p": fck_p,
            "capacity": capacity, "lateral": lateral, "fixed": fixed, "_rx": {}}, ""


def _candidates(ctx, basis):
    fixed = ctx["fixed"]
    Dps = [float(fixed["Dp"])] if "Dp" in fixed else ([450.0] if ctx["profile"] is None else list(map(float, pl.DIAMETERS)))
    if "L" in fixed:
        Ls = [float(fixed["L"])]
    elif ctx["profile"] is None:
        return None, "the pile length L is needed with a load-tested capacity: set L on the footing"
    else:
        Ls = list(np.arange(pl.L_MIN, pl.L_MAX + 1e-9, pl.L_STEP))
    ns = [int(fixed["n"])] if "n" in fixed else list(range(MIN_PILES, MAX_PILES + 1))
    return (Dps, Ls, ns), ""


def design_pile_cap(basis, col, fixed: dict, plot, ident: str, reason: str = "") -> dict:
    """The pile cap under one column, or {"failed": why} when no group can be designed."""
    fixed = dict(fixed or {})
    ctx, why = _context(basis, col, fixed)
    if ctx is None:
        return {"id": ident, "columns": [col.id], "failed": why}
    cand, why = _candidates(ctx, basis)
    if cand is None:
        return {"id": ident, "columns": [col.id], "failed": why}
    Dps, Ls, ns = cand
    scored = []
    for Dp in Dps:
        for n in ns:
            for L in Ls:
                g = Group(ctx, Dp, L, n)
                s = g.service()
                tip = g.cap["tip_ok"]
                lat_ok = g.lat is None or g.lat.get("ok", True)
                scored.append((s["worst"], g.n * g.area * g.L, g, s, tip and lat_ok))
    feasible = sorted([t for t in scored if t[0] <= 1.0 + 1e-9 and t[4]], key=lambda t: (t[1], t[2].n, t[2].Dp, t[2].L))
    pool = feasible[:ATTEMPTS] or sorted(scored, key=lambda t: t[0])[:1]
    best_fail = None
    for _, _, g, s, _ in pool:
        rec = _record(basis, ctx, g, s, fixed, ident, reason, plot)
        if rec["status"] == "ok":
            return rec
        best_fail = best_fail or rec
    return best_fail


def _record(basis, ctx, g: Group, s: dict, fixed: dict, ident: str, reason: str, plot) -> dict:
    col = ctx["col"]
    fck, fy, fck_p = float(basis.fck_footing), float(basis.fy), ctx["fck_p"]
    cap, lat, xy = g.cap, g.lat, g.xy
    Dm = g.Dp / 1000.0
    cp = design_cap(basis, col, g, ctx["fac"], float(fixed["D"]) if "D" in fixed else None)
    checks: list[dict] = []
    n = g.n
    layers_txt = "load test" if cap.get("tested") else "static formula"
    # ---- piles
    if cap.get("tested"):
        cap_txt = f"safe load of a pile {cap['Qsafe']:.0f} kN (load test, IS 2911 Part 4)"
    else:
        cap_txt = f"safe load of a pile {cap['Qsafe']:.0f} kN = Qu {cap['Qu']:.0f} / {pl.FOS_STATIC} (Annex B: tip {cap['Qb']:.0f}, shaft {cap['Qs']:.0f} kN)"
    checks.append({"ok": s["comp"] <= 1.0 + 1e-9, "text": f"pile load {s['Rmax']:.0f} kN at most ({s['comp_case']}) = {100 * s['comp']:.0f} % of the "
                   f"{cap_txt}; seismic +{100 * (ctx['svc'][-1]['inc'] - 1):.0f} %"})
    if s["Rmin"] < 0:
        checks.append({"ok": s["tens"] <= 1.0 + 1e-9, "text": f"uplift {-s['Rmin']:.0f} kN on a pile ({s['tens_case']}) against {cap['Tsafe']:.0f} kN "
                       f"(friction plus pile weight over {pl.FOS_UPLIFT:g}, IS 2911 6.3.2)" + ("" if cap["Tsafe"] > 0 else "; no soil layers, so no uplift capacity")})
    checks.append({"ok": s["stress"] <= 1.0 + 1e-9, "text": f"working stress {s['Rmax'] * 1e3 / (math.pi * g.Dp ** 2 / 4):.1f} N/mm2 <= 0.25 fck = "
                   f"{0.25 * fck_p:.1f} N/mm2 (IS 2911 7.3.5, M{fck_p:.0f})"})
    if not cap["tip_ok"]:
        checks.append({"ok": False, "text": cap["tip_why"]})
    spacing_txt = f"{g.spacing * 1000:.0f} mm = {g.spacing / Dm:.1f} D (6.6.2: 3 D for friction piles)"
    checks.append({"ok": True, "text": f"{n} piles of {g.Dp:.0f} mm, {g.L:.1f} m long at {spacing_txt}; cap {g.Bx:.2f} x {g.By:.2f} m, overhang {OVERHANG * 1000:.0f} mm (6.12.5)"})
    # ---- lateral
    Hmax = max(c["H"] for c in ctx["svc"])
    if lat is None:
        checks.append({"ok": True, "warn": True, "text": f"lateral load {Hmax:.0f} kN not checked: no soil layers for Annex C (give pile_layers)"})
        M_per = 0.0
    elif not lat.get("ok", True) and "zf" not in lat:
        checks.append({"ok": False, "text": lat["why"]})
        M_per = 0.0
    else:
        M_per = lat["moment_per_kN"]
        beh = {"long": "long elastic", "intermediate": "intermediate", "short": "short rigid"}[lat["behaviour"]]
        checks.append({"ok": s["lat"] <= 1.0 + 1e-9 and lat["ok"], "text": f"lateral load {Hmax / n:.1f} kN a pile ({Hmax:.0f} kN over {n}) = {100 * s['lat']:.0f} % of {lat['H_allow']:.0f} kN "
                       f"for {pl.Y_ALLOW:g} mm at the head (Annex C: {lat['factor']} = {lat['stiffness']:.2f} m, {beh} pile, depth to fixity {lat['zf']:.1f} m, "
                       f"{'fixed' if lat['head'] == 'fixed' else 'free'} head)" + ("" if lat["ok"] else "; " + lat["why"])})
        if lat["behaviour"] == "intermediate":
            checks.append({"ok": True, "warn": True, "text": f"the pile is neither short nor long (2 {lat['factor']} < L < 4 {lat['factor']}): the equivalent cantilever is approximate; confirm by a lateral load test (6.5.2)"})
    if n == 2:
        checks.append({"ok": True, "warn": True, "text": "a pair of piles has no stiffness about its own line: tie beams across the pair make the heads fixed (6.5.2.1); "
                       "the pair is taken as free-headed and the column moment about its line is left to those ties"})
    # ---- shaft
    pu, mu = [], []
    for c in ctx["fac"]:
        R = reactions(c["P"] + c["W"], c["Mx"], c["My"], xy)
        m = c["H"] / n * M_per
        pu += [float(R.max()), float(R.min())]
        mu += [m, m]
    shaft = pl.design_shaft(g.Dp, fck_p, fy, np.array(pu), np.array(mu))
    if shaft is None:
        checks.append({"ok": False, "text": f"a {g.Dp:.0f} mm pile cannot carry {max(pu):.0f} kN with {max(mu):.0f} kN.m even with 4 % steel"})
        shaft = {"n": 0, "dia": 0, "asc": 0.0, "p": 0.0, "util": math.inf, "links": {"dia": pl.LINK_DIA, "pitch": pl.LINK_PITCH}}
    else:
        checks.append({"ok": True, "text": f"pile shaft {shaft['n']}-{shaft['dia']} mm ({100 * shaft['p']:.2f} % of the section; at least {100 * pl.MIN_STEEL:.1f} %, 6.11.1), "
                       f"{pl.LINK_DIA} mm links at {pl.LINK_PITCH} mm, {pl.COVER:.0f} mm cover (6.11.4); factored {max(pu):.0f} kN with {max(mu):.0f} kN.m "
                       f"uses {100 * shaft['util']:.0f} % of the section"})
    # ---- group in clay
    if ctx["profile"] is not None and n > 1 and cap["friction_share"] > 0.5 and all(
            ly.kind == "cohesive" for i, ly in enumerate(ctx["layers"]) if ctx["profile"].top[i] < g.L - 1e-9):   # clay along the whole pile (6.7.3)
        Bg = float(xy[:, 0].max() - xy[:, 0].min()) + Dm
        Lg = float(xy[:, 1].max() - xy[:, 1].min()) + Dm
        Qb = pl.block_capacity(ctx["profile"], max(Bg, Lg), min(Bg, Lg), g.L) / pl.FOS_STATIC
        Ptot = max(c["P"] + c["W"] for c in ctx["svc"] if c["inc"] == 1.0)
        checks.append({"ok": Ptot <= Qb, "text": f"block failure of the group in clay (6.7.3): {Ptot:.0f} kN against {Qb:.0f} kN (block {Bg:.2f} x {Lg:.2f} m, over {pl.FOS_STATIC})"})
    # ---- cap
    D = cp["D"]
    st = cp["steel"]
    for ax, label in (("x", "X"), ("y", "Y")):
        a = st[ax]
        b = cp["bars"][ax]
        got = f"{b[1]}-{b[0]} mm at {b[2]:.0f}" if b else "bars do not fit at 100 mm"
        checks.append({"ok": cp["mlim_ok"] and bool(b), "text": f"cap bars along {label} ({'lower' if cp['low'] == ax else 'upper'} layer): bending {a['Mu']:.0f} kN.m at the column face "
                       f"needs {a['a_bend']:.0f} mm2, the truss model T = {a['T']:.0f} kN needs {a['a_tie']:.0f} mm2, minimum {a['a_min']:.0f}; "
                       f"{a['governs']} governs; provided {got}"})
    sh = cp["shear"]
    ok_sh = all(v["tau"] <= v["tau_c"] and v["tau"] <= cp["tau_max"] for v in sh.values())
    checks.append({"ok": ok_sh, "text": f"one-way shear {max(v['tau'] for v in sh.values()):.2f} <= tau_c {min(v['tau_c'] for v in sh.values()):.2f} N/mm2 at d from the column face "
                   f"(cl 34.2.4.1, pile reactions across +-D/2 as 34.2.4.2); at most {cp['tau_max']:.1f}"})
    pn = cp["punch"]
    checks.append({"ok": pn["tau"] <= pn["tau_c"], "text": f"punching at the column {pn['tau']:.2f} <= ks 0.25 sqrt(fck) = {pn['tau_c']:.2f} N/mm2 (cl 31.6)"})
    pp = cp["pile_punch"]
    checks.append({"ok": pp["tau"] <= pp["tau_c"], "text": f"punching at the worst pile ({pp['R']:.0f} kN) {pp['tau']:.2f} <= {pp['tau_c']:.2f} N/mm2 (critical perimeter d/2 round the pile)"})
    a1, a2 = g.Bx * g.By, col.b * col.d
    bearing = 0.45 * fck * min(math.sqrt(a1 / a2), 2.0)
    sb = cp["Pu"] * 1e3 / (col.b * col.d * 1e6)
    checks.append({"ok": sb <= bearing, "text": f"bearing at the column base {sb:.1f} <= {bearing:.1f} N/mm2 (cl 34.4)"})
    depth_ok = D >= ABOVE_PILES + EMBED - 1e-9
    checks.append({"ok": depth_ok, "text": f"cap {D:.0f} mm deep: {D - EMBED:.0f} mm above the pile tops (at least {ABOVE_PILES:.0f} mm, cl 34.1.2; piles {EMBED:.0f} mm into the cap, 6.12.7)"})
    anchor = max(cp["bars"][a][0] for a in cp["bars"] if cp["bars"][a]) if any(cp["bars"].values()) else 16
    ld = is456.development_length(anchor, fy, fck)
    avail = g.Dp / 2 + OVERHANG * 1000 - CAP_COVER + 8 * anchor
    checks.append({"ok": avail >= ld, "warn": avail < ld, "text": f"anchorage beyond the outer piles: {avail:.0f} mm with a 90 degree bend against Ld {ld:.0f} mm"
                   + ("" if avail >= ld else "; the bars need 180 degree hooks or a deeper overhang")})
    if not cp["hard"]:
        checks.append({"ok": False, "text": "the cap does not pass at the depth limit" if not fixed.get("D") else f"the cap does not pass at the {fixed['D']:.0f} mm depth set"})
    checks.append({"ok": True, "warn": True, "text": ("the safe load is from the soil profile by the static formula, to be confirmed by an initial load test (6.3.1); "
                   "Fig. 1, Fig. 2 and Fig. 4 values are read from the standard's curves" if ctx["profile"] is not None else
                   "the safe load is the load-test value in the design basis; the soil profile is not given, so uplift and lateral capacity are not checked")
                   + "; settlement of the piles and the group is not checked; the cap and fill add 10 % to the column load; "
                   "pile-head springs are not in the frame analysis (the base stays fixed)"})
    poly = [[round(col.x + sx * g.Bx / 2, 4), round(col.y + sy * g.By / 2, 4)] for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    status = "ok" if all(c["ok"] or c.get("warn") for c in checks) else "fail"
    P1 = float((np.asarray(col.D, float) + np.asarray(col.L, float))[2])
    Rdl = reactions(ctx["svc"][0]["P"] + ctx["svc"][0]["W"], ctx["svc"][0]["Mx"], ctx["svc"][0]["My"], xy)
    piles = [{"x": round(col.x + float(xy[i, 0]), 4), "y": round(col.y + float(xy[i, 1]), 4), "D": g.Dp,
              "R_service": float(Rdl.max(axis=0)[i]), "R_min": float(Rdl.min(axis=0)[i])} for i in range(n)]
    bx, by = cp["bars"]["x"], cp["bars"]["y"]
    fmt = lambda b, lay: "-" if not b else f"{b[1]}-{b[0]} {lay}"
    legacy = {"x": [bx[0], round(bx[2])] if bx else None, "y": [by[0], round(by[2])] if by else None}
    vol_piles = n * g.area * g.L
    rec = {
        "id": ident, "column": col.id, "columns": [col.id], "type": "fdn.pile.cap",
        "x": col.x, "y": col.y, "Bx": g.Bx, "By": g.By, "D": D, "P_service": P1, "Pu": cp["Pu"], "qu": 0.0,
        "ast_x": st["x"]["ast"] if math.isfinite(st["x"]["ast"]) else 0.0, "ast_y": st["y"]["ast"] if math.isfinite(st["y"]["ast"]) else 0.0,
        "bars_x": fmt(bx, "bot"), "bars_y": fmt(by, "bot"), "bars": legacy, "checks": checks, "status": status, "combined_with": [],
        "uplift": False, "unsized": False, "outlines": [poly], "strap": None,
        "reactions": {"columns": [{"id": col.id, "P_service": P1}], "piles": piles},
        "detail": {"piles": {"type": "bored", "n": n, "D": g.Dp, "L": g.L, "spacing": g.spacing, "axis": g.axis, "head": g.head, "layout": piles,
                             "method": layers_txt, "capacity": {k: (float(v) if isinstance(v, (int, float, np.floating)) and not isinstance(v, bool) else v)
                                                                for k, v in cap.items() if k not in ("slices",)},
                             "loads": {"R_max": s["Rmax"], "R_min": s["Rmin"], "case": s["comp_case"], "util": s["worst"]},
                             "lateral": ({k: (float(v) if isinstance(v, (int, float, np.floating)) and not isinstance(v, bool) else v) for k, v in lat.items()} if lat else None),
                             "shaft": shaft, "concrete": vol_piles, "length": n * g.L, "fck": fck_p},
                   "cap": {"d": {"x": st["x"]["d"], "y": st["y"]["d"]}, "lower": cp["low"],
                           "steel": {a: {k: (float(v) if isinstance(v, (int, float, np.floating)) else v) for k, v in st[a].items()} for a in st},
                           "bars": {a: ({"dia": b[0], "n": b[1], "spacing": b[2]} if b else None) for a, b in cp["bars"].items()},
                           "shear": {a: {k: float(v) for k, v in sh[a].items()} for a in sh}, "punch": cp["punch"], "pile_punch": cp["pile_punch"],
                           "top": {"dia": 12, "spacing": 200.0}}},
        "quantities": {**cb._quantities([poly], D, None), "pile_concrete": vol_piles, "pile_length": n * g.L, "piles": n},
        "reason": reason, "kind": "pile",
    }
    return rec
