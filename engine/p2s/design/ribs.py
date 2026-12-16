"""Ribbed (joist) and waffle slabs, IS 456:2000 cl 30 (and cl 31.1 for a waffle that rests on columns).

A **ribbed** slab is a one-way slab of T-ribs under a thin topping; a **waffle** slab has ribs in both directions
(square grid). Either is analysed like the solid slab it replaces (cl 30.2: "the methods given in Section 3 for solid
slabs"), per metre width, and the moments and shears are then taken by the rib: M_rib = m x spacing.

* Size and position of ribs (cl 30.5): rib width at least 65 mm, spacing at most 1.5 m, depth below the topping at most
  4 x the rib width. The topping at least 50 mm and a tenth of the clear rib spacing is practice (BS 8110), not IS 456.
* Sagging: a T section (cl 23.1.2 effective flange, Annex G-2.2 flexure, codes/flange.py), the spacing capping the flange.
* Hogging: the flange is in tension, so the section is the rib alone (a rectangle bw wide, compression at the soffit).
  Where the support moment is more than the rib can carry singly reinforced, the rib is made **solid** (a solid band along
  the support, as the standard's "solid concrete" at supports) over the length where the moment exceeds the rib's capacity,
  and the top bars are designed on the full width there.
* Shear (cl 30.3, 40): the rib width, stress tau_v = V / (bw d) against Table 19 at the rib's own steel; vertical links
  between tau_c and tau_c,max (cl 40.4). The factor k of cl 40.2.1.1 is for solid slabs and is not applied.
* Deflection (cl 30.4): span/depth as for a flanged beam (cl 23.2.1, Fig 6 flange factor on bw/bf).
* Reinforcement (cl 30.7): at least half of the bottom bars run into the support; a continuous slab designed as simply
  supported gets one quarter of the span steel over the support, one tenth of the span long; side cover 10 mm with
  permanent blocks (not drawn). The topping is solid concrete: mesh by cl 26.3.3 and 26.5.2.1.

Units: N, mm, N/mm2 unless a name says kN or m. Moments passed in are per metre width, N.mm/m."""
from __future__ import annotations

import math

from ..codes import flange, is456
from .common import BAR_AREA, ceil_to, choose_bars, slab_bars

RIB_TYPES = {"slab.ribbed": "oneway", "slab.waffle": "waffle", "slab.waffle_flat": "waffle"}
DEFAULTS = {"oneway": {"bw": 150.0, "s": 600.0, "df": 60.0, "block": 0.0},
            "waffle": {"bw": 150.0, "s": 900.0, "df": 75.0, "block": 0.0}}
MIN_BW = 65.0               # cl 30.5
MAX_SPACING = 1500.0        # cl 30.5
MAX_DEPTH_RATIO = 4.0       # cl 30.5: depth below the topping at most four times the rib width
MIN_TOPPING = 50.0          # mm, practice (BS 8110): at least this and a tenth of the clear rib spacing
LINK = 6                    # mm, rib links
BOTTOM_DIAS = (12, 16, 20, 25)
TOP_DIAS = (10, 12, 16, 20)
MESH_DIAS = (6, 8)


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def from_params(kind: str, params: dict | None) -> dict:
    """The rib of a panel: the user's `bw`, `s`, `Df`, `block` and `head` (None = the engine's value) over the defaults.
    `head` is the side of the square solid head round a column, mm (None = chosen by the punching check)."""
    p = params or {}
    r = {"kind": kind, **DEFAULTS[kind]}
    for key, src in (("bw", "bw"), ("s", "s"), ("df", "Df"), ("block", "block")):
        v = _num(p.get(src))
        if v is not None:
            r[key] = v
    r["head"] = _num(p.get("head"))
    return r


# ------------------------------------------------------------------------------------ geometry, weight, stiffness
def void_fraction(rib: dict) -> float:
    """Share of the plan area, below the topping, that is a void or a block: one way, the space between the ribs;
    both ways, the square pockets."""
    g = max(0.0, (rib["s"] - rib["bw"]) / rib["s"])
    return g if rib["kind"] == "oneway" else g * g


