"""Isolated pad footings to IS 456:2000 cl 34 (bending at the column face cl 34.2.3.2,
one-way shear cl 34.2.4.1(a), punching cl 31.6.3, bearing cl 34.4) with plan size from the
safe bearing capacity (service loads; +25 % for seismic combinations per IS 1893 Table 1,
engineer to confirm for the soil). Footings that overlap a neighbour or cross the plot line
are flagged for a combined or strap footing, which Phase 0 does not design. A column in tension
under a seismic combination (DL - E) cannot be held by a bigger pad, so the pad is not enlarged
to chase it; the footing is flagged for ties or a combined footing instead. Pads are not grown
past MAX_PAD for the same reason."""
from __future__ import annotations

import math

import numpy as np

from ..codes import is456
from .common import BAR_AREA, ceil_to, floor_to, slab_bars

MAX_PAD = 3.0  # m; a larger isolated pad is not practical, so the footing is flagged for a combined footing


def _service(res, sl):
    D, L = res.vec["DL"][sl], res.vec["LL"][sl]
    EX, EY = res.vec["EX"][sl], res.vec["EY"][sl]
    E = np.maximum(EX + 0.3 * EY, 0.3 * EX + EY)
    out = [("DL+LL", D + L, 0 * D, 1, 1.0)]
    for s in (1, -1):
        out.append((f"DL+LL{'+' if s > 0 else '-'}E", D + L, E, s, 1.25))
        out.append((f"DL{'+' if s > 0 else '-'}E", D, E, s, 1.25))
    return out


def _load(g, E, s):
    """(P, Mx, My) with seismic moments added to the gravity moment magnitude."""
    return g[2] + s * E[2], abs(g[3]) + E[3], abs(g[4]) + E[4]


def _factored(res, sl):
    D, L = res.vec["DL"][sl], res.vec["LL"][sl]
    EX, EY = res.vec["EX"][sl], res.vec["EY"][sl]
    E = np.maximum(EX + 0.3 * EY, 0.3 * EX + EY)
    z = 0 * D
    return [(1.5 * (D + L), z), (1.2 * (D + L), 1.2 * E), (1.5 * D, 1.5 * E)]


def _pressures(P, Mx, My, Bx, By):
    """Max and min soil pressure (kN/m2) for axial P and moments about X and Y."""
    A = Bx * By
    a = P / A
    bx = 6 * abs(Mx) / (Bx * By ** 2)
    by = 6 * abs(My) / (By * Bx ** 2)
    return a + bx + by, a - bx - by


