"""Lintels over wall openings (phase F2). Not frame members: each is a simply supported RC beam in the wall.

A lintel carries its own weight and the masonry above it that can load it. Masonry arches over an opening, so only
the part inside a triangle of 60 degrees on the opening is taken (the usual practice of SP 20 and IS 1905), clipped
at the underside of the floor beam or slab above, where the wall stops. Loads above that beam go to the frame, not
to the lintel. Only dead load acts (factor 1.5, IS 456 Table 18). The lintel is as wide as the wall and is made
deeper in steps until flexure (singly reinforced), shear, deflection (span/d, simply supported) and the bearing on
the masonry all pass. A sunshade (chajja) on the lintel adds torsion; that case is not designed here.

Units: kN, m for loads and geometry in the records' "span", "b", "D" in mm; IS 456 formulas in N, mm."""
from __future__ import annotations

import math

import numpy as np

from ..analysis.build import _sheet_plan
from ..codes import is456, is875
from .common import BAR_AREA, bars_fit, floor_to

TOL = 0.01
MIN_B = 0.115                       # m, narrowest masonry wall a lintel is made for
D_STEPS = (0.15, 0.20, 0.225, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.60)       # m, overall depth
BEARING_STEPS = (0.20, 0.25, 0.30, 0.35, 0.40, 0.45)                        # m on each side
MASONRY_BEARING = 1.0               # N/mm2 under a lintel's end (brick masonry, concentrated load, VERIFY IS 1905)
ARCH_ANGLE = 60.0                   # degrees: the triangle of masonry that loads the lintel (SP 20, VERIFY)
LONG_SPAN = 3.0                     # m: beyond this the lintel is advisory (a frame beam is usually wiser)
LINK_DIAS = (6, 8)
BAR_DIAS = (8, 10, 12, 16, 20)
GAMMA_F = 1.5


def _depth_above(model, li: int, horiz: bool, coord: float, a: float) -> float:
    """Depth of the beam (or slab) above the wall at (coord, a): where the masonry stops (same rule as the loads)."""
    if li + 1 >= len(model.levels):
        return 0.0
    nxt = model.levels[li + 1].name
    for bm in model.scheme.beams:
        if bm.group == "floor" and bm.horizontal == horiz and abs((bm.y1 if horiz else bm.x1) - coord) < TOL:
            lo, hi = sorted((bm.x1, bm.x2) if horiz else (bm.y1, bm.y2))
            if lo - TOL <= a <= hi + TOL:
                return bm.size(nxt)[1]
    return model.slab_t.get(nxt, 0.15)


def load_profile(span: float, h_masonry: float, unit: float, b: float, D: float, bearing: float, n: int = 400):
    """Line load (kN/m) on a lintel along its length, and the positions (m from the left support centre).

    The lintel runs span + bearing between support centres (bearing/2 into the wall each side). Masonry of unit
    weight `unit` (kN/m3) and thickness b, h_masonry high above the lintel, loads the opening's width inside the
    60-degree triangle; the RC self weight acts all along."""
    L = span + bearing
    s = np.linspace(0.0, L, n + 1)
    x = s - bearing / 2.0                                   # from the left edge of the opening
    inside = (x >= 0.0) & (x <= span)
    rise = math.tan(math.radians(ARCH_ANGLE))
    masonry = np.where(inside, unit * b * np.minimum(h_masonry, rise * np.minimum(x, span - x)), 0.0)
    return s, masonry + is875.UNIT_WEIGHT["rcc"] * b * D, L


def forces(s, w, L: float, face: float):
    """Largest bending moment (kNm), the shear at distance `face` from the left support centre (kN), the left
    reaction (kN), from a line load w(s) on a span L between supports (trapezoidal rule; symmetric loads)."""
    ds = s[1] - s[0]
    total = np.trapezoid(w, s)
    # moment of the load about the right support gives the left reaction
    ra = np.trapezoid(w * (L - s), s) / L
    cum = np.concatenate([[0.0], np.cumsum((w[1:] + w[:-1]) / 2 * ds)])               # load to the left of s
    mom = np.concatenate([[0.0], np.cumsum((cum[1:] + cum[:-1]) / 2 * ds)])           # integral of cum = int w (s - xi)
    m = ra * s - mom
    v = ra - np.interp(face, s, cum)
    return float(m.max()), float(v), float(ra), float(total)


def _bars(area: float, b: float, cover: float, link: int):
    """Fewest bars (2 to 4, one layer) of one size with area >= required; (n, dia) or None. 10 mm aggregate."""
    best = None
    for dia in BAR_DIAS:
        n = max(2, math.ceil(area / BAR_AREA[dia] - 1e-9))
        if n > 4 or not bars_fit(b, n, dia, cover, link, agg=10.0):
            continue
        key = (n * BAR_AREA[dia], n)
        if best is None or key < best[0]:
            best = (key, (n, dia))
    return best[1] if best else None