def equiv_depth(rib: dict, D: float) -> float:
    """Depth of solid concrete with the same volume per m2, mm: topping plus the ribs."""
    return rib["df"] + (D - rib["df"]) * (1.0 - void_fraction(rib))


def self_weight(rib: dict, D: float, rcc: float = 25.0) -> float:
    """Self-weight of the slab, kN/m2 of plan: concrete of the topping and ribs plus permanent filler blocks."""
    w = rcc * equiv_depth(rib, D) / 1000.0
    if rib["kind"] == "oneway" and rib["block"] > 0:
        w += rib["block"] * (D - rib["df"]) / 1000.0 * void_fraction(rib)
    return w


def head_weight(rib: dict, D: float, area: float, head: float, rcc: float = 25.0) -> float:
    """Extra dead load of the solid heads of a waffle on columns, kN/m2 over a panel of `area` m2: each panel holds a
    quarter of each of its four heads (a square of side `head` m), which are solid where the slab otherwise has pockets."""
    if area <= 0 or head <= 0:
        return 0.0
    return rcc * (D - rib["df"]) / 1000.0 * void_fraction(rib) * head * head / area


def default_head(short_span: float) -> float:
    """Side of the solid head of a waffle on columns when the user set none and the punching search has not changed it, m:
    a third of the panel's shorter side, as the drop panel of cl 31.2.2, to 100 mm."""
    return math.ceil(short_span / 3.0 / 0.1 - 1e-9) * 0.1


def _tee_inertia(bw: float, bf: float, df: float, D: float) -> float:
    """Second moment of area of a T section about its own centroid, mm4."""
    a1, a2 = bf * df, bw * (D - df)
    y1, y2 = df / 2.0, df + (D - df) / 2.0
    yc = (a1 * y1 + a2 * y2) / (a1 + a2)
    return bf * df ** 3 / 12 + a1 * (y1 - yc) ** 2 + bw * (D - df) ** 3 / 12 + a2 * (y2 - yc) ** 2


def stiff_depth(rib: dict, D: float) -> float:
    """Thickness of the solid slab with the same gross stiffness per metre width, mm (for a waffle on columns, whose strips
    and column stiffness ratio use it)."""
    i_m = _tee_inertia(rib["bw"], rib["s"], rib["df"], D) * 1000.0 / rib["s"]
    return (12.0 * i_m / 1000.0) ** (1.0 / 3.0)


def geometry(rib: dict, D: float) -> list[tuple[bool, str]]:
    """The rules of cl 30.5 for the rib dimensions at overall depth D, as (ok, text)."""
    bw, s, df = rib["bw"], rib["s"], rib["df"]
    clear = s - bw
    top = max(MIN_TOPPING, clear / 10.0)
    return [
        (bw >= MIN_BW - 1e-9, f"rib width {bw:.0f} mm, at least {MIN_BW:.0f} mm (cl 30.5)"),
        (s <= MAX_SPACING + 1e-9 and s > bw, f"rib spacing {s:.0f} mm, at most {MAX_SPACING:.0f} mm (cl 30.5)"),
        (D - df <= MAX_DEPTH_RATIO * bw + 1e-9,
         f"rib depth {D - df:.0f} mm below the topping, at most {MAX_DEPTH_RATIO:g} x the rib width = {MAX_DEPTH_RATIO * bw:.0f} mm (cl 30.5)"),
        (df >= top - 1e-9, f"topping {df:.0f} mm, at least {top:.0f} mm (50 mm and a tenth of the clear spacing {clear:.0f} mm: practice, BS 8110)"),
    ]


def can_deepen(rib: dict, D: float) -> bool:
    """Whether a deeper slab (25 mm more) still keeps the rib within cl 30.5."""
    return D + 25 - rib["df"] <= MAX_DEPTH_RATIO * rib["bw"] + 1e-9


# --------------------------------------------------------------------------------------------- one direction
def _bars(area: float, bw: float, cover: float, dias, nmin: int = 2, nmax: int = 4):
    return choose_bars(area, bw, cover, LINK, dias=dias, nmin=nmin, nmax=nmax)


