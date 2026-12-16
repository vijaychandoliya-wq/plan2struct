"""Beam design to IS 456:2000 (flexure Annex G, shear cl 40, torsion cl 41, deflection cl 23.2.1)
with IS 13920:2016 ductile detailing (cl 6). Analysis results in kN, m; design in N, mm."""
from __future__ import annotations

import math

import numpy as np

from ..codes import flange as flg, is456, is13920
from . import roles
from .common import BAR_AREA, ceil_to, choose_bars, envelope, floor_to

LINK = 8
MIN_LINK_SPACING = 65      # practical minimum for concreting


def _moment_capacity(model):
    """is456.moment_capacity, or its Rust port (same numbers) when the frame runs on Rust."""
    if model.frame.solver == "rust":
        from ..analysis.frame3d import rust_core
        return rust_core().is456.moment_capacity
    return is456.moment_capacity


def _tension_req(mu: float, fck, fy, b, d, dc):
    """Required tension steel and any compression steel for moment mu (N.mm)."""
    if mu <= 0:
        return 0.0, 0.0
    r = is456.design_flexure(mu, fck, fy, b, d, dc)
    return r.ast, r.asc


def _top_extra(req, n_c, dia_c, b, cover, link):
    """Extra top bars at a support beyond the continuous ones: returns (n, dia) or (0, 0) or None."""
    have = n_c * BAR_AREA[dia_c]
    if have >= req - 1e-6:
        return 0, 0
    best = None
    for dia in (12, 16, 20, 25):
        if dia < dia_c - 4:
            continue
        n = math.ceil((req - have) / BAR_AREA[dia] - 1e-9)
        tot = n_c + n
        biggest = max(dia, dia_c)
        clear = (b - 2 * cover - 2 * link - n_c * dia_c - n * dia) / max(tot - 1, 1)
        if n > 4 or clear < max(biggest, 25):
            continue
        prov = n * BAR_AREA[dia]
        if best is None or (prov, n) < best[0]:
            best = ((prov, n), (n, dia))
    return best[1] if best else None


def _target_size(b, D, Lc, m_max, v_max, fck, fy, cover=30.0):
    """Section (b, D) in metres that keeps Mu <= 0.85 Mu,lim and tau_v <= 0.9 tau_c,max.
    Deepens up to 600 mm (or clear span/4 for short beams), then widens up to 400 mm."""
    q = is456.mu_lim(fck, fy, 1.0, 1.0)            # Mu,lim / (b d^2)
    tcm = is456.tau_c_max(fck)
    d_cap = max(min(600.0, max(Lc / 4, 400.0)), D) - cover - 16
    for bb in [b] + [w for w in (300.0, 350.0, 400.0) if w > b]:
        d_m = math.sqrt(m_max / (0.85 * q * bb))
        d_v = v_max / (0.9 * tcm * bb)
        d_req = max(d_m, d_v, D - cover - 16)
        if d_req <= d_cap + 1e-6 or bb == 400.0:
            D_new = min(max(D, ceil_to(d_req + cover + 16, 50)), 750.0)
            return {"b": max(b, bb) / 1000, "D": D_new / 1000}
    return {"b": b / 1000, "D": min(D + 50, 750.0) / 1000}



TOL = 0.01


SUNK_CLEARANCE = 50.0      # mm of beam left below the soffit of a sunk slab that frames into it


def _slab_sides(bm, model, level, sunk=False):
    """The slab panels on each side of a beam at its midpoint: {"lo": (panel, depth mm), "hi": ...}, where lo is
    the side of smaller coordinate across the beam. Wells (stairs, lifts) and cantilever slabs do not count, nor
    does a sunk slab (its flange is below the beam's compression zone) unless `sunk` asks for those too."""
    mx, my = (bm.x1 + bm.x2) / 2, (bm.y1 + bm.y2) / 2
    t_level = model.slab_t.get(level, 0.0)
    out = {}
    for p in model.scheme.panels:
        if p.kind != "slab" or (p.sunk and not sunk):
            continue
        t = (p.t if p.t is not None else t_level) * 1000
        if bm.horizontal:
            if not (p.x0 - TOL <= mx <= p.x1 + TOL):
                continue
            if abs(p.y0 - bm.y1) < TOL:
                out["hi"] = (p, t, p.y1 - p.y0)
            elif abs(p.y1 - bm.y1) < TOL:
                out["lo"] = (p, t, p.y1 - p.y0)
        else:
            if not (p.y0 - TOL <= my <= p.y1 + TOL):
                continue
            if abs(p.x0 - bm.x1) < TOL:
                out["hi"] = (p, t, p.x1 - p.x0)
            elif abs(p.x1 - bm.x1) < TOL:
                out["lo"] = (p, t, p.x1 - p.x0)
    return out


