"""Bar bending schedule (IS 2502 conventions) from the final design.

Conventions used (stated in the report; the detailer should confirm them):
- unit weight d^2/162 kg/m; bend deductions 45 deg = 1d, 90 deg = 2d, 135 deg = 3d;
- seismic hooks on stirrups, hoops and crossties: 135 deg with max(10d, 75 mm) extension (conservative);
- Ld from IS 456 cl 26.2.1; tension lap max(Ld, 30d) (cl 26.2.5.1); bars longer than 12 m stock get laps;
- beams: bottom and continuous top bars run face to face plus Ld at an interior support, or Ld + 10d with a
  90 deg bend into an exterior column (IS 13920); support top extras run Lc/3 into the span;
- columns: one lap per storey; foundation bars bend 90 deg on the footing mesh; top-storey bars bend 12d into
  the roof beam; hoops continue through the joint at the confining spacing;
- slabs: bottom bars beam-centre to beam-centre; top bars 0.3 lx at continuous edges, half the mid-span
  steel over 0.1 lx at discontinuous edges, torsion mesh lx/5 at discontinuous corners (IS 456 Annex D);
- footings: bars cover to cover with 90 deg legs of max(12d, 150 mm);
- pile caps: 60 mm cover; each pile has its longitudinal bars (pile length plus the cap depth less cover), 8 mm circular links at 150 mm
  (135 deg hooks) and 16 mm stiffener rings at 1.5 m (IS 2911 6.11).
"""
from __future__ import annotations

import math
from collections import defaultdict

from ..codes import is456
from ..design.common import BAR_AREA  # noqa: F401  (kept for callers that want areas)

STOCK = 12000.0


def kg_per_m(dia: float) -> float:
    return dia * dia / 162.0


def hook(dia: float) -> float:
    return max(10 * dia, 75.0)


def _parse_spacing(text: str):
    """'8 @ 275' -> (8, 275)."""
    if not text or "@" not in text:
        return None
    a, b = text.split("@")
    return int(float(a.strip())), float(b.strip().split()[0])


class BBS:
    def __init__(self, basis):
        self.basis = basis
        self.rows: list[dict] = []
        self._mark = defaultdict(int)

    def ld(self, dia, fck):
        return is456.development_length(dia, self.basis.fy, fck)

    def lap(self, dia, fck):
        return is456.lap_length_tension(dia, self.basis.fy, fck)

    def add(self, mtype, member, level, desc, shape, dia, n, length, fck=None, laps_ok=True):
        if n <= 0 or length <= 0:
            return
        laps = 0
        if laps_ok and length > STOCK:
            lap = self.lap(dia, fck or self.basis.fck_beam)
            laps = math.ceil((length - STOCK) / (STOCK - lap))
            length += laps * lap
        self._mark[member] += 1
        total_m = n * length / 1000
        self.rows.append({
            "type": mtype, "member": member, "level": level, "mark": f"{member}-{self._mark[member]}",
            "description": desc + (f" (incl. {laps} lap{'s' if laps > 1 else ''})" if laps else ""),
            "shape": shape, "dia": int(dia), "n": int(n), "length_mm": int(round(float(length))),
            "total_m": round(float(total_m), 2), "kg": round(float(total_m * kg_per_m(dia)), 2),
        })

    # ------------------------------------------------------------------ summaries
    def by_dia(self):
        out = defaultdict(float)
        for r in self.rows:
            out[r["dia"]] += r["kg"]
        return {d: round(v, 1) for d, v in sorted(out.items())}

    def by_type(self):
        out = defaultdict(lambda: defaultdict(float))
        for r in self.rows:
            out[r["type"]][r["dia"]] += r["kg"]
        return {t: {d: round(v, 1) for d, v in sorted(m.items())} for t, m in out.items()}

    def total_kg(self):
        return round(sum(r["kg"] for r in self.rows), 1)