def design_direction(rib: dict, D: float, span: float, support: str, m_mid: float, m_sup: float, v: float, w: float,
                     fck: float, fy: float, cover: float, d_offset: float = 0.0, top_both: bool = True) -> dict:
    """One direction of ribs. `span` mm centre to centre, `support` "simple" or "continuous" (cl 23.2.1), m_mid and m_sup the
    sagging and hogging design moments per metre width (N.mm/m), v the shear per metre at the support (N/m), w the factored
    load (N/mm2). `d_offset` lowers the bars (the second direction of a waffle sits on the first). Returns the bars, the
    solid band if any, the links, and the checks."""
    bw, s, df = rib["bw"], rib["s"], rib["df"]
    k = s / 1000.0
    M_mid, M_sup, V = m_mid * k, m_sup * k, v * k            # per rib: N.mm, N
    wr = w * s                                              # N/mm along a rib
    l0 = span if support == "simple" else 0.7 * span
    bf = flange.effective_flange("T", bw, df, l0, clear_left=s - bw, clear_right=s - bw)
    checks: list[dict] = []
    fail = False
    need = False                                            # a deeper slab helps

    def note(ok, text, deeper=True):
        nonlocal fail, need
        checks.append({"ok": bool(ok), "text": text})
        if not ok:
            fail = True
            need = need or (deeper and can_deepen(rib, D))

    # ---- sagging: T rib
    sg = sagging_bars(rib, D, M_mid, bf, fck, fy, cover, d_offset)
    d, bottom = sg["d"], sg["bottom"]
    if sg["error"]:
        note(False, sg["error"])
        if bottom is None and d <= df:
            return {"fail": True, "need": need, "checks": checks, "d": d, "bf": bf, "bottom": None, "top": None, "band": None,
                    "links": None, "Mu_mid": M_mid, "Mu_sup": M_sup, "V": V, "support": support, "span": span, "areas": {}}
    if bottom is not None:
        note(True, f"sagging {M_mid / 1e6:.1f} kNm per rib ({m_mid / 1e6:.2f} kNm/m x {s:.0f} mm): T rib, flange {bf:.0f} mm, d {d:.0f} mm, "
                   f"{bottom['n']}-{bottom['dia']} bottom bars ({bottom['area']:.0f} of {bottom['req']:.0f} mm2 needed)")

    # ---- hogging at the supports: the rib alone, or a solid band
    top, band = None, None
    if M_sup > 0:
        cap = is456.mu_lim(fck, fy, bw, d)
        if M_sup <= cap:
            req = max(is456.ast_singly(M_sup, fck, fy, bw, d), 0.85 * bw * d / fy)
            got = _bars(req, bw, cover, TOP_DIAS)
            if got is None:
                note(False, f"{req:.0f} mm2 of top steel does not fit one layer in a {bw:.0f} mm rib")
            else:
                n, dt = got
                top = {"n": n, "dia": dt, "area": n * BAR_AREA[dt], "req": req}
                note(True, f"hogging {M_sup / 1e6:.1f} kNm per rib: rectangular rib {bw:.0f} mm wide, {n}-{dt} top bars "
                           f"({top['area']:.0f} of {req:.0f} mm2)")
        else:
            # more than the rib alone takes: a solid band, designed as a solid slab of the full depth
            a, b, c = wr / 2.0, -V, M_sup - cap
            q = b * b - 4 * a * c
            x = (V - math.sqrt(max(q, 0.0))) / wr if q >= 0 and wr > 0 else 0.3 * span
            if q < 0:
                x = 0.3 * span
            length = ceil_to(x + 100.0, 50.0)
            ds = D - cover - 5.0
            rs = is456.design_flexure(m_sup, fck, fy, 1000.0, ds, cover + 5.0)
            need_a = max(rs.ast, is456.slab_min_steel(fy, 1000.0, D))
            bars = slab_bars(need_a, min(3 * ds, 300.0), dias=(10, 12, 16))
            band_ok = (not rs.doubly) and bars is not None and length <= 0.3 * span + 1e-9
            band = {"length": length, "bars": None if bars is None else f"{bars[0]} @ {bars[1]:.0f}",
                    "dia": None if bars is None else bars[0], "spacing": None if bars is None else bars[1],
                    "area_per_m": need_a, "from_face": x}
            note(band_ok, f"hogging {M_sup / 1e6:.1f} kNm per rib is over what the rib carries alone ({cap / 1e6:.1f} kNm): a solid band "
                          f"{length:.0f} mm long from each support face, top bars {band['bars']} as a solid slab"
                 + ("" if band_ok else " (does not work: the band would be over 0.3 x the span or needs compression steel)"))
    elif support == "continuous" or top_both:
        # a support the analysis treats as free of moment still gets one quarter of the span steel (cl 30.7(b))
        if bottom is not None:
            req = 0.25 * bottom["area"]
            got = _bars(req, bw, cover, TOP_DIAS, nmin=1, nmax=2)
            if got is not None:
                n, dt = got
                top = {"n": n, "dia": dt, "area": n * BAR_AREA[dt], "req": req, "nominal": True}
                checks.append({"ok": True, "text": f"nominal top bars at the supports, {n}-{dt}: a quarter of the span steel, one tenth of "
                                                   f"the span into the slab (cl 30.7(b))"})

    # ---- shear
    links = None
    if bottom is not None:
        pt = 100.0 * 0.5 * bottom["area"] / (bw * d)         # half of the bottom bars reach the support (cl 30.7(a))
        tc = is456.tau_c(pt, fck)
        tv = V / (bw * d)
        tmax = is456.tau_c_max(fck)
        if tv <= tc:
            note(True, f"shear {tv:.2f} N/mm2 on the rib ({V / 1e3:.1f} kN) within tau_c {tc:.2f}: no links needed (cl 40.2.1, 30.3)")
        elif tv > tmax:
            note(False, f"shear {tv:.2f} N/mm2 on the rib is over tau_c,max {tmax:.2f} (cl 40.2.3)")
        else:
            asv = 2 * BAR_AREA[LINK]
            sp, _ = is456.stirrup_spacing(V, fck, fy, bw, d, pt, asv)
            sp = max(min(sp, 300.0), 0.0)
            sp = math.floor(sp / 25.0) * 25.0
            dia_l = LINK
            if sp < 75:
                dia_l = 8
                asv = 2 * BAR_AREA[8]
                sp, _ = is456.stirrup_spacing(V, fck, fy, bw, d, pt, asv)
                sp = math.floor(max(min(sp, 300.0), 0.0) / 25.0) * 25.0
            if sp < 75:
                note(False, f"shear {tv:.2f} N/mm2 on the rib needs links closer than 75 mm: widen the rib or deepen the slab")
            else:
                vc = tc * bw * d
                zone = (V - vc) / wr if wr > 0 else span / 2
                links = {"dia": dia_l, "legs": 2, "spacing": sp, "zone": min(max(zone, 0.0) + d, span / 2.0)}
                note(True, f"shear {tv:.2f} N/mm2 on the rib ({V / 1e3:.1f} kN) over tau_c {tc:.2f}: {dia_l} mm 2-legged links @ {sp:.0f} mm "
                           f"for {links['zone']:.0f} mm from each support (cl 40.4)")

    # ---- deflection (cl 30.4: span/depth of a flanged beam)
    if bottom is not None:
        pt_def = 100.0 * bottom["area"] / (bw * d)
        ok, act, allow = is456.span_depth_ok(span, d, support, pt_def, bottom["req"], bottom["area"], fy,
                                             kf=is456.kf_flanged(bw, bf))
        note(ok, f"span/d {act:.1f} <= {allow:.1f} (cl 30.4, 23.2.1: {support}, flanged-beam factor {is456.kf_flanged(bw, bf):.2f} "
                 f"for bw/bf {bw / bf:.2f})")

    areas = {}
    if bottom is not None:
        areas["mid"] = bottom["area"] / k
    if top is not None:
        areas["sup"] = top["area"] / k
    elif band is not None:
        areas["sup"] = band["area_per_m"]
    return {"fail": fail, "need": need, "checks": checks, "d": d, "bf": bf, "bottom": bottom, "top": top, "band": band,
            "links": links, "Mu_mid": M_mid, "Mu_sup": M_sup, "V": V, "support": support, "span": span, "areas": areas}