def _gross_inertia(bf, bw, Df, D):
    """Gross moment of inertia of a T section (flange bf x Df on top of a web bw x D), mm4."""
    a1, a2 = bw * D, (bf - bw) * Df
    y1, y2 = D / 2, Df / 2
    yc = (a1 * y1 + a2 * y2) / (a1 + a2)
    return bw * D ** 3 / 12 + a1 * (y1 - yc) ** 2 + (bf - bw) * Df ** 3 / 12 + a2 * (y2 - yc) ** 2


def _flange_section(key, bm, model, ends, support, Lc, b, D, d, role="floor"):
    """The T or L section a beam acts as in sagging (IS 456 cl 23.1.2), or None for a rectangle: {kind, bf, Df,
    l0, why}. The slab around the beam decides the kind; the beam's `flange` setting can switch it off or ask for
    an L where a T would fit, never claim a flange the slab geometry does not give."""
    want = getattr(bm, "flange", "auto")
    level = key.split(":")[0]
    if want == "none" or bm.group != "floor" or support == "cantilever" or role == "tie":
        return None
    sides = _slab_sides(bm, model, level)
    if not sides:
        return None
    kind = "T" if len(sides) == 2 else "L"
    if want == "L":
        kind = "L"
    elif want == "T" and kind == "L":
        kind = "L"                                      # a T was asked for, the slab is on one side only
    Df = min(t for _, t, _ in sides.values())
    # points of zero moment: 0.7 of the effective span between rigid ends (cl 23.1.2 note), the span itself when
    # both ends are pinned, 0.75 of it propped (zero at the pin and a quarter of the span from the fixed end)
    pins = sum(k == "pinned" for k in ends)
    l0 = (1.0 if pins == 2 else 0.75 if pins == 1 else 0.7) * (Lc + d)
    clear = {side: max(span * 1000 - b, 0.0) for side, (_, _, span) in sides.items()}
    if kind == "T":
        bf = flg.effective_flange("T", b, Df, l0, clear_left=clear.get("lo"), clear_right=clear.get("hi"))
    else:
        one = clear[min(clear, key=lambda k: clear[k])] if len(clear) == 1 else min(clear.values())
        bf = flg.effective_flange("L", b, Df, l0, clear_left=one)
    if bf <= b + 1e-6:
        return None
    return {"kind": kind, "bf": bf, "Df": Df, "l0": l0, "sides": len(sides)}


def _tension_req_flanged(mu: float, fck, fy, fl, b, d, dc):
    """Sagging steel (tension, compression) of a T or L section; never more steel in all than the web rectangle
    would take, since ignoring the flange is always safe."""
    if mu <= 0:
        return 0.0, 0.0
    f = flg.design_flexure_flanged(mu, fck, fy, fl["bf"], b, fl["Df"], d, dc)
    r = is456.design_flexure(mu, fck, fy, b, d, dc)
    if f.ast > r.ast + 1e-9 or f.ast + f.asc > r.ast + r.asc + 1e-9:     # just above the rectangle's limit
        return r.ast, r.asc
    return f.ast, f.asc


def _pattern_effect(key, res, cmb, sl, n, M_sag, M_hog):
    """What the live-load patterns of this beam's line did to its moments (kNm): the maxima over every
    combination with and without them. None when its line needed no patterns."""
    hit = res.patterns.for_key(key)
    if hit is None or not hit[0].patterns:
        return None
    line, span = hit
    hi0, lo0 = envelope([c for c in cmb if "pattern" not in c], sl)
    return {"line": line.line, "span": span + 1, "of": len(line.spans), "ratio": line.ratio,
            "patterns": [p["name"] for p in line.patterns],
            "sag": [float(max(hi0[:n].max(), 0.0)), float(M_sag.max() / 1e6)],
            "hog": [float(max((-lo0[:n]).max(), 0.0)), float(M_hog.max() / 1e6)]}


