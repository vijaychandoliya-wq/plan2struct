"""Slab design to IS 456:2000: two-way panels by Annex D (Table 26 moment coefficients),
one-way panels by Table 12 coefficients, cantilever balconies, minimum steel cl 26.5.2.1,
spacing cl 26.3.3, shear cl 40.2.1.1, deflection cl 23.2.1. Units N, mm."""
from __future__ import annotations

from ..codes import is456
from .common import BAR_AREA, slab_bars

TOL = 0.01


def _edges(p, panels_at_level):
    """Continuity of each edge: True when a slab panel lies across the whole edge."""
    out = {}
    for side in "SNWE":
        if side in "SN":
            y = p.y0 if side == "S" else p.y1
            cover = sum(max(0.0, min(q.x1, p.x1) - max(q.x0, p.x0)) for q in panels_at_level
                        if q is not p and q.kind == "slab" and abs((q.y1 if side == "S" else q.y0) - y) < TOL)
            out[side] = cover >= (p.x1 - p.x0) - TOL
        else:
            x = p.x0 if side == "W" else p.x1
            cover = sum(max(0.0, min(q.y1, p.y1) - max(q.y0, p.y0)) for q in panels_at_level
                        if q is not p and q.kind == "slab" and abs((q.x1 if side == "W" else q.x0) - x) < TOL)
            out[side] = cover >= (p.y1 - p.y0) - TOL
    return out


def _design_dir(mu, D, d, fck, fy, main=True):
    a_min = is456.slab_min_steel(fy, 1000, D)
    a_req = is456.ast_singly(mu, fck, fy, 1000, d) if mu > 0 else 0.0
    s_max = min(3 * d, 300) if main else min(5 * d, 450)
    bars = slab_bars(max(a_req, a_min), s_max)
    return a_req, max(a_req, a_min), bars


def _need(need_t: dict, level: str, p, D: float):
    """A failing panel asks its level for a thicker slab, unless the user fixed its thickness: then it stays
    failed and is reported."""
    if p.t is None:
        need_t[level] = max(need_t.get(level, 0), D + 25)