def sagging_bars(rib: dict, D: float, M: float, bf: float, fck: float, fy: float, cover: float, d_offset: float = 0.0) -> dict:
    """Bottom bars of a T rib for a sagging moment M (N.mm per rib): the fewest bars of one diameter in one layer, the
    effective depth settled on the diameter chosen. Minimum steel 0.85 bw d / fy as for a beam (cl 26.5.1.1(a)).
    Returns {"bottom": {n, dia, area, req} or None, "d", "error": text or None}."""
    bw, df = rib["bw"], rib["df"]
    dia, bottom, err = 16, None, None
    for _ in range(3):
        d = D - cover - LINK - dia / 2.0 - d_offset
        if d <= df:
            return {"bottom": None, "d": d, "error": f"depth {D:.0f} mm leaves no rib below a {df:.0f} mm topping"}
        r = flange.design_flexure_flanged(M, fck, fy, bf, bw, df, d, d_comp=cover + LINK + 8.0) if M > 0 else None
        req = max(r.ast if r else 0.0, 0.85 * bw * d / fy)
        err = None
        if r is not None and r.doubly:
            err = (f"sagging moment {M / 1e6:.1f} kNm per rib is more than the T rib carries without compression steel "
                   f"(Mu,lim {r.mu_lim / 1e6:.1f} kNm)")
        got = _bars(req, bw, cover, BOTTOM_DIAS)
        if got is None:
            return {"bottom": None, "d": d, "error": err or f"{req:.0f} mm2 of bottom steel does not fit one layer in a {bw:.0f} mm rib"}
        n, new = got
        bottom = {"n": n, "dia": new, "area": n * BAR_AREA[new], "req": req}
        if new == dia:
            break
        dia = new
    d = D - cover - LINK - bottom["dia"] / 2.0 - d_offset
    return {"bottom": bottom, "d": d, "error": err}