# ---------------------------------------------------------------------- beams
def _beam_supports(job):
    """Per beam design key: support width (mm) and whether each end is exterior."""
    cols = {(round(c.x, 3), round(c.y, 3)): c for c in job.scheme.columns}
    by_level = defaultdict(list)
    for bd in job.beams.values():
        by_level[bd["level"]].append(bd)

    def collinear_neighbour(bd, pt):
        horiz = abs(bd["y1"] - bd["y2"]) < 1e-6
        for o in by_level[bd["level"]]:
            if o is bd or (abs(o["y1"] - o["y2"]) < 1e-6) != horiz:
                continue
            if horiz and abs(o["y1"] - bd["y1"]) > 1e-6:
                continue
            if not horiz and abs(o["x1"] - bd["x1"]) > 1e-6:
                continue
            ends = {(round(o["x1"], 3), round(o["y1"], 3)), (round(o["x2"], 3), round(o["y2"], 3))}
            if pt in ends:
                return True
        return False

    def support_width(bd, pt):
        horiz = abs(bd["y1"] - bd["y2"]) < 1e-6
        c = cols.get(pt)
        if c is not None:
            return 1000 * (c.b if horiz else c.d), True
        for o in by_level[bd["level"]]:          # beam-on-beam: the carrying beam's width
            if o is bd or (abs(o["y1"] - o["y2"]) < 1e-6) == horiz:
                continue
            xs, ys = sorted((o["x1"], o["x2"])), sorted((o["y1"], o["y2"]))
            if xs[0] - 1e-6 <= pt[0] <= xs[1] + 1e-6 and ys[0] - 1e-6 <= pt[1] <= ys[1] + 1e-6:
                return o["b"], False
        return 230.0, False

    out = {}
    for key, bd in job.beams.items():
        ends = {}
        for side, pt in (("L", (round(bd["x1"], 3), round(bd["y1"], 3))), ("R", (round(bd["x2"], 3), round(bd["y2"], 3)))):
            w, on_col = support_width(bd, pt)
            ends[side] = {"w": w, "column": on_col, "exterior": not collinear_neighbour(bd, pt)}
        out[key] = ends
    return out


def beams(bbs: BBS, job):
    basis = bbs.basis
    fck = basis.fck_beam
    c = basis.cover_beam
    sup = _beam_supports(job)
    for key, bd in sorted(job.beams.items()):
        b, D, Lc = bd["b"], bd["D"], bd["Lc"]
        member = key.replace(":", "/")
        ends = sup[key]

        def run_ext(dia):
            ext, bends = 0.0, 0
            for side in ("L", "R"):
                e = ends[side]
                if e["exterior"]:
                    ext += bbs.ld(dia, fck) + 10 * dia
                    bends += 1
                else:
                    ext += bbs.ld(dia, fck)
            return ext, bends

        for name, label in (("bottom", "bottom bars"), ("top_cont", "top continuous bars")):
            n, dia = bd[name]
            if not n:
                continue
            ext, bends = run_ext(dia)
            shape = {0: "straight", 1: "L, one 90° bend", 2: "U, two 90° bends"}[bends]
            bbs.add("Beam", member, bd["level"], label, shape, dia, n, Lc + ext - bends * 2 * dia, fck)
        for side in ("L", "R"):
            n, dia = bd[f"top_{side}"]
            if not n:
                continue
            e = ends[side]
            if e["exterior"]:
                length = Lc / 3 + bbs.ld(dia, fck) + 10 * dia - 2 * dia
                shape = "L, one 90° bend"
            else:
                length = Lc / 3 + e["w"] / 2
                shape = "straight"
            bbs.add("Beam", member, bd["level"], f"top extra bars at {'left' if side == 'L' else 'right'} support",
                    shape, dia, n, length, fck)
        st = bd["stirrups"]
        d_eff = bd["d"]
        sd = st["end"]["dia"]
        n_end = math.ceil(2 * d_eff / st["end"]["s"]) + 1
        n_mid = max(0, math.ceil(max(Lc - 4 * d_eff, 0) / st["mid"]["s"]) - 1)
        nst = 2 * n_end + n_mid
        legs = max(st["end"]["legs"], 2)
        closed = legs // 2
        length = 2 * ((b - 2 * c) + (D - 2 * c)) + 2 * hook(sd) - 3 * 2 * sd - 2 * 3 * sd
        bbs.add("Beam", member, bd["level"], f"closed stirrups ({2 * n_end} in end zones, {n_mid} mid)",
                "closed stirrup, 135° hooks", sd, nst * closed, length, fck, laps_ok=False)
        if legs % 2:
            bbs.add("Beam", member, bd["level"], "single-leg ties", "crosstie, 135° hooks", sd, nst,
                    D - 2 * c + 2 * hook(sd) - 2 * 3 * sd, fck, laps_ok=False)