def design_lintel(span: float, t: float, h_above: float, unit: float, fck: float, fy: float, cover: float) -> dict:
    """Design one lintel: opening width span (m), wall thickness t (m), clear masonry height h_above (m) between the
    head of the opening and the underside of what is above. Returns the record (without id, wall or levels)."""
    b = max(t, MIN_B)
    fail_text, last = None, None
    for D in D_STEPS:
        if D > h_above + 1e-9 and D > D_STEPS[0]:
            break                                           # the lintel cannot be deeper than the wall above the head
        for bearing in BEARING_STEPS:
            h_m = max(h_above - D, 0.0)
            s, w, L = load_profile(span, h_m, unit, b, D, bearing)[0:3]
            face = bearing / 2.0
            link = LINK_DIAS[0]
            d = D * 1000 - cover - link - 5.0
            mu_s, v_s, ra, total = forces(s, w, L, face + d / 1000.0)
            mu, vu = GAMMA_F * mu_s * 1e6, GAMMA_F * v_s * 1e3
            reaction = GAMMA_F * ra * 1e3
            bear_stress = reaction / (b * 1000 * bearing * 1000)
            rec = {"b": b * 1000, "D": D * 1000, "d": d, "span": span * 1000, "bearing": bearing * 1000,
                   "L": L * 1000, "h_masonry": h_m * 1000, "Mu": mu / 1e6, "Vu": vu / 1e3, "R": reaction / 1e3,
                   "bearing_stress": bear_stress,
                   "load": {"masonry": float(np.trapezoid(w - is875.UNIT_WEIGHT["rcc"] * b * D, s)),
                            "self": is875.UNIT_WEIGHT["rcc"] * b * D * L,
                            "arch": bool(h_m >= math.tan(math.radians(ARCH_ANGLE)) * span / 2.0)}}
            last = rec
            if bear_stress > MASONRY_BEARING:
                fail_text = (f"bearing stress {bear_stress:.2f} N/mm2 on the masonry exceeds {MASONRY_BEARING:g} N/mm2 "
                             f"with {bearing * 1000:.0f} mm bearing")
                continue                                    # a longer bearing helps; try it before a deeper lintel
            break
        else:
            continue
        mlim = is456.mu_lim(fck, fy, b * 1000, d)
        if mu > mlim:
            fail_text = f"moment {mu / 1e6:.1f} kNm over the singly reinforced limit {mlim / 1e6:.1f} kNm"
            continue
        ast = max(is456.ast_singly(mu, fck, fy, b * 1000, d), 0.85 * b * 1000 * d / fy)
        bars = _bars(ast, b * 1000, cover, link)
        if bars is None:
            fail_text = f"no layout of up to 4 bars gives {ast:.0f} mm2 in {b * 1000:.0f} mm"
            continue
        n, dia = bars
        prov = n * BAR_AREA[dia]
        pt = 100 * prov / (b * 1000 * d)
        stirrup = None
        for ldia in LINK_DIAS:
            try:
                s_v, tv = is456.stirrup_spacing(vu, fck, fy, b * 1000, d, pt, 2 * BAR_AREA[ldia])
            except ValueError:
                fail_text = f"shear stress over tau_c,max at {b * 1000:.0f} x {d:.0f} mm"
                break
            s_v = floor_to(min(s_v, 0.75 * d, 300.0), 25)
            if s_v >= 75:
                stirrup = (ldia, s_v, tv)
                break
        if stirrup is None:
            continue
        ok_defl, act, allow = is456.span_depth_ok((span + rec["bearing"] / 1000) * 1000, d, "simple", pt, ast, prov, fy)
        if not ok_defl:
            fail_text = f"span/d {act:.1f} over the limit {allow:.1f}"
            continue
        rec.update({"ast_req": ast, "ast_prov": prov, "bottom": [n, dia], "top": [2, 8], "pt": pt,
                    "stirrup": {"dia": stirrup[0], "legs": 2, "s": stirrup[1], "tv": stirrup[2]},
                    "defl": {"actual": act, "allowed": allow}, "mu_lim": mlim / 1e6,
                    "util": ast / prov, "status": "ok", "checks": []})
        return rec
    rec = last or {"b": b * 1000, "D": D_STEPS[0] * 1000, "span": span * 1000}
    rec.update({"status": "fail", "checks": [], "fail": fail_text or "no depth up to the wall above passes"})
    return rec