def strip_positive(rib: dict, D: float, m: float, span: float, fck: float, fy: float, cover: float, d_offset: float = 0.0) -> dict:
    """The sagging steel of a design strip of a waffle on columns for m kN.m per metre: bars per rib, in the shape of
    flatslab.steel (areas per metre of strip width, so the strips' mean and the schedules read it the same way)."""
    k = rib["s"] / 1000.0
    bf = flange.effective_flange("T", rib["bw"], rib["df"], 0.7 * span, clear_left=rib["s"] - rib["bw"], clear_right=rib["s"] - rib["bw"])
    sg = sagging_bars(rib, D, abs(m) * 1e6 * k, bf, fck, fy, cover, d_offset)
    b = sg["bottom"]
    if b is None:
        return {"M": float(m), "d": float(sg["d"]), "req": 0.0, "min": 0.0, "dia": 0, "s": float(rib["s"]), "area": 0.0, "n": 0,
                "spec": "-", "ok": False, "rib": True, "bf": float(bf), "error": sg["error"]}
    a_min = 0.85 * rib["bw"] * sg["d"] / fy
    return {"M": float(m), "d": float(sg["d"]), "req": float(b["req"] / k), "min": float(a_min / k), "dia": b["dia"], "s": float(rib["s"]),
            "area": float(b["area"] / k), "n": b["n"], "spec": f"{b['n']}-{b['dia']} per rib", "ok": sg["error"] is None, "rib": True,
            "bf": float(bf), "error": sg["error"]}