# ---------------------------------------------------------------------- columns
def _circular_ties(bbs: BBS, cd: dict, member: str, t: dict, dk: float, fck: float, lo: float, clear: float, Db: float):
    """Ties of a circular column: closed circular hoops, or one spiral for a helical column.

    dk is the diameter to the outside of the hoop. A hoop is a ring of centre-line diameter dk - td closed by two
    135 deg hooks; a spiral has one turn per pitch, with the extra turns at each end of IS 456 cl 26.5.3.2(d)."""
    td = t["dia"]
    ring = math.pi * (dk - td)
    if t.get("kind") == "helix":
        pitch = t["s_lo"]                                      # a helix has one pitch over the whole height
        turns = (clear + (Db or 0.0)) / pitch + 3.0           # the storey height, plus 1.5 turns of anchorage at each end
        length = turns * math.hypot(ring, pitch)
        bbs.add("Column", member, cd["level"],
                f"spiral {td} mm, pitch {pitch:.0f}, {turns:.0f} turns incl. 1.5 turns anchorage at each end",
                "helical spiral, 135° end hooks", td, 1, length + 2 * hook(td) - 2 * 3 * td, fck, laps_ok=True)
        return
    n_lo = 2 * (math.ceil(lo / t["s_lo"]) + 1)
    n_mid = max(0, math.ceil(max(clear - 2 * lo, 0) / t["s_out"]) - 1)
    n_joint = math.ceil(Db / t["s_lo"]) if Db else 0
    sets = n_lo + n_mid + n_joint
    bbs.add("Column", member, cd["level"], f"circular hoops ({n_lo} confining, {n_mid} mid, {n_joint} in joint)",
            "circular hoop, 135° hooks", td, sets, ring + 2 * hook(td) - 2 * 3 * td, fck, laps_ok=False)


def columns(bbs: BBS, job):
    basis = bbs.basis
    fck = basis.fck_column
    order = [lv.name for lv in job.project.levels]
    z = {lv.name: lv.z for lv in job.project.levels}
    foot = {cid: f for f in job.footings for cid in (f.get("columns") or [f["column"]])}
    beam_depth = defaultdict(float)          # (level, column id) -> deepest beam framing in (mm)
    cols = {cc.id: cc for cc in job.scheme.columns}
    for bd in job.beams.values():
        for pt in ((bd["x1"], bd["y1"]), (bd["x2"], bd["y2"])):
            for cc in cols.values():
                if abs(cc.x - pt[0]) < 1e-3 and abs(cc.y - pt[1]) < 1e-3:
                    beam_depth[(bd["level"], cc.id)] = max(beam_depth[(bd["level"], cc.id)], bd["D"])
    per = defaultdict(list)
    for cd in job.columns.values():
        per[cd["id"]].append(cd)
    for cid, rows in per.items():
        rows.sort(key=lambda d: order.index(d["level"]))
        for i, cd in enumerate(rows):
            top_level = order[order.index(cd["level"]) + 1]
            h = (z[top_level] - z[cd["level"]]) * 1000
            n, dia = cd["bars"]
            member = f"{cd['level']}/{cid}"
            length, bends, notes = h, 0, []
            if i == 0 and cid in foot:
                f = foot[cid]
                leg = max(12 * dia, 300.0)
                length += f["D"] - basis.cover_footing - 2 * 12 + leg
                bends += 1
                notes.append(f"90° bend {leg:.0f} on footing mesh")
            if i == len(rows) - 1:
                length += -basis.cover_beam + 12 * dia
                bends += 1
                notes.append("bent 12d into roof beam")
            else:
                length += bbs.lap(dia, fck)
                notes.append("lap into storey above")
            length -= bends * 2 * dia
            shape = {0: "straight", 1: "L, one 90° bend", 2: "U, two 90° bends"}[bends]
            bbs.add("Column", member, cd["level"], "main bars, " + "; ".join(notes), shape, dia, n, length, fck,
                    laps_ok=False)
            t = cd["ties"]
            td = t["dia"]
            hc = basis.cover_column - td
            core_l, core_s = max(cd["b"], cd["d"]) - 2 * hc, min(cd["b"], cd["d"]) - 2 * hc
            Db = beam_depth.get((top_level, cid), 0.0)
            clear = max(h - Db, 0.0)
            lo = min(t["lo"], clear / 2)
            n_lo = 2 * (math.ceil(lo / t["s_lo"]) + 1)
            n_mid = max(0, math.ceil(max(clear - 2 * lo, 0) / t["s_out"]) - 1)
            n_joint = math.ceil(Db / t["s_lo"]) if Db else 0
            sets = n_lo + n_mid + n_joint
            if cd.get("circle"):
                _circular_ties(bbs, cd, member, t, core_l, fck, lo, clear, Db)
                continue
            hoop = 2 * (core_l + core_s) + 2 * hook(td) - 3 * 2 * td - 2 * 3 * td
            bbs.add("Column", member, cd["level"],
                    f"perimeter hoops ({n_lo} confining, {n_mid} mid, {n_joint} in joint)",
                    "closed hoop, 135° hooks", td, sets, hoop, fck, laps_ok=False)
            x_long, x_short = t["legs_long"] - 2, t["legs_short"] - 2
            if x_long > 0:
                bbs.add("Column", member, cd["level"], "crossties across the short side", "crosstie, 135° hooks",
                        td, sets * x_long, core_s + 2 * hook(td) - 2 * 3 * td, fck, laps_ok=False)
            if x_short > 0:
                bbs.add("Column", member, cd["level"], "crossties across the long side", "crosstie, 135° hooks",
                        td, sets * x_short, core_l + 2 * hook(td) - 2 * 3 * td, fck, laps_ok=False)