def design_beam(key: str, bm, e: int, model, res, cmb: list[dict], chain: dict | None = None) -> dict:
    """chain: for a beam span made of several pieces between columns (beam-on-beam nodes inside),
    {"sway": capacity shear from the column-face hinges (N), "Lc": clear span between columns (mm)}."""
    basis = model.project.basis
    lay = res.layout
    sl = lay.beam[e]
    xs = lay.xs[e]
    n = len(xs)
    hi, lo = envelope(cmb, sl)
    M_sag = np.maximum(hi[:n], 0) * 1e6
    M_hog = np.maximum(-lo[:n], 0) * 1e6
    V = np.maximum(np.abs(hi[n:2 * n]), np.abs(lo[n:2 * n])) * 1e3
    T = np.maximum(np.abs(hi[2 * n:]), np.abs(lo[2 * n:])) * 1e6
    g12 = (1.2 * (res.vec["DL"] + res.vec["LL"]))[sl][n:2 * n] * 1e3
    pattern = _pattern_effect(key, res, cmb, sl, n, M_sag, M_hog)

    fck, fy = basis.fck_beam, basis.fy
    cover = basis.cover_beam
    ends = model.end_kind.get(key, ("rigid", "rigid"))
    support = "cantilever" if "free" in ends else "simple" if "pinned" in ends else "continuous"
    bb, DD = bm.size(key.split(":")[0])
    b, D = bb * 1000, DD * 1000
    d = D - cover - LINK - 8
    dc = cover + LINK + 8
    Lc = (xs[-1] - xs[0]) * 1000
    checks, status = [], "ok"
    resize = None

    def fail(msg, action="deepen"):
        nonlocal status, resize
        status = "fail"
        resize = resize or action
        checks.append({"ok": False, "text": msg})

    # a slab dropped below the floor frames into the web at its own level: the beam must reach below its soffit
    level_name = key.split(":")[0]
    drop_need = 0.0
    for side_, (pn, t_mm, _) in _slab_sides(bm, model, level_name, sunk=True).items():
        if pn.sunk:
            drop_need = max(drop_need, pn.sunk * 1000 + t_mm + SUNK_CLEARANCE)
    if drop_need and D < drop_need - 1e-6:
        fail(f"sunk slab beside it: its soffit is {drop_need - SUNK_CLEARANCE:.0f} mm below the beam top, so the beam needs "
             f"at least {drop_need:.0f} mm overall ({SUNK_CLEARANCE:.0f} mm clear below the slab), has {D:.0f} mm")
    elif drop_need:
        checks.append({"ok": True, "text": f"sunk slab beside it: soffit {drop_need - SUNK_CLEARANCE:.0f} mm below the beam top, "
                       f"{D - drop_need + SUNK_CLEARANCE:.0f} mm of beam below it (at least {SUNK_CLEARANCE:.0f} mm)"})

    # torsion -> equivalent moment and shear (cl 41.4.2, 41.3.1)
    Tu = float(T.max())
    Mt = Tu * (1 + D / b) / 1.7 if Tu > 1e6 else 0.0
    tors = Mt > 0
    # equilibrium torsion (a slab hangs off the beam with no back-span to take its moment) cannot be redistributed;
    # compatibility torsion comes from the frame's own stiffness and is cracked away (cl 41.1)
    eq_t = model.eq_torque.get(e, 0.0)
    role, role_why = roles.resolve(bm, model.scheme.panels, hung=eq_t > 0)
    tors_kind = "equilibrium" if eq_t > 0 else "compatibility"
    if tors:
        why = ("a cantilever slab hangs on it with no back-span to carry its moment (equilibrium torsion, cl 41.1)"
               if eq_t > 0 else
               "it comes from the frame's own compatibility, with the torsional stiffness cracked to 0.10 GJ (cl 41.1)")
        checks.append({"ok": True, "text": (
            f"torsion Tu {Tu / 1e6:.1f} kNm, {why}; designed for equivalent shear Ve = Vu + 1.6 Tu/b and moment "
            f"Me = Mu + Tu (1 + D/b)/1.7, closed stirrups (IS 456 cl 41.3, 41.4, 26.5.1.7)"
            + (f"; {role} beam" if role == "spandrel" else ""))})

    fl = _flange_section(key, bm, model, ends, support, Lc, b, D, d, role)
    kf = is456.kf_flanged(b, fl["bf"]) if fl else 1.0
    mlim_rect = is456.mu_lim(fck, fy, b, d)
    mlim_sag = flg.mu_lim_flanged(fck, fy, fl["bf"], b, fl["Df"], d) if fl else mlim_rect
    sec = {"L": 0, "R": n - 1}
    top_req, bot_req, moments = {}, {}, {}
    for s, i in sec.items():
        moments[s] = (float(M_hog[i]), float(M_sag[i]))
    moments["M"] = (float(M_hog[1:-1].max()), float(M_sag[1:-1].max()))
    ast_rect_mid = ast_flanged_mid = None
    for s, (mh, ms) in moments.items():
        at, ac = _tension_req(mh + Mt if (mh > 0 or tors) else 0, fck, fy, b, d, dc)
        ms_t = ms + Mt if (ms > 0 or tors) else 0
        ab, ab_c = _tension_req(ms_t, fck, fy, b, d, dc)
        if s == "M" and fl:                              # the flange acts in sagging between the supports only
            ast_rect_mid = ab
            ab, ab_c = _tension_req_flanged(ms_t, fck, fy, fl, b, d, dc)
            ast_flanged_mid = ab
        top_req[s] = max(at, ab_c)
        bot_req[s] = max(ab, ac)
    # sagging moment in terms of the web rectangle, so that sizing and the section check see the flange's help
    ms_eq = {s: moments[s][1] * (mlim_rect / mlim_sag if (s == "M" and fl) else 1.0) for s in moments}

    a_min = max(is456.ast_min_beam(fy, b, d), is13920.beam_rho_min(fck, fy) * b * d)
    a_max = is13920.BEAM_RHO_MAX * b * d
    top_max_face = max(top_req["L"], top_req["R"])
    # IS 13920 cl 6.2.3: bottom at a face >= 1/2 top at that face; any section >= 1/4 of max top at faces
    bot_need = max(bot_req["L"], bot_req["R"], bot_req["M"], 0.5 * top_req["L"], 0.5 * top_req["R"],
                   0.25 * top_max_face, a_min)
    topc_need = max(0.25 * top_max_face, a_min, top_req["M"])
    for s in ("L", "R"):
        top_req[s] = max(top_req[s], a_min)

    bot = choose_bars(bot_need, b, cover, LINK, nmax=5)
    topc = choose_bars(topc_need, b, cover, LINK, dias=(12, 16, 20, 25), nmax=4)
    if bot is None or topc is None:
        fail("flexural steel does not fit in one layer; widen the beam", "widen")
        bot = bot or (5, 25)
        topc = topc or (2, 20)
    ext = {}
    for s in ("L", "R"):
        x = _top_extra(top_req[s], topc[0], topc[1], b, cover, LINK)
        if x is None:
            fail(f"support top steel at {s} end does not fit in one layer; widen the beam", "widen")
            x = (4, 25)
        ext[s] = x
    a_bot = bot[0] * BAR_AREA[bot[1]]
    a_topc = topc[0] * BAR_AREA[topc[1]]
    a_top = {s: a_topc + ext[s][0] * BAR_AREA.get(ext[s][1], 0) for s in ("L", "R")}
    for s in ("L", "R"):
        if a_top[s] > a_max or a_bot > a_max:
            fail(f"steel ratio above 2.5 % (IS 13920 cl 6.2.2) at {s}")
    for s, (mh, ms) in moments.items():
        mlim = mlim_sag if (s == "M" and fl and ms >= mh) else mlim_rect
        if max(mh, ms) + Mt > 1.5 * mlim:
            fail(f"moment {max(mh, ms) / 1e6:.0f} kNm well above Mu,lim {mlim / 1e6:.0f} kNm at {s}; deepen")

    # capacity-design shear, IS 13920 cl 6.3.3
    # hinge capacities with the provided steel (doubly reinforced, strain compatibility)
    m_cap = _moment_capacity(model)
    # a pinned end or a free tip has no moment capacity to develop, so it adds nothing to the sway shear
    cap = {s: (m_cap(a_top[s], a_bot, fck, fy, b, d, dc),
               m_cap(a_bot, a_top[s], fck, fy, b, d, dc)) if k == "rigid" else (0.0, 0.0)
           for s, k in zip(("L", "R"), ends)}
    sway = is13920.CAPACITY_SHEAR_FACTOR * max(cap["L"][0] + cap["R"][1], cap["L"][1] + cap["R"][0]) / Lc
    if chain is not None:
        sway = chain["sway"]
    v_end = max(V[0], abs(g12[0]) + sway, V[-1], abs(g12[-1]) + sway)
    x2d = 2 * d / 1000 + xs[0]
    g_mid = float(np.interp(x2d, xs, np.abs(g12))) if xs[-1] - xs[0] > 4 * d / 1000 else abs(g12[0])
    v_mid = max(float(V[1:-1].max()), g_mid + sway)

    stir = {}
    for zone, vu, pt_ast in (("end", v_end, max(a_top["L"], a_top["R"])), ("mid", v_mid, a_bot)):
        ve = vu + (1.6 * Tu / b if tors else 0.0)
        tv = ve / (b * d)
        tcm = is456.tau_c_max(fck)
        pt = 100 * pt_ast / (b * d)
        tc = is456.tau_c(pt, fck)
        if tv > tcm:
            fail(f"shear stress {tv:.2f} N/mm2 exceeds tau_c,max {tcm:.2f} in {zone} zone; enlarge section", "deepen")
            stir[zone] = {"dia": 10, "legs": 2, "s": 75, "tv": tv, "tc": tc}
            continue
        done = None
        fys = is456.stirrup_fy(fy)                                      # cl 40.4: links at most 415 N/mm2
        for dia in (8, 10, 12):
            asv = 2 * BAR_AREA[dia]
            if tors:
                b1 = b - 2 * (cover + dia) - 16
                d1 = D - 2 * (cover + dia) - 16
                s_t = asv / (Tu / (b1 * d1 * 0.87 * fys) + vu / (2.5 * d1 * 0.87 * fys))
                s_m = 0.87 * fys * asv / ((tv - tc) * b) if tv > tc else math.inf
                s_det = min(b1 + 2 * dia, (b1 + d1 + 4 * dia) / 4, 300)       # cl 26.5.1.7
                s = min(s_t, s_m, s_det, 0.87 * fys * asv / (0.4 * b))
            else:
                s, _ = is456.stirrup_spacing(vu, fck, fy, b, d, pt, asv)
            if zone == "end":
                s = min(s, is13920.beam_end_hoop_spacing(d, min(bot[1], topc[1])))
            else:
                s = min(s, is13920.beam_mid_hoop_spacing(d))
            s = floor_to(s, 5)
            if s >= MIN_LINK_SPACING:
                done = {"dia": dia, "legs": 2, "s": s, "tv": tv, "tc": tc}
                break
        if done is None:
            fail(f"stirrups closer than {MIN_LINK_SPACING} mm needed in {zone} zone; enlarge section")
            done = {"dia": 12, "legs": 2, "s": MIN_LINK_SPACING, "tv": tv, "tc": tc}
        stir[zone] = done

    flange = None
    if fl:
        i_rect, i_t = b * D ** 3 / 12, _gross_inertia(fl["bf"], b, fl["Df"], D)
        flange = {**fl, "bw": b, "ast_flanged": ast_flanged_mid, "ast_rect": ast_rect_mid, "mu_lim": [mlim_rect / 1e6, mlim_sag / 1e6],
                  "I_web": i_rect, "I_flanged": i_t, "stiffness_ratio": i_t / i_rect, "kf": kf}
        checks.append({"ok": True, "text": (
            f"{fl['kind']}-beam in sagging: flange {fl['bf']:.0f} x {fl['Df']:.0f} mm, l0 = {fl['l0']:.0f} mm "
            f"(IS 456 cl 23.1.2); midspan tension steel {flange['ast_flanged']:.0f} mm2 against {ast_rect_mid:.0f} mm2 "
            f"as a rectangle; gross stiffness x{flange['stiffness_ratio']:.2f} with the flange (frame analysed "
            "with the web section)")})
    if pattern:
        def vs(a, b):                                    # "(+4 % on all spans loaded)", only where there is a moment to compare
            return f" ({100 * (b / a - 1):+.0f} % on all spans loaded)" if a >= 0.5 else ""
        sag, hog = pattern["sag"], pattern["hog"]
        checks.append({"ok": True, "text": (
            f"live-load patterns, span {pattern['span']} of {pattern['of']} (IS 456 cl 22.4.1): imposed load is "
            f"{pattern['ratio']:.2f} x dead; sagging {sag[1]:.0f} kNm{vs(sag[0], sag[1])}, hogging "
            f"{hog[1]:.0f} kNm{vs(hog[0], hog[1])}")})
    # deflection, cl 23.2.1 (frame beams continuous at columns)
    pt_mid = 100 * a_bot / (b * d)
    pc_mid = 100 * a_topc / (b * d)
    ok, act, allow = is456.span_depth_ok(Lc + d, d, support, pt_mid, max(bot_req["M"], 1.0), a_bot, fy, pc_mid, kf)
    label = {"continuous": "", "simple": ", simply supported", "cantilever": ", cantilever"}[support]
    if fl:
        label += f", flange factor {kf:.2f}"
    checks.append({"ok": bool(ok), "text": f"span/d {act:.1f} <= {allow:.1f} (IS 456 cl 23.2.1{label})"})
    if not ok:
        fail("span/depth limit exceeded", "deepen")
    # IS 13920 geometry
    if b < is13920.MIN_BEAM_WIDTH:
        fail(f"width {b:.0f} < 200 mm (IS 13920 cl 6.1.2)", "widen")
    if b / D < 0.3:
        checks.append({"ok": False, "text": f"b/D {b / D:.2f} < 0.3 (IS 13920 cl 6.1.1)"})
    Lframe = chain["Lc"] if chain else Lc
    if D > Lframe / 4:
        checks.append({"ok": False, "warn": True, "text": f"depth {D:.0f} > clear span/4 = {Lframe / 4:.0f} (IS 13920 cl 6.1.3); deep-beam effects ignored"})
    ld = is456.development_length(max(bot[1], topc[1]), fy, basis.fck_column)
    if "free" in ends:
        checks.append({"ok": True, "text": f"cantilever: top bars run to the tip and are anchored Ld = {ld:.0f} mm "
                                           "into the support"})
    else:
        checks.append({"ok": True, "text": f"anchorage into exterior columns Ld + 10db = {ld + 10 * max(bot[1], topc[1]):.0f} mm (IS 13920 cl 6.2.5)"})
    if "pinned" in ends:
        pin = " and ".join(s for s, k in zip(("start", "far"), ends) if k == "pinned")
        # cl 26.2.3.3(a): one third of the positive steel of a simple member runs into the support, Ld/3 past
        # the face (VERIFY the clause number and the fraction against the printed code)
        checks.append({"ok": True, "text": f"pinned at the {pin} end: no moment is carried into that support; one "
                                           f"third of the bottom bars run Ld/3 = {ld / 3:.0f} mm past its face "
                                           "(IS 456 cl 26.2.3.3)"})

    def bars(nd):
        return f"{nd[0]}-{nd[1]}" if nd and nd[0] else "-"

    return {
        "key": key, "id": bm.id, "level": key.split(":")[0], "line": bm.line, "group": bm.group,
        "role": role, "role_why": role_why, "torsion_kind": tors_kind if tors else None,
        "ends": list(ends), "support": support, "pattern": pattern, "flange": flange,
        "b": b, "D": D, "d": d, "L": model.frame.length(e) * 1000, "Lc": Lc,
        "x1": bm.x1, "y1": bm.y1, "x2": bm.x2, "y2": bm.y2,
        "Mu": {s: {"hog": moments[s][0] / 1e6, "sag": moments[s][1] / 1e6} for s in moments},
        "Vu": {"end": v_end / 1e3, "mid": v_mid / 1e3, "analysis": float(V.max()) / 1e3, "sway": sway / 1e3},
        "Tu": Tu / 1e6,
        "req": {"top_L": top_req["L"], "top_R": top_req["R"], "top_M": top_req["M"], "bot": bot_need, "min": a_min},
        "bottom": list(bot), "top_cont": list(topc), "top_L": list(ext["L"]), "top_R": list(ext["R"]),
        "prov": {"bot": a_bot, "top_L": a_top["L"], "top_R": a_top["R"], "top_cont": a_topc},
        "text": {"bottom": bars(bot), "top_cont": bars(topc), "top_L": bars(ext["L"]), "top_R": bars(ext["R"]),
                 "stir_end": f"2L-{stir['end']['dia']} @ {stir['end']['s']:.0f}",
                 "stir_mid": f"2L-{stir['mid']['dia']} @ {stir['mid']['s']:.0f}"},
        "stirrups": stir, "end_zone": 2 * d, "cap": {s: [c / 1e6 for c in cap[s]] for s in cap},
        "util": float(max([top_req[s] / a_top[s] for s in ("L", "R")] + [topc_need / a_topc, bot_need / a_bot])),
        # how hard the section works: > 1 means doubly reinforced or shear near the tau_c,max ceiling
        "section_util": float(max((max(max(moments[s][0], ms_eq[s]) for s in moments) + Mt) / is456.mu_lim(fck, fy, b, d),
                                  max(st["tv"] for st in stir.values()) / (0.9 * is456.tau_c_max(fck)))),
        "checks": checks, "status": status, "torsion": tors,
        "resize": _at_least_depth((_target_size(b, D, Lc, max(max(moments[s][0], ms_eq[s]) for s in moments) + Mt,
                                max(v_end, v_mid) + (1.6 * Tu / b if tors else 0.0), fck, fy) if resize != "widen"
                   else {"b": min(b + 50, 400.0) / 1000 if b < 400 else b / 1000,
                         "D": D / 1000 if b < 400 else min(D + 50, 750.0) / 1000}) if resize else None, drop_need),
    }