def head_edge_check(rib: dict, D: float, m_neg: float, ln: float, a: float, fck: float, fy: float, cover: float) -> dict:
    """The ribs just outside a solid head carry the column strip's hogging moment, which has fallen off from its value at the
    support. `m_neg` kN.m per metre at the support face, `ln` mm clear span, `a` mm from the support face to the edge of the head.
    The moment is taken to fall linearly to zero over a quarter of the clear span (practice; the point of contraflexure of the
    direct design method's strips is not located), then taken by a rectangular rib bw wide with its own top bars."""
    k = rib["s"] / 1000.0
    L_d = 0.25 * ln
    frac = max(0.0, 1.0 - max(a, 0.0) / L_d) if L_d > 0 else 0.0
    M = abs(m_neg) * k * 1e6 * frac
    d = D - cover - LINK - 8.0
    cap = is456.mu_lim(fck, fy, rib["bw"], d)
    req = max(is456.ast_singly(min(M, cap), fck, fy, rib["bw"], d), 0.85 * rib["bw"] * d / fy) if M > 0 else 0.0
    got = _bars(req, rib["bw"], cover, TOP_DIAS, nmin=1) if req > 0 else None
    return {"M": M / 1e6, "frac": frac, "cap": cap / 1e6, "ok": bool(M <= cap and (req == 0 or got is not None)),
            "bars": None if got is None else f"{got[0]}-{got[1]}", "a": float(a)}


def topping(rib: dict, wu: float, fck: float, fy: float, cover: float) -> dict:
    """The mesh in the topping, both ways: the slab spans the clear distance between ribs, continuous over them (moment
    w l2 / 12 per metre), minimum steel 0.12 % (cl 26.5.2.1), spacing at most min(3d, 300) mm (cl 26.3.3(b)). wu kN/m2."""
    df, clear = rib["df"], rib["s"] - rib["bw"]
    d = df - cover - 3.0
    mu = (wu * 1e-3) * clear ** 2 / 12.0 * 1000.0                  # N.mm per metre
    a_min = is456.slab_min_steel(fy, 1000.0, df)
    if d <= 5:
        return {"ok": False, "text": f"topping {df:.0f} mm is too thin for {cover:.0f} mm cover", "bars": None}
    try:
        a_req = is456.ast_singly(mu, fck, fy, 1000.0, d)
    except ValueError:
        return {"ok": False, "text": f"topping {df:.0f} mm cannot carry {mu / 1e6:.2f} kNm/m between the ribs", "bars": None}
    area = max(a_req, a_min)
    got, s_max = None, min(3 * d, 300.0)
    for dia in MESH_DIAS:                                         # the lightest mesh that holds the code's spacing (75 mm at the closest)
        sp = max(75.0, math.floor(min(1000.0 * BAR_AREA[dia] / area, s_max) / 25.0 + 1e-9) * 25.0)
        if sp <= s_max + 1e-9 and 1000.0 * BAR_AREA[dia] / sp >= area - 1e-9:
            got = (dia, sp, 1000.0 * BAR_AREA[dia] / sp)
            break
    if got is None:
        return {"ok": False, "text": f"no mesh of {MESH_DIAS[0]} to {MESH_DIAS[-1]} mm bars gives {area:.0f} mm2/m at {s_max:.0f} mm", "bars": None}
    dia, sp, prov = got
    return {"ok": True, "bars": f"{dia} @ {sp:.0f}", "dia": dia, "spacing": sp, "area": prov, "d": d, "Mu": mu / 1e6,
            "text": f"topping {df:.0f} mm spans {clear:.0f} mm between ribs ({mu / 1e6:.2f} kNm/m): {dia} mm @ {sp:.0f} mm mesh both ways "
                    f"({prov:.0f} of {area:.0f} mm2/m; minimum {a_min:.0f})"}


# ------------------------------------------------------------------------------------------- a whole panel
def _label(r: dict) -> str:
    out = ""
    if r.get("bottom"):
        out = f"{r['bottom']['n']}-{r['bottom']['dia']} per rib"
    return out or "-"