# ---------------------------------------------------------------------- slabs
def _ribbed(bbs: BBS, s: dict, member: str, fck: float):
    """A ribbed or waffle panel on beams: per rib the bottom bars (all straight into the supports, so at least the half of cl 30.7(a)
    arrives), top bars over a continuous support (0.3 L from the face, as the solid slab's) or the nominal quarter-of-span-steel
    bars one tenth of the span long at a free edge (cl 30.7(b)), links near the supports, and the topping mesh both ways."""
    basis = bbs.basis
    rib, cont, D = s["rib"], s.get("continuity", {}), s["D"]
    c = basis.cover_slab
    wx, wy = (s["x1"] - s["x0"]) * 1000, (s["y1"] - s["y0"]) * 1000
    short_x = s.get("short_along", "X") == "X"
    for name, d in rib["dirs"].items():
        along_x = short_x if name == "x" else not short_x           # "x" is the short-span direction of the record
        length, across = (wx, wy) if along_x else (wy, wx)
        n_ribs = math.floor(across / rib["s"]) + 1                  # a rib on each edge parallel to the span (cl 30.5)
        label = "X" if along_x else "Y"
        edges = ("W", "E") if along_x else ("S", "N")
        b, t, band, lk = d["bottom"], d["top"], d["band"], d["links"]
        if b:
            bbs.add("Slab", member, s["level"], f"rib bottom bars along {label}, {b['n']} per rib, {n_ribs} ribs @ {rib['s']:.0f}", "straight",
                    b["dia"], n_ribs * b["n"], length, fck)
        for e in edges:
            if cont.get(e) and (t or band):
                if t:
                    bbs.add("Slab", member, s["level"], f"rib top bars over the continuous {e} support, {t['n']} per rib", "straight", t["dia"],
                            n_ribs * t["n"], 0.3 * length + 115, fck)
                else:
                    sp = band["spacing"]
                    bbs.add("Slab", member, s["level"], f"top bars over the {e} support (solid band {band['length']:.0f} mm), {band['bars']}",
                            "straight", band["dia"], math.floor(across / sp) + 1, 0.3 * length + 115, fck)
            elif b:
                req = 0.25 * b["area"]                              # cl 30.7(b): a quarter of the span steel over a support left free
                dia = 10 if req <= 2 * math.pi * 25 else 12
                n = max(1, math.ceil(req / (math.pi * dia * dia / 4) - 1e-9))
                bbs.add("Slab", member, s["level"], f"rib top bars at the {e} edge, {n} per rib (a quarter of the span steel, cl 30.7(b))",
                        "L, one 90° bend", dia, n_ribs * n, 0.1 * length + (D - 2 * c) + 150 - 2 * dia, fck)
        if lk:
            n_each = math.ceil(lk["zone"] / lk["spacing"]) + 1
            bbs.add("Slab", member, s["level"], f"rib links {lk['dia']} mm 2-legged @ {lk['spacing']:.0f}, both ends of {n_ribs} ribs along {label}",
                    "closed link", lk["dia"], n_ribs * 2 * n_each, 2 * ((rib["bw"] - 2 * c) + (D - 2 * c)) + 20 * lk["dia"], fck)
    _topping(bbs, s, member, fck)


def _topping(bbs: BBS, s: dict, member: str, fck: float):
    tp = (s.get("rib") or {}).get("topping") or {}
    if not tp.get("dia"):
        return
    wx, wy = (s["x1"] - s["x0"]) * 1000, (s["y1"] - s["y0"]) * 1000
    sp = tp["spacing"]
    bbs.add("Slab", member, s["level"], f"topping mesh bars along X, {tp['dia']} @ {sp:.0f}", "straight", tp["dia"], math.floor(wy / sp) + 1, wx, fck)
    bbs.add("Slab", member, s["level"], f"topping mesh bars along Y, {tp['dia']} @ {sp:.0f}", "straight", tp["dia"], math.floor(wx / sp) + 1, wy, fck)


