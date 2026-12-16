"""Slab design to IS 456:2000: two-way panels by Annex D (Table 26 moment coefficients), one-way panels by
Table 12-type coefficients when they stand alone and by a continuous strip analysis with live-load patterns
(cl 22.4.1) when two or more sit side by side, cantilever balconies, minimum steel cl 26.5.2.1, spacing
cl 26.3.3, shear cl 40.2.1.1, deflection cl 23.2.1. A slab dropped below the floor (a sunk panel) is a different
level: the edges where it meets a slab at another level are steps, discontinuous for moments and detailed as
such. Units N, mm."""
from __future__ import annotations

from ..codes import is456
from . import continuous, flatslab, ribs
from .common import BAR_AREA, slab_bars

TOL = 0.01
MIN_STRIP_SPAN = 0.5      # m: a panel narrower than this is not a slab span (a wobble in a drawing, a slot); it ends a strip


def _drop(p) -> float:
    """How far a panel is dropped below the floor, m: only a depth the user set counts as geometry."""
    return p.sunk or 0.0


def _across(p, q, side) -> float:
    """Length of the edge `side` of p that slab panel q lies against, m (0 when it is not against that edge)."""
    if side in "SN":
        y = p.y0 if side == "S" else p.y1
        if abs((q.y1 if side == "S" else q.y0) - y) >= TOL:
            return 0.0
        return max(0.0, min(q.x1, p.x1) - max(q.x0, p.x0))
    x = p.x0 if side == "W" else p.x1
    if abs((q.x1 if side == "W" else q.x0) - x) >= TOL:
        return 0.0
    return max(0.0, min(q.y1, p.y1) - max(q.y0, p.y0))


def _edges(p, panels_at_level):
    """Continuity of each edge: True when slab panels at the same level lie across the whole edge. A panel at
    another level (a sunk slab against the floor) is a step: the bars do not run across it, the edge is discontinuous."""
    out = {}
    for side in "SNWE":
        edge = (p.x1 - p.x0) if side in "SN" else (p.y1 - p.y0)
        cover = sum(_across(p, q, side) for q in panels_at_level
                    if q is not p and q.kind == "slab" and abs(_drop(q) - _drop(p)) < 1e-6)
        out[side] = cover >= edge - TOL
    return out


def _steps(p, panels_at_level) -> dict:
    """Edges where p meets slab panels at another level: {side: drop difference in mm, neighbour ids}."""
    out = {}
    for side in "SNWE":
        for q in panels_at_level:
            if q is p or q.kind != "slab" or _across(p, q, side) <= TOL:
                continue
            dz = (_drop(p) - _drop(q)) * 1000
            if abs(dz) >= 1.0:
                e = out.setdefault(side, {"mm": dz, "panels": []})
                e["panels"].append(q.id)
    return out


def _one_way(p) -> bool:
    """A panel spans one way when the user forced it or when ly/lx exceeds 2 (cl 24.4)."""
    return p.kind == "slab" and (p.spanning == "one_way" or p.ly / p.lx > 2.0)


def _short_along_x(p) -> bool:
    return (p.x1 - p.x0) <= (p.y1 - p.y0)


def _chains(at_level) -> list[list]:
    """One-way panels that continue each other across their supports: same span direction, same extent across the
    span, same level, edge to edge. Each chain is listed in span order and has two or more panels."""
    one = [p for p in at_level if _one_way(p) and p.lx >= MIN_STRIP_SPAN]

    def follows(p, q):
        if _short_along_x(p) != _short_along_x(q) or abs(_drop(p) - _drop(q)) >= 1e-6:
            return False
        if _short_along_x(p):
            return abs(q.x0 - p.x1) < TOL and abs(q.y0 - p.y0) < TOL and abs(q.y1 - p.y1) < TOL
        return abs(q.y0 - p.y1) < TOL and abs(q.x0 - p.x0) < TOL and abs(q.x1 - p.x1) < TOL

    nxt = {p.id: q for p in one for q in one if q is not p and follows(p, q)}
    has_prev = {q.id for q in nxt.values()}
    out = []
    for p in one:
        if p.id in has_prev:
            continue
        chain = [p]
        while chain[-1].id in nxt and len(chain) <= len(one):
            chain.append(nxt[chain[-1].id])
        if len(chain) > 1:
            out.append(chain)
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