def _at_least_depth(target, need_mm):
    """A resize target kept deep enough for the sunk slabs beside the beam (to the next 50 mm)."""
    if target is None or not need_mm:
        return target
    return {**target, "D": max(target["D"], min(ceil_to(need_mm, 50), 750.0) / 1000)}


def design_beams(model, res, cmb) -> dict:
    out = {}
    bid = {bm.id: bm for bm in model.scheme.beams}
    for key, e in model.beam_el.items():
        out[key] = design_beam(key, bid[key.split(":")[1]], e, model, res, cmb)
    # spans with beam-on-beam nodes inside: capacity shear from the hinges at the column faces only
    cols = {(round(c.x, 3), round(c.y, 3)): c for c in model.scheme.columns}
    lines = {}
    for key, d in out.items():
        lines.setdefault((d["level"], d["line"]), []).append(key)
    for (lvl, line), keys in lines.items():
        keys.sort(key=lambda k: (out[k]["x1"], out[k]["y1"]))
        chain = []
        for k in keys:
            chain.append(k)
            end = (round(out[k]["x2"], 3), round(out[k]["y2"], 3))
            if end in cols or k == keys[-1]:
                start = (round(out[chain[0]]["x1"], 3), round(out[chain[0]]["y1"], 3))
                if len(chain) > 1 and start in cols and end in cols:
                    horiz = abs(out[k]["y1"] - out[k]["y2"]) < 1e-6
                    half = lambda c: (c.b if horiz else c.d) / 2
                    Lc = (sum(out[c]["L"] for c in chain) - 1000 * (half(cols[start]) + half(cols[end])))
                    a, z = out[chain[0]], out[chain[-1]]
                    sway = is13920.CAPACITY_SHEAR_FACTOR * 1e6 * max(a["cap"]["L"][0] + z["cap"]["R"][1],
                                                                     a["cap"]["L"][1] + z["cap"]["R"][0]) / Lc
                    for c in chain:
                        out[c] = design_beam(c, bid[c.split(":")[1]], model.beam_el[c], model, res, cmb,
                                             {"sway": sway, "Lc": Lc})
                        out[c]["chain"] = chain
                chain = []
    return out