def _flat_slab(bbs: BBS, s: dict, member: str, fck: float):
    """A flat slab or plate panel: bottom bars in the column and middle strips, then top bars over each support with the
    extensions of IS 456 Fig 16 from the face of the support (straight bars: half of a column strip's to 0.30 ln, 0.33 ln
    with a drop panel, the rest to 0.20 ln; a middle strip's to 0.22 ln), a hook down into the column at an exterior
    support, and the two layers' bottom bars run 150 mm into the support. Distances are taken for the panel's own side of the
    support, so a support between two panels is the sum of their pieces."""
    basis = bbs.basis
    D, drop = s["D"], s["flat"].get("drop", 0.0)
    far = 0.33 if drop > 0 else 0.30
    for axis, along in (("x", "X"), ("y", "Y")):
        ax = s["flat"][axis]
        ln, w_cs, w_ms, l1, h = ax["ln"], ax["w_cs"], ax["w_ms"], ax["l1"], ax["l2"]
        supp = max((l1 - ln), 0.0)                        # the support width the clear span leaves, both ends together
        for strip, width in (("column strip", w_cs), ("middle strip", w_ms)):
            if width <= 1:
                continue
            key = "cs" if strip == "column strip" else "ms"
            b = ax[key]["pos"]
            n = math.ceil(width / b["s"]) * (b["n"] if b.get("rib") else 1)         # a waffle: that many bars in each rib
            bbs.add("Slab", member, s["level"], f"bottom bars along {along}, {strip}" + (f", {b['spec']}" if b.get("rib") else ""), "straight",
                    b["dia"], n, ln + 2 * 150, fck)
            for k in range(2):
                t = ax[key]["neg"][k]
                n = math.ceil(width / t["s"])
                ext = ax["ends"][k] == "ext"
                half_c = supp / 2.0 / 2.0                 # half a support (to its centre-line) of this end
                if key == "cs":
                    for frac, share in ((far, 0.5), (0.20, 0.5)):
                        bbs.add("Slab", member, s["level"], f"top bars over the {'exterior' if ext else 'interior'} support, {strip}, "
                                f"{'far' if frac == far else 'near'} half, along {along} end {k + 1}",
                                "L, one 90° bend" if ext else "straight", t["dia"], max(1, math.ceil(n * share)),
                                frac * ln + half_c + ((D - 2 * basis.cover_slab) if ext else 0.0), fck)
                else:
                    bbs.add("Slab", member, s["level"], f"top bars over the {'exterior' if ext else 'interior'} support, {strip}, "
                            f"along {along} end {k + 1}", "L, one 90° bend" if ext else "straight", t["dia"], n,
                            0.22 * ln + half_c + ((D - 2 * basis.cover_slab) if ext else 0.0), fck)
    _topping(bbs, s, member, fck)