def _checks(rec: dict, fck: float, fy: float) -> list[dict]:
    """The lintel's check lines (text with ok flags), in the same shape as the other members'."""
    out = []
    L = rec["span"] / 1000
    ld = rec["load"]
    out.append({"ok": True, "text": (
        f"clear span {rec['span']:.0f} mm on {rec['bearing']:.0f} mm bearings; load: self weight {ld['self']:.1f} kN"
        + (f" and masonry {ld['masonry']:.1f} kN in the {ARCH_ANGLE:g} degree triangle over the opening "
           f"(wall above the lintel is {rec['h_masonry']:.0f} mm high)" if ld["masonry"] > 0 else "; no masonry above to load it")
        + f"; dead load only, factor {GAMMA_F:g} (IS 456 Table 18)")})
    if rec["status"] == "fail":
        out.append({"ok": False, "text": rec.get("fail", "does not pass at any depth the wall allows")})
        return out
    out.append({"ok": True, "text": (
        f"flexure Mu {rec['Mu']:.1f} kNm <= {rec['mu_lim']:.1f} kNm (singly reinforced), steel {rec['ast_req']:.0f} mm2 "
        f"required, {rec['ast_prov']:.0f} mm2 provided (IS 456 cl 38.1, 26.5.1.1)")})
    st = rec["stirrup"]
    out.append({"ok": True, "text": (
        f"shear Vu {rec['Vu']:.1f} kN at d from the support, tau_v {st['tv']:.2f} N/mm2; 2L-{st['dia']} at {st['s']:.0f} mm "
        "(IS 456 cl 40.2, 40.4)")})
    out.append({"ok": True, "text": f"span/d {rec['defl']['actual']:.1f} <= {rec['defl']['allowed']:.1f} (IS 456 cl 23.2.1, simply supported)"})
    out.append({"ok": rec["bearing_stress"] <= MASONRY_BEARING, "text": (
        f"bearing {rec['R']:.1f} kN on {rec['b']:.0f} x {rec['bearing']:.0f} mm of masonry: {rec['bearing_stress']:.2f} N/mm2 "
        f"<= {MASONRY_BEARING:g} N/mm2 (IS 1905, VERIFY)")})
    if L > LONG_SPAN:
        out.append({"ok": True, "warn": True, "text": (
            f"span {L:.1f} m is long for a lintel: a beam between columns would be better than {rec['b']:.0f} x "
            f"{rec['D']:.0f} mm bearing on masonry")})
    return out


def design_lintels(model) -> list[dict]:
    """Every opening of every structural wall that has masonry above it and a floor beam or slab above that.

    One record per distinct lintel: openings repeated on several storeys with the same wall, opening and loading
    share a record and list their levels. Openings that reach the underside of the beam or slab above have no
    lintel: the beam is the lintel."""
    basis = model.project.basis
    fck, fy = basis.fck_beam, basis.fy
    cover = basis.cover_beam
    unit = is875.UNIT_WEIGHT[basis.wall_material]
    groups: dict[tuple, dict] = {}
    for li, lv in enumerate(model.levels):
        plan = _sheet_plan(model.project, lv)
        if plan is None or lv.kind == "roof":
            continue
        H = lv.storey_height_above
        for wi, w in enumerate(plan.walls):
            if not w.openings:
                continue
            horiz = w.horizontal
            coord = w.y1 if horiz else w.x1
            g0 = min(w.x1, w.x2) if horiz else min(w.y1, w.y2)
            for oi, o in enumerate(w.openings):
                span = o.end - o.start
                if span <= 0.1:
                    continue
                a_mid = g0 + (o.start + o.end) / 2
                h_wall = H - _depth_above(model, li, horiz, coord, a_mid)
                h_above = h_wall - o.head
                if h_above < D_STEPS[0] - 1e-9:
                    continue
                key = (plan.name, wi, oi, round(w.t, 3), round(h_above, 3))
                g = groups.setdefault(key, {"plan": plan.name, "wall": w, "opening": o, "wi": wi, "oi": oi,
                                            "span": span, "t": w.t, "h_above": h_above, "levels": [], "order": (li, wi, oi),
                                            "horiz": horiz, "coord": coord, "g0": g0})
                g["levels"].append(lv.name)
    out = []
    for n, g in enumerate(sorted(groups.values(), key=lambda g: g["order"]), start=1):
        rec = design_lintel(g["span"], g["t"], g["h_above"], unit, fck, fy, cover)
        rec["checks"] = _checks(rec, fck, fy)
        o, w = g["opening"], g["wall"]
        a0, a1 = g["g0"] + o.start, g["g0"] + o.end
        line = [a0, g["coord"], a1, g["coord"]] if g["horiz"] else [g["coord"], a0, g["coord"], a1]
        rec.update({"id": f"L{n}", "plan": g["plan"], "levels": g["levels"], "kind": o.kind,
                    "wall": [w.x1, w.y1, w.x2, w.y2], "wall_t": g["t"] * 1000, "line": line,
                    "sill": o.sill, "head": o.head, "h_above_head": g["h_above"] * 1000,
                    "text": {"bottom": f"{rec['bottom'][0]}-{rec['bottom'][1]}" if rec.get("bottom") else "-",
                             "top": "2-8" if rec.get("bottom") else "-",
                             "stirrups": (f"2L-{rec['stirrup']['dia']} @ {rec['stirrup']['s']:.0f}" if rec.get("stirrup") else "-")}})
        out.append(rec)
    return out