def design_footings(model, res) -> tuple[list, list]:
    basis = model.project.basis
    fck, fy = basis.fck_footing, basis.fy
    cover = basis.cover_footing
    out, notes = [], []
    node_col = {}
    for c in model.scheme.columns:
        n = model.node_at[(0, round(c.x, 3), round(c.y, 3))]
        node_col[n] = c
    for n, sl in res.layout.react.items():
        c = node_col[n]
        b, dc = c.b, c.d
        ref = model.scheme.footings.get(c.id, {})
        fixed = ref.get("fixed", {})          # sizes the user fixed: never grown, reported failing if short
        serv = _service(res, sl)
        # R: reactions on the structure; column load on the footing = Rz, moments = Rmx, Rmy
        P0 = serv[0][1][2]
        A = 1.10 * P0 / basis.sbc
        Bx = fixed.get("Bx", max(ceil_to(math.sqrt(A) + (b - dc) / 2, 0.1), b + 0.6))
        By = fixed.get("By", max(ceil_to(math.sqrt(A) - (b - dc) / 2, 0.1), dc + 0.6))
        grow = [k for k in ("Bx", "By") if k not in fixed]
        uplift = False   # column in tension under a seismic combination: no pad size holds it
        unsized = False  # bearing or eccentricity not met even at MAX_PAD
        for _ in range(60):
            worst = 0.0
            ok = True
            uplift = False
            for name, g, e, s, inc in serv:
                P, Mx, My = _load(g, e, s)
                P *= 1.10                                         # footing and backfill weight
                if inc == 1.0:                                    # gravity: full contact, linear pressure
                    qmax, qmin = _pressures(P, Mx, My, Bx, By)
                    bad = qmin < 0
                else:                                             # seismic: effective area (Meyerhof)
                    if P <= 0:
                        uplift = True
                        continue
                    ex, ey = My / P, Mx / P
                    bad = ex > Bx / 4 or ey > By / 4
                    if 2 * ex < Bx and 2 * ey < By:
                        qmax = P / ((Bx - 2 * ex) * (By - 2 * ey))
                    else:                                         # resultant outside the pad: no bearing value
                        qmax = 0.0
                worst = max(worst, qmax / (basis.sbc * inc))
                if qmax > basis.sbc * inc or bad:
                    ok = False
            if ok or not grow:
                break
            if max(Bx if k == "Bx" else By for k in grow) + 0.1 > MAX_PAD + 1e-9:   # the next step would pass MAX_PAD
                unsized = True
                break
            if "Bx" in grow:
                Bx = round(Bx + 0.1, 2)
            if "By" in grow:
                By = round(By + 0.1, 2)
        # factored net upward pressure (uniform, at the maximum)
        qu = 0.0
        Pu = 0.0
        for g, e in _factored(res, sl):
            P, Mx, My = _load(g, e, 1)
            qmax, _ = _pressures(P, Mx, My, Bx, By)
            qu = max(qu, qmax)
            Pu = max(Pu, P)
        ax, ay = (Bx - b) / 2, (By - dc) / 2
        D = fixed.get("D", basis.footing_thickness_min * 1000)
        checks = []
        for _ in range(1 if "D" in fixed else 40):
            d = D - cover - 12
            dm = d / 1000
            # punching at d/2 from the column faces
            b0 = 2 * ((b + dm) + (dc + dm)) * 1000
            vp = (Pu - qu * (b + dm) * (dc + dm)) * 1e3
            tp = vp / (b0 * d)
            tpc = is456.punching_shear_strength(fck, b * 1000, dc * 1000)
            # bending at the column faces
            mux = qu * By * ax ** 2 / 2 * 1e6
            muy = qu * Bx * ay ** 2 / 2 * 1e6
            ast_x = max(is456.ast_singly(mux, fck, fy, By * 1000, d), 0.0012 * By * 1000 * D)
            ast_y = max(is456.ast_singly(muy, fck, fy, Bx * 1000, d - 12), 0.0012 * Bx * 1000 * D)
            mlim_ok = mux <= is456.mu_lim(fck, fy, By * 1000, d) and muy <= is456.mu_lim(fck, fy, Bx * 1000, d - 12)
            # one-way shear at d from the faces
            vx = qu * By * max(ax - dm, 0) * 1e3
            vy = qu * Bx * max(ay - dm, 0) * 1e3
            tvx = vx / (By * 1000 * d)
            tvy = vy / (Bx * 1000 * (d - 12))
            tcx = is456.tau_c(100 * ast_x / (By * 1000 * d), fck)
            tcy = is456.tau_c(100 * ast_y / (Bx * 1000 * (d - 12)), fck)
            if tp <= tpc and tvx <= tcx and tvy <= tcy and mlim_ok or "D" in fixed:
                break
            D += 50
        bx_bars = slab_bars(ast_x / By, 200, dias=(10, 12, 16))
        by_bars = slab_bars(ast_y / Bx, 200, dias=(10, 12, 16))
        ld = is456.development_length(bx_bars[0] if bx_bars else 12, fy, fck)
        anchor_ok = min(ax, ay) * 1000 - cover >= ld
        checks += [
            {"ok": worst <= 1.0, "text": f"max soil pressure {worst * 100:.0f} % of allowable (SBC {basis.sbc:.0f} kN/m2; seismic +25 % on effective area)"},
            {"ok": tp <= tpc, "text": f"punching {tp:.2f} <= ks 0.25 sqrt(fck) = {tpc:.2f} N/mm2 (cl 31.6.3.1)"},
            {"ok": tvx <= tcx and tvy <= tcy, "text": f"one-way shear {max(tvx, tvy):.2f} <= tau_c {min(tcx, tcy):.2f} N/mm2 (cl 34.2.4.1)"},
            {"ok": anchor_ok, "warn": not anchor_ok,
             "text": f"bar anchorage: projection {min(ax, ay) * 1000 - cover:.0f} mm vs Ld {ld:.0f} mm"
                     + ("" if anchor_ok else "; provide 90° bends at bar ends")},
        ]
        a1 = Bx * By
        a2 = b * dc
        bearing = 0.45 * fck * min(math.sqrt(a1 / a2), 2.0)
        sb = Pu * 1e3 / (b * dc * 1e6)
        checks.append({"ok": sb <= bearing, "text": f"bearing at column base {sb:.1f} <= {bearing:.1f} N/mm2 (cl 34.4)"})
        if uplift:
            checks.append({"ok": False, "text": "uplift (tension) under a seismic combination (DL - E): the pad cannot hold "
                                                "the column; ties or a combined footing required (not designed in Phase 0)"})
        if unsized:
            checks.append({"ok": False, "text": f"bearing or eccentricity not met within a {MAX_PAD:.1f} m pad: "
                                                "combined or raft footing required (not designed in Phase 0)"})
        if "D" in fixed and not mlim_ok:
            checks.append({"ok": False, "text": "bending at the column faces exceeds the singly reinforced limit at the "
                                                "fixed depth (cl 34.2.3)"})
        out.append({"id": ref.get("id") or "F" + c.id[1:], "column": c.id, "x": c.x, "y": c.y, "Bx": Bx, "By": By, "D": D,
                    "P_service": P0, "Pu": Pu, "qu": qu, "ast_x": ast_x, "ast_y": ast_y,
                    "bars_x": f"{bx_bars[0]} @ {bx_bars[1]:.0f}" if bx_bars else "-",
                    "bars_y": f"{by_bars[0]} @ {by_bars[1]:.0f}" if by_bars else "-",
                    "bars": {"x": list(bx_bars[:2]) if bx_bars else None, "y": list(by_bars[:2]) if by_bars else None},
                    "checks": checks, "status": "ok" if all(ch["ok"] or ch.get("warn") for ch in checks) else "fail",
                    "combined_with": [], "uplift": uplift, "unsized": unsized})
    # overlaps and plot line
    for i, f in enumerate(out):
        for g in out[i + 1:]:
            if abs(f["x"] - g["x"]) < (f["Bx"] + g["Bx"]) / 2 + 0.15 and abs(f["y"] - g["y"]) < (f["By"] + g["By"]) / 2 + 0.15:
                f["combined_with"].append(g["id"])
                g["combined_with"].append(f["id"])
    plot = model.project.plot
    for f in out:
        if f["combined_with"]:
            f["status"] = "combine"
            f["checks"].append({"ok": False, "text": "overlaps or comes within 150 mm of " + ", ".join(f["combined_with"])
                                + ": combined or raft footing required (not designed in Phase 0)"})
        if plot and (f["x"] - f["Bx"] / 2 < plot.x0 or f["x"] + f["Bx"] / 2 > plot.x1 or f["y"] - f["By"] / 2 < plot.y0
                     or f["y"] + f["By"] / 2 > plot.y1):
            f["status"] = "combine"
            f["checks"].append({"ok": False, "text": "crosses the plot line: strap or eccentric footing required"})
        if f["uplift"] or f["unsized"]:
            f["status"] = "combine"
    up = [f["id"] for f in out if f["uplift"]]
    if up:
        notes.append({"severity": "warning", "code": "FDN-UPLIFT",
                      "message": f"{', '.join(up)}: column in tension under DL - E; ties or a combined footing required",
                      "where": ", ".join(up)})
    groups = _groups(out)
    for g in groups:
        notes.append({"severity": "warning", "code": "FDN-COMB",
                      "message": f"footings {', '.join(g)} overlap: design a combined footing or raft for this group",
                      "where": ", ".join(g)})
    total = sum(f["Bx"] * f["By"] for f in out)
    xs = [c.x for c in model.scheme.columns]
    ys = [c.y for c in model.scheme.columns]
    plan_area = (max(xs) - min(xs)) * (max(ys) - min(ys))
    if total > 0.5 * plan_area:
        notes.append({"severity": "warning", "code": "FDN-RAFT",
                      "message": f"isolated footings cover {100 * total / plan_area:.0f} % of the building footprint; "
                                 "a raft is usually more economical above about 50 %"})
    return out, notes


def _mark_order(mark: str):
    """F2 before F10; marks the user typed sort after the numbered ones."""
    tail = mark[1:]
    return (0, int(tail), mark) if tail.isdigit() else (1, 0, mark)


def _groups(out):
    ids = {f["id"]: f for f in out}
    seen, groups = set(), []
    for f in out:
        if f["id"] in seen or not f["combined_with"]:
            continue
        stack, grp = [f["id"]], []
        while stack:
            k = stack.pop()
            if k in seen:
                continue
            seen.add(k)
            grp.append(k)
            stack += ids[k]["combined_with"]
        groups.append(sorted(grp, key=_mark_order))
    return groups