def slabs(bbs: BBS, job):
    basis = bbs.basis
    fck = basis.fck_slab
    for s in job.slabs:
        member = f"{s['level']}/{s['id']}"
        wx, wy = (s["x1"] - s["x0"]) * 1000, (s["y1"] - s["y0"]) * 1000
        st = s["steel"]
        D = s["D"]
        if s["kind"] == "cantilever":
            main, dist = _parse_spacing(st.get("top_main")), _parse_spacing(st.get("dist"))
            along_y = s["edge"] in ("N", "S")
            span, width = (wy, wx) if along_y else (wx, wy)
            if main:
                dia, sp = main
                length = span + max(bbs.ld(dia, fck), span) + (D - 2 * basis.cover_slab) - 2 * dia
                bbs.add("Slab", member, s["level"], "cantilever top main bars, anchored into back span",
                        "L, one 90° bend", dia, math.floor(width / sp) + 1, length, fck)
            if dist:
                dia, sp = dist
                bbs.add("Slab", member, s["level"], "distribution bars", "straight", dia,
                        math.floor(span / sp) + 1, width, fck)
            continue
        if s["kind"] != "slab":
            continue
        if s.get("flat"):
            _flat_slab(bbs, s, member, fck)
            continue
        if s.get("rib"):
            _ribbed(bbs, s, member, fck)
            continue
        lx = min(wx, wy)
        bot = {"x": _parse_spacing(st.get("x_mid")), "y": _parse_spacing(st.get("y_mid"))}
        if bot["x"]:
            dia, sp = bot["x"]
            bbs.add("Slab", member, s["level"], "bottom bars along X", "straight", dia, math.floor(wy / sp) + 1, wx, fck)
        if bot["y"]:
            dia, sp = bot["y"]
            bbs.add("Slab", member, s["level"], "bottom bars along Y", "straight", dia, math.floor(wx / sp) + 1, wy, fck)
        cont = s.get("continuity", {})
        for edge in ("W", "E", "S", "N"):
            bars_along_x = edge in ("W", "E")
            edge_len = wy if bars_along_x else wx
            key_sup = "x_sup" if bars_along_x else "y_sup"
            cant = _parse_spacing(st.get(f"cant_{edge}"))
            if cant or cont.get(edge):
                spec = cant or _parse_spacing(st.get(key_sup))
                if not spec:
                    continue
                dia, sp = spec
                length = 0.3 * lx + 115
                what = "top bars for the balcony moment" if cant else "top bars over continuous edge"
            else:
                mid = bot["x" if bars_along_x else "y"]
                if not mid:
                    continue
                dia, sp = mid[0], min(2 * mid[1], 300)
                length = 0.1 * lx + (D - 2 * basis.cover_slab) + 150 - 2 * dia
                what = "top bars at discontinuous edge (half mid-span steel)"
            n = math.floor(edge_len / sp) + 1
            bbs.add("Slab", member, s["level"], f"{what}, {edge} edge", "straight" if "continuous edge" in what
                    or "balcony" in what else "L, one 90° bend", dia, n, length, fck)
            dist_n = max(2, math.ceil(length / 300))
            bbs.add("Slab", member, s["level"], f"distribution under top bars, {edge} edge", "straight", 8,
                    dist_n, edge_len, fck)
        # torsion mesh at corners (IS 456 D-1.8, D-1.9)
        mid = bot["x"] or bot["y"]
        if mid:
            dia, sp = mid
            m = lx / 5
            for a, b in (("S", "W"), ("S", "E"), ("N", "W"), ("N", "E")):
                disc = (not cont.get(a, True)) + (not cont.get(b, True))
                if not disc:
                    continue
                spc = sp if disc == 2 else min(2 * sp, 300)
                n = (math.floor(m / spc) + 1) * 4
                bbs.add("Slab", member, s["level"], f"torsion mesh at {a}{b} corner, 4 layers", "straight",
                        dia, n, m, fck, laps_ok=False)

    for level, cols in (getattr(job.model, "flat", {}) or {}).get("punch", {}).items():       # punching shear links (cl 31.6.3.2)
        for cid, r in cols.items():
            lk = r["links"]
            if not lk:
                continue
            dia = 10
            n = math.ceil(lk["Asv"] / (2 * math.pi * dia ** 2 / 4)) * lk["lines"]
            Dt = r["d"] + basis.cover_slab + 14
            bbs.add("Slab", f"{level}/{cid}", level, f"punching shear links round {cid}, 2-legged, {lk['lines']} perimeter"
                    f"{'s' if lk['lines'] != 1 else ''}", "closed link", dia, n, 2 * (Dt - 2 * basis.cover_slab) + 20 * dia, fck)


# ---------------------------------------------------------------------- footings
def footings(bbs: BBS, job):
    basis = bbs.basis
    fck = basis.fck_footing
    c = basis.cover_footing
    for f in job.footings:
        member = f["id"]
        kind = f.get("type", "fdn.isolated.pad")
        if kind == "fdn.strap" and f.get("strap"):
            _strap_footing(bbs, f, c, fck)
            continue
        if kind == "fdn.raft.flat" and ((f.get("detail") or {}).get("raft") or {}).get("bars"):
            _raft_footing(bbs, f, c, fck)
            continue
        if kind == "fdn.pile.cap" and (f.get("detail") or {}).get("piles"):
            _pile_cap(bbs, f, fck)
            continue
        if kind != "fdn.isolated.pad" and (f.get("bars") or {}).get("detail"):
            _combined_footing(bbs, f, c, fck)
            continue
        for axis, across in (("x", f["By"]), ("y", f["Bx"])):
            if not f["bars"].get(axis):
                continue
            dia, sp = f["bars"][axis]
            span = (f["Bx"] if axis == "x" else f["By"]) * 1000
            leg = max(12 * dia, 150.0)
            n = math.floor((across * 1000 - 2 * c) / sp) + 1
            bbs.add("Footing", member, "Foundation", f"bottom mesh bars along {axis.upper()}", "U, two 90° bends",
                    dia, n, span - 2 * c + 2 * leg - 2 * 2 * dia, fck, laps_ok=False)