def design_slabs(model, slab_t: dict) -> tuple[list, dict]:
    basis = model.project.basis
    fck, fy = basis.fck_slab, basis.fy
    cover = basis.cover_slab
    panels = {p.id: p for p in model.scheme.panels}
    out = []
    need_t = {}
    by_level = {}
    for pl in model.panel_loads:
        by_level.setdefault(pl["level"], []).append(pl)
    for level, pls in by_level.items():
        at_level = [panels[pl["panel"]] for pl in pls if pl["kind"] == "slab"]
        # cantilever moments to be carried by the back-span slabs (kNm per m)
        cant_m = {}
        for pl in pls:
            if pl["kind"] == "cantilever" and pl.get("backspan"):
                l = pl["projection"]
                mu = 1.5 * (pl["dead"] * l * l / 2 + pl["parapet"] * l) + 1.5 * pl["live"] * l * l / 2
                side = {"S": "S", "N": "N", "W": "W", "E": "E"}[pl["edge"]]
                for pid in pl["backspan"]:
                    cant_m[(pid, side)] = max(cant_m.get((pid, side), 0.0), mu)
        for pl in pls:
            p = panels[pl["panel"]]
            if pl["kind"] not in ("slab", "cantilever"):
                continue
            D = pl["t"] * 1000
            wu = 1.5 * (pl["dead"] + pl["live"])            # kN/m2 = N/mm per mm strip... use N/mm2 * 1e-3
            checks, status = [], "ok"
            dx = D - cover - 5                                 # 10 mm bars, short span outer layer
            dy = dx - 10
            if pl["kind"] == "cantilever":
                l = pl["projection"] * 1000
                mu = 1.5 * (pl["dead"] * (l / 1000) ** 2 / 2 + pl["parapet"] * l / 1000) + 1.5 * pl["live"] * (l / 1000) ** 2 / 2
                mu *= 1e6                                       # kNm/m -> Nmm/m
                a_req, a_des, bars = _design_dir(mu, D, dx, fck, fy)
                dist = _design_dir(0, D, dy, fck, fy, main=False)
                ast_prov = bars[2] if bars else a_des
                ok, act, allow = is456.span_depth_ok(l, dx, "cantilever", 100 * ast_prov / (1000 * dx), max(a_req, 1), ast_prov, fy)
                checks.append({"ok": bool(ok), "text": f"span/d {act:.1f} <= {allow:.1f}"})
                if not ok:
                    status = "fail"
                vu = 1.5 * ((pl["dead"] + pl["live"]) * l / 1000 + pl["parapet"]) * 1e3
                tv = vu / (1000 * dx)
                tc = is456.slab_shear_k(D) * is456.tau_c(100 * ast_prov / (1000 * dx), fck)
                checks.append({"ok": tv <= tc, "text": f"shear {tv:.2f} <= k tau_c {tc:.2f} N/mm2"})
                out.append({"level": level, "id": p.id, "kind": "cantilever", "D": D, "lx": l, "ly": (p.x1 - p.x0) * 1000 if p.edge in "NS" else (p.y1 - p.y0) * 1000,
                            "wu": wu, "case": "cantilever", "Mu": {"support": mu / 1e6},
                            "steel": {"top_main": _fmt(bars), "dist": _fmt(dist[2])},
                            "areas": {"top_main": ast_prov, "dist": dist[2][2] if dist[2] else 0},
                            "checks": checks, "status": status, "x0": p.x0, "y0": p.y0, "x1": p.x1, "y1": p.y1,
                            "edge": p.edge})
                if not ok:
                    _need(need_t, level, p, D)
                continue
            lx, ly = p.lx * 1000, p.ly * 1000
            short_is_x = (p.x1 - p.x0) <= (p.y1 - p.y0)
            cont = _edges(p, at_level)
            # Table 26: short edges have length lx, long edges length ly. When the short span runs
            # along X the horizontal (S, N) edges are the short ones.
            if short_is_x:
                long_edges, short_edges = ("W", "E"), ("S", "N")
            else:
                long_edges, short_edges = ("S", "N"), ("W", "E")
            ld = sum(1 for s in long_edges if not cont[s])
            sd = sum(1 for s in short_edges if not cont[s])
            adjacent = ld == 1 and sd == 1
            ratio = ly / lx
            w = wu * 1e-3                                        # N/mm per mm width
            if ratio <= 2.0:
                case = is456.table26_case(sd, ld, adjacent)
                axn, axp, ayn, ayp = is456.two_way_coefficients(case, ratio)
                m = {"x_mid": axp * w * lx ** 2, "x_sup": axn * w * lx ** 2,
                     "y_mid": ayp * w * lx ** 2, "y_sup": ayn * w * lx ** 2}
                case_name = f"two-way, Table 26 case {case} ({is456.TABLE26_CASE_NAMES[case]})"
            else:
                both = ld == 0
                m = {"x_mid": w * lx ** 2 / (12 if both else 10 if ld == 1 else 8),
                     "x_sup": w * lx ** 2 / (10 if ld < 2 else 1e9), "y_mid": 0.0, "y_sup": 0.0}
                case_name = "one-way (IS 456 Table 12 coefficients)"
            m = {k: v * 1000 for k, v in m.items()}               # per metre width
            res = {}
            res["x_mid"] = _design_dir(m["x_mid"], D, dx, fck, fy)
            res["y_mid"] = _design_dir(m["y_mid"], D, dy, fck, fy, main=ratio <= 2.0)
            res["x_sup"] = _design_dir(m["x_sup"], D, dx, fck, fy)
            res["y_sup"] = _design_dir(m["y_sup"], D, dy, fck, fy)
            ast_x = res["x_mid"][2][2] if res["x_mid"][2] else res["x_mid"][1]
            support = "continuous" if ld == 0 else "simple" if ld == 2 else "continuous"
            ok, act, allow = is456.span_depth_ok(lx, dx, support, 100 * ast_x / (1000 * dx),
                                                 max(res["x_mid"][0], 1), ast_x, fy)
            checks.append({"ok": bool(ok), "text": f"lx/d {act:.1f} <= {allow:.1f} (IS 456 cl 23.2.1, {support})"})
            if not ok:
                status = "fail"
                _need(need_t, level, p, D)
            vu = w * lx / 2 * 1000
            tv = vu / (1000 * dx)
            tc = is456.slab_shear_k(D) * is456.tau_c(100 * ast_x / (1000 * dx), fck)
            checks.append({"ok": tv <= tc, "text": f"shear {tv:.2f} <= k tau_c {tc:.2f} N/mm2 (cl 40.2.1.1)"})
            if tv > tc:
                status = "fail"
                _need(need_t, level, p, D)
            for side in "SNWE":
                mc = cant_m.get((p.id, side))
                if mc:
                    r = _design_dir(mc * 1e6, D, dx, fck, fy)
                    res[f"cant_{side}"] = r
                    m[f"cant_{side}"] = mc * 1e6
                    checks.append({"ok": True, "text": f"top steel at edge {side} carries the balcony moment {mc:.1f} kNm/m"})
            torsion = None
            if ratio <= 2.0 and (ld or sd):
                torsion = 0.75 * ast_x                           # Annex D-1.8 corner mesh, each layer
            disc_top = 0.5 * ast_x if (ld or sd) else 0.0         # Annex D-1.9 top steel at discontinuous edges
            out.append({"level": level, "id": p.id, "kind": "slab", "label": p.label, "occupancy": pl["occupancy"],
                        "D": D, "lx": lx, "ly": ly, "ratio": ratio, "wu": wu, "case": case_name,
                        "continuity": cont, "Mu": {k: v / 1e6 for k, v in m.items()},
                        "steel": {k: _fmt(v[2]) for k, v in res.items()},
                        "areas": {k: (v[2][2] if v[2] else 0) for k, v in res.items()},
                        "short_along": "X" if short_is_x else "Y",
                        "torsion_steel": torsion, "disc_top": disc_top,
                        "checks": checks, "status": status, "x0": p.x0, "y0": p.y0, "x1": p.x1, "y1": p.y1})
    return out, need_t


def _fmt(bars):
    if not bars:
        return "-"
    dia, s, _ = bars
    return f"{dia} @ {s:.0f}"