def design_panel(rib: dict, D: float, lx: float, ly: float, one_way: bool, ld: int, sd: int, m: dict, vu: float, wu: float,
                 basis, cant: dict | None = None, short_is_x: bool = True) -> dict:
    """A beam-supported ribbed or waffle panel. `m` holds the per-metre design moments of the solid analysis (x = the short
    span: x_mid, x_sup, and y_mid, y_sup), `vu` the shear per metre at the short-span support (N/m), `wu` the factored load
    kN/m2, `ld` and `sd` the numbers of discontinuous long and short edges. Returns the steel strings, the areas and the
    checks, and `fail` / `need` for the thickness search."""
    fck, fy, cover = basis.fck_slab, basis.fy, basis.cover_slab
    w = wu * 1e-3
    checks: list[dict] = []
    fail, need = False, False
    for ok, text in geometry(rib, D):
        checks.append({"ok": ok, "text": text})
        if not ok:
            fail = True                      # a rib that breaks cl 30.5 is not cured by a deeper slab: change the rib
    if rib["kind"] == "oneway" or one_way:
        dirs_wanted = ["x"]
    else:
        dirs_wanted = ["x", "y"]
    m = dict(m)
    for edge, mc in (cant or {}).items():                    # a balcony moment hogging over the support the ribs rest on
        perp_to_ribs = (edge in "WE") == short_is_x
        key = "x_sup" if perp_to_ribs else "y_sup"
        if perp_to_ribs or "y" in dirs_wanted:
            m[key] = max(m.get(key, 0.0), mc)
        else:
            checks.append({"ok": True, "text": f"NOT DESIGNED: a balcony on edge {edge} loads the ribs across their length; top bars "
                                               f"for its {mc / 1e6:.1f} kNm/m are not designed in a one-way ribbed slab (add them by hand)"})
    results = {}
    support_x = "simple" if ld == 2 else "continuous"
    results["x"] = design_direction(rib, D, lx, support_x, m["x_mid"], m["x_sup"], vu, w, fck, fy, cover)
    if "y" in dirs_wanted:
        support_y = "simple" if sd == 2 else "continuous"
        off = (results["x"]["bottom"]["dia"] if results["x"]["bottom"] else 16) / 2.0 + 8.0
        results["y"] = design_direction(rib, D, ly, support_y, m["y_mid"], m["y_sup"], vu, w, fck, fy, cover, d_offset=off)
    for name, r in results.items():
        label = {"x": "short span" if not one_way else "ribs", "y": "long span"}[name]
        for c in r["checks"]:
            checks.append({"ok": c["ok"], "text": f"{label}: {c['text']}"})
        fail = fail or r["fail"]
        need = need or r["need"]
    tp = topping(rib, wu, fck, fy, cover)
    checks.append({"ok": tp["ok"], "text": tp["text"]})
    fail = fail or not tp["ok"]
    if rib["kind"] == "oneway" or one_way:
        checks.append({"ok": True, "text": "ribs along each edge parallel to the span, as wide as the bearing where the edge sits on a "
                                           "beam or wall (cl 30.5); permanent blocks at least 14 N/mm2 on the net section (cl 30.6)"})
    steel, areas = {}, {}
    for name, r in results.items():
        if r["bottom"]:
            steel[f"{name}_mid"] = f"{r['bottom']['n']}-{r['bottom']['dia']} per rib @ {rib['s']:.0f}"
            areas[f"{name}_mid"] = r["areas"].get("mid", 0.0)
        if r["top"]:
            steel[f"{name}_sup"] = f"{r['top']['n']}-{r['top']['dia']} per rib"
            areas[f"{name}_sup"] = r["areas"].get("sup", 0.0)
        elif r["band"]:
            steel[f"{name}_sup"] = f"solid band {r['band']['bars']}"
            areas[f"{name}_sup"] = r["areas"].get("sup", 0.0)
    steel["topping"] = tp["bars"] or "-"
    areas["topping"] = tp.get("area", 0.0)
    record = {"kind": rib["kind"], "bw": rib["bw"], "s": rib["s"], "df": rib["df"], "block": rib["block"], "D": D,
              "weight": {"slab": self_weight(rib, D), "solid": 25.0 * D / 1000.0, "equiv_depth": equiv_depth(rib, D)},
              "dirs": {n: {k: v for k, v in r.items() if k not in ("checks", "fail", "need")} for n, r in results.items()},
              "topping": {k: v for k, v in tp.items() if k != "text"}}
    return {"steel": steel, "areas": areas, "checks": checks, "fail": fail, "need": need, "rib": record}