def _pile_cap(bbs, f, fck):
    """A pile cap: bottom bars each way (cover 60 mm, 90 deg legs), a nominal top mesh, and per pile the longitudinal bars
    (full length plus the run into the cap), 8 mm circular links at 150 mm and 16 mm stiffener rings at 1.5 m (IS 2911 6.11)."""
    member, d = f["id"], f["detail"]
    cap, pg = d["cap"], d["piles"]
    c = 60.0
    for axis, across, span in (("x", f["By"], f["Bx"]), ("y", f["Bx"], f["By"])):
        b = (cap.get("bars") or {}).get(axis)
        if b:
            leg = max(12 * b["dia"], 150.0)
            bbs.add("Footing", member, "Foundation", f"cap bottom bars along {axis.upper()} ({b['n']}-{b['dia']})", "U, two 90° bends",
                    b["dia"], b["n"], span * 1000 - 2 * c + 2 * leg - 2 * 2 * b["dia"], fck, laps_ok=False)
        t = cap["top"]
        n = math.floor((across * 1000 - 2 * c) / t["spacing"]) + 1
        bbs.add("Footing", member, "Foundation", f"cap top mesh along {axis.upper()} ({t['dia']} @ {t['spacing']:.0f}, nominal)", "straight",
                t["dia"], n, span * 1000 - 2 * c, fck, laps_ok=False)
    sh, L, Dp, k = pg["shaft"], pg["L"] * 1000, pg["D"], pg["n"]
    if not sh.get("n"):
        return
    pfck = pg.get("fck", fck)
    bbs.add("Pile", member, "Foundation", f"pile bars ({sh['n']}-{sh['dia']} per pile, {k} piles)", "straight", sh["dia"], sh["n"] * k,
            L + f["D"] - 60, pfck, laps_ok=True)
    lk = sh["links"]
    ring = math.pi * (Dp - 2 * (50 - lk["dia"])) + 2 * hook(lk["dia"])
    bbs.add("Pile", member, "Foundation", f"pile links {lk['dia']} mm circular @ {lk['pitch']}", "closed circular link, 135° hooks", lk["dia"],
            (math.floor(L / lk["pitch"]) + 1) * k, ring, pfck, laps_ok=False)
    bbs.add("Pile", member, "Foundation", "pile stiffener rings 16 mm @ 1500", "circular ring", 16, (math.floor(L / 1500.0) + 1) * k,
            math.pi * (Dp - 2 * 58) + 300, pfck, laps_ok=False)


def _raft_footing(bbs, f, c, fck):
    """A raft: a mesh on each face in each direction, bars cover to cover with 90 deg legs (so the 'U' bars of the pads);
    the same mesh over the whole raft, from the governing strip. Laps and curtailment are for the detailer."""
    member = f["id"]
    bars = f["detail"]["raft"]["bars"]
    for axis, across, span in (("x", f["By"], f["Bx"]), ("y", f["Bx"], f["By"])):
        for face in ("bottom", "top"):
            b = (bars.get(axis) or {}).get(face)
            if not b:
                continue
            dia, sp = b[0], b[1]
            leg = max(12 * dia, 150.0)
            n = math.floor((across * 1000 - 2 * c) / sp) + 1
            bbs.add("Footing", member, "Foundation", f"{face} bars along {axis.upper()} ({dia} @ {sp:.0f})", "U, two 90° bends",
                    dia, n, span * 1000 - 2 * c + 2 * leg - 2 * 2 * dia, fck, laps_ok=True)


def _link_length(b, h, dia, c):
    """A closed rectangular link b x h (mm, outside), 135 deg hooks."""
    return 2 * ((b - 2 * c) + (h - 2 * c)) + 2 * hook(dia) - 3 * dia