def design_slabs(model, slab_t: dict, res=None, cmb=None) -> tuple[list, dict]:
    """`res` and `cmb` (the analysis and its load combinations) are for flat slabs, whose punching shear takes the lateral
    moments the frame gives the slab-column joints; without them only gravity is checked."""
    basis = model.project.basis
    fck, fy = basis.fck_slab, basis.fy
    cover = basis.cover_slab
    panels = {p.id: p for p in model.scheme.panels}
    out = []
    need_t = {}
    by_level = {}
    for pl in model.panel_loads:
        by_level.setdefault(pl["level"], []).append(pl)
    lat = None
    names = [lv.name for lv in model.levels]
    for level, pls in by_level.items():
        flat_pls = [pl for pl in pls if pl["kind"] == "slab" and pl.get("flat")]
        if flat_pls:                                       # column-supported panels: IS 456 cl 31, not the beam-supported rules
            lat = flatslab.lateral_moments(model, res, cmb) if lat is None else lat
            recs, need = flatslab.design_flat_level(model, level, names.index(level), flat_pls, lat)
            out.extend(recs)
            if need:
                need_t[level] = max(need_t.get(level, 0), need)
        at_level = [panels[pl["panel"]] for pl in pls if pl["kind"] == "slab"]
        load_of = {pl["panel"]: pl for pl in pls}
        chain_of = {}                      # panel id -> (chain, index in it, the strip's envelope)
        for chain in _chains(at_level):
            Ls = [(q.x1 - q.x0) if _short_along_x(q) else (q.y1 - q.y0) for q in chain]
            env = continuous.envelope(Ls, [load_of[q.id]["dead"] for q in chain], [load_of[q.id]["live"] for q in chain])
            for i, q in enumerate(chain):
                chain_of[q.id] = (chain, i, env)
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
            if pl["kind"] not in ("slab", "cantilever") or pl.get("flat"):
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
            short_is_x = _short_along_x(p)
            cont = _edges(p, at_level)
            steps = _steps(p, at_level)
            # Table 26: short edges have length lx, long edges length ly. When the short span runs
            # along X the horizontal (S, N) edges are the short ones.
            if short_is_x:
                long_edges, short_edges = ("W", "E"), ("S", "N")
            else:
                long_edges, short_edges = ("S", "N"), ("W", "E")
            ld = sum(1 for s_ in long_edges if not cont[s_])
            sd = sum(1 for s_ in short_edges if not cont[s_])
            adjacent = ld == 1 and sd == 1
            ratio = ly / lx
            one_way = _one_way(p)
            w = wu * 1e-3                                        # N/mm per mm width
            strip = chain_of.get(p.id)
            vu = w * lx / 2 * 1000                               # N per metre; a continuous strip replaces it below
            if strip is not None:
                chain, k, env = strip
                n = len(chain)
                m = {"x_mid": env["sag"][k] * 1e6, "x_sup": max(env["hog"][k], env["hog"][k + 1]) * 1e6,
                     "y_mid": 0.0, "y_sup": 0.0}
                vu = float(env["shear"][k].max()) * 1e3
                case_name = f"one-way, continuous over {n} spans (strip analysis, span {k + 1} of {n})"
                pat_txt = (f"live-load patterns run ({len(env['cases']) - 1} arrangements, cl 22.4.1(a))" if env["patterns"] else
                           "live load on all spans (design live load is at most 3/4 of the dead load, cl 22.4.1(b))")
                checks.append({"ok": True, "text": (
                    f"continuous strip {' + '.join(q.id for q in chain)}: {pat_txt}; span {k + 1} sagging "
                    f"{env['sag'][k]:.2f} kNm/m ({env['governing']['sag'][k]}), hogging {env['hog'][k]:.2f} / "
                    f"{env['hog'][k + 1]:.2f} kNm/m at its two supports (IS 456 cl 22.2, 24.2)")})
                m = {k_: v for k_, v in m.items()}
            elif ratio <= 2.0 and not one_way:
                case = is456.table26_case(sd, ld, adjacent)
                axn, axp, ayn, ayp = is456.two_way_coefficients(case, ratio)
                m = {"x_mid": axp * w * lx ** 2, "x_sup": axn * w * lx ** 2,
                     "y_mid": ayp * w * lx ** 2, "y_sup": ayn * w * lx ** 2}
                case_name = f"two-way, Table 26 case {case} ({is456.TABLE26_CASE_NAMES[case]})"
                m = {k_: v * 1000 for k_, v in m.items()}        # per metre width
            else:
                both = ld == 0
                m = {"x_mid": w * lx ** 2 / (12 if both else 10 if ld == 1 else 8),
                     "x_sup": w * lx ** 2 / (10 if ld < 2 else 1e9), "y_mid": 0.0, "y_sup": 0.0}
                case_name = "one-way (IS 456 Table 12 coefficients)" + (", forced" if p.spanning == "one_way" and ratio <= 2.0 else "")
                m = {k_: v * 1000 for k_, v in m.items()}
            for side, st in steps.items():
                nb = ", ".join(st["panels"])
                checks.append({"ok": True, "text": (
                    f"edge {side} is a step of {abs(st['mm']):.0f} mm against {nb}: the slab here is "
                    f"{'lower' if st['mm'] > 0 else 'higher'}, the bars are anchored into the beam and not carried across, "
                    f"so the edge is discontinuous for moments (top steel at half the mid-span steel, IS 456 cl 26.2, D-1.9)")})
            if pl.get("rib"):                                    # ribbed or waffle: the solid slab's moments, taken by the ribs (cl 30.2)
                cant = {side: cant_m[(p.id, side)] * 1e6 for side in "SNWE" if (p.id, side) in cant_m}
                rr = ribs.design_panel(pl["rib"], D, lx, ly, one_way, ld, sd, m, vu, wu, basis, cant=cant, short_is_x=short_is_x)
                checks += rr["checks"]
                if rr["fail"]:
                    status = "fail"
                    if rr["need"]:
                        _need(need_t, level, p, D)
                out.append({"level": level, "id": p.id, "kind": "slab", "label": p.label, "occupancy": pl["occupancy"],
                            "D": D, "lx": lx, "ly": ly, "ratio": ratio, "wu": wu, "case": case_name + f"; {pl['rib']['kind']} ribs",
                            "continuity": cont, "Mu": {k: v / 1e6 for k, v in m.items()},
                            "steel": rr["steel"], "areas": rr["areas"], "short_along": "X" if short_is_x else "Y",
                            "torsion_steel": None, "disc_top": 0.0, "rib": rr["rib"],
                            "checks": checks, "status": status, "x0": p.x0, "y0": p.y0, "x1": p.x1, "y1": p.y1})
                _tail(out[-1], p, steps, strip)
                continue
            res = {}
            res["x_mid"] = _design_dir(m["x_mid"], D, dx, fck, fy)
            res["y_mid"] = _design_dir(m["y_mid"], D, dy, fck, fy, main=not one_way)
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
            if not one_way and (ld or sd):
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
            _tail(out[-1], p, steps, strip)
    return out, need_t


def _tail(rec: dict, p, steps: dict, strip) -> None:
    """What every beam-supported slab record gets besides its steel: the sunk depth, the steps against slabs at another level,
    and the continuous strip it belongs to."""
    if p.sunk is not None:
        rec["sunk"] = p.sunk * 1000
    if steps:
        rec["steps"] = {side: {"mm": st["mm"], "panels": st["panels"]} for side, st in steps.items()}
    if strip is not None:
        chain, k, env = strip
        rec["continuous"] = {
            "chain": [q.id for q in chain], "index": k,
            "spans": [((q.x1 - q.x0) if _short_along_x(q) else (q.y1 - q.y0)) * 1000 for q in chain],
            "sag": [float(v) for v in env["sag"]], "hog": [float(v) for v in env["hog"]],
            "shear": [[float(a), float(b)] for a, b in env["shear"]],
            "patterns": bool(env["patterns"]), "cases": [c["name"] for c in env["cases"]],
            "governing": {"sag": list(env["governing"]["sag"]), "hog": list(env["governing"]["hog"])}}


def _fmt(bars):
    if not bars:
        return "-"
    dia, s, _ = bars
    return f"{dia} @ {s:.0f}"