def _combined_footing(bbs, f, c, fck):
    """Combined and trapezoidal footings from the structured bars: longitudinal bottom and top bars cover to cover with
    90 deg legs, links, the transverse bands under each column and the distribution bars between them.
    Trapezoids use the width at each column for the bands and the mean width elsewhere; links are taken as closed
    rectangles across the mean width; the detailer should confirm laps, curtailment and link arrangement."""
    member, d = f["id"], f["detail"]
    bars = d["bars"]
    L = d["length"] * 1000
    Bm = (d["B0"] + d["B1"]) / 2 * 1000
    D = f["D"]
    for key, label in (("bottom", "bottom"), ("top", "top")):
        g = bars[key]
        leg = max(12 * g["dia"], 150.0)
        bbs.add("Footing", member, "Foundation", f"{label} longitudinal bars", "U, two 90° bends", g["dia"], g["n"],
                L - 2 * c + 2 * leg - 2 * 2 * g["dia"], fck, laps_ok=True)
    st = bars.get("stirrups")
    if st:
        legs = int(st.get("legs", 2))
        per = max(legs // 2, 1)
        n = (math.floor((L - 2 * c) / st["spacing"]) + 1) * per
        bbs.add("Footing", member, "Foundation", f"links {st['dia']} mm, {legs} legs @ {st['spacing']:.0f}", "closed link",
                st["dia"], n, _link_length(Bm / per, D, st["dia"], c), fck, laps_ok=False)
    for b in bars["bands"]:
        leg = max(12 * b["dia"], 150.0)
        bbs.add("Footing", member, "Foundation", f"transverse bars under {b['column']} ({b['dia']} @ {b['spacing']:.0f})",
                "U, two 90° bends", b["dia"], b["count"], b["B"] * 1000 - 2 * c + 2 * leg - 2 * 2 * b["dia"], fck, laps_ok=False)
    g = bars["dist"]
    leg = max(12 * g["dia"], 150.0)
    bbs.add("Footing", member, "Foundation", f"transverse distribution bars ({g['dia']} @ {g['spacing']:.0f})", "U, two 90° bends",
            g["dia"], g["count"], Bm - 2 * c + 2 * leg - 2 * 2 * g["dia"], fck, laps_ok=False)


def _strap_footing(bbs, f, c, fck):
    """Strap footing: both pads' bending bars and distribution bars, and the strap beam (top and bottom bars from the far edge
    of pad 1 to the far edge of pad 2, links)."""
    member, d = f["id"], f["detail"]
    bars = d["bars"]
    (a1, t1), (a2, t2) = d["pad1"], d["pad2"]
    p1, p2 = bars["pad1"], bars["pad2"]
    if p1.get("across"):
        g = p1["across"]
        leg = max(12 * g["dia"], 150.0)
        bbs.add("Footing", member, "Foundation", f"pad 1 bars across the strap ({g['dia']} @ {g['spacing']:.0f})", "U, two 90° bends",
                g["dia"], math.floor((a1 * 1000 - 2 * c) / g["spacing"]) + 1, t1 * 1000 - 2 * c + 2 * leg - 4 * g["dia"], fck, laps_ok=False)
        g = p1["distribution"]
        bbs.add("Footing", member, "Foundation", f"pad 1 distribution bars ({g['dia']} @ {g['spacing']:.0f})", "straight",
                g["dia"], math.floor((t1 * 1000 - 2 * c) / g["spacing"]) + 1, a1 * 1000 - 2 * c, fck, laps_ok=False)
    for key, along, across in (("along", a2, t2), ("across", t2, a2)):
        g = p2.get(key)
        if g:
            leg = max(12 * g["dia"], 150.0)
            bbs.add("Footing", member, "Foundation", f"pad 2 bars {key} the strap ({g['dia']} @ {g['spacing']:.0f})", "U, two 90° bends",
                    g["dia"], math.floor((across * 1000 - 2 * c) / g["spacing"]) + 1, along * 1000 - 2 * c + 2 * leg - 4 * g["dia"],
                    fck, laps_ok=False)
    s = bars["strap"]
    st = f["strap"]
    length = math.hypot(st["x2"] - st["x1"], st["y2"] - st["y1"]) * 1000 + (a1 + a2) * 1000 / 2 - 2 * c
    for key, label in (("top", "top"), ("bottom", "bottom")):
        bbs.add("Footing", member, "Foundation", f"strap {label} bars", "straight", s[key]["dia"], s[key]["n"], length, fck, laps_ok=True)
    if s.get("links"):
        k = s["links"]
        span = length - 2 * c
        bbs.add("Footing", member, "Foundation", f"strap links {k['dia']} mm @ {k['spacing']:.0f}", "closed link", k["dia"],
                math.floor(span / k["spacing"]) + 1, _link_length(s["b"] * 1000, s["D"], k["dia"], c), fck, laps_ok=False)


def build(job) -> BBS:
    out = BBS(job.project.basis)
    footings(out, job)
    columns(out, job)
    beams(out, job)
    slabs(out, job)
    return out
