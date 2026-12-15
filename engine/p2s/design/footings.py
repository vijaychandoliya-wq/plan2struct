"""Footings: isolated pads, then combined, trapezoidal and strap footings where the pads cannot stand alone.

Every column first gets an isolated pad to IS 456:2000 cl 34 (bending at the column face cl 34.2.3.2,
one-way shear cl 34.2.4.1(a), punching cl 31.6.3, bearing cl 34.4) with plan size from the safe bearing
capacity (service loads; +25 % for seismic combinations per IS 1893 Table 1, engineer to confirm for the
soil). A column in tension under a seismic combination (DL - E) cannot be held by a bigger pad, and pads
are not grown past MAX_PAD for the same reason.

Footings whose type is left to the engine ("auto") are then arranged by the rules of plan section 6.1
(rule 1, a strip under a load-bearing masonry wall, is skipped: the model has no such wall; piles are
never chosen by the engine), each decision carrying its reason:

  - a pad that crosses the plot line and has an interior column within 6 m on the same line becomes a
    strap footing with it; with no such column, a combined footing with the nearest column on a line
    (trapezoidal when a rectangle would cross the plot line);
  - pads that overlap or stand less than 0.3 m apart become one combined footing when their columns are
    in a line (three or more: one continuous strip footing on springs, fdn.strip.column, with the combined
    rectangle as the fallback); columns not in a line become one raft under the group (design/raft.py);
  - a pad that cannot be sized within MAX_PAD, or that is lifted by a seismic combination, is combined
    with the nearest column on a line.

A footing type the user chose is kept: an isolated pad stays one and is flagged when it overlaps a
neighbour or crosses the plot line; a combined or strap type is designed for the columns the user gave
it (design/combined.py; a strip footing and a raft are beams and plates on springs); a pile cap is designed under its own
column from the pile data of the design basis (design/pilecap.py). Types that are still planned are sized as pads and flagged by the pipeline."""
from __future__ import annotations

import math

import numpy as np

from ..codes import is456
from . import combined as cb
from . import pilecap as pc
from . import raft as rf
from .common import BAR_AREA, ceil_to, floor_to, slab_bars

MAX_PAD = 3.0  # m; a larger isolated pad is not practical, so the footing is combined with a neighbour or flagged
STRAP_MAX_SPAN = 6.0     # m between the exterior and interior column of a strap footing (practice)
COMBINED_MAX_SPAN = 8.0  # m between neighbouring columns that one combined footing may join
COMBINE_GAP = 0.3        # m clear between pads under which they become one footing (plan section 6.1, rule 4)
EDGE_GAP = 0.15          # m clear between footings under which they are flagged as touching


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


def _size_pads(model, res) -> tuple[list, dict]:
    """One isolated pad per column, sized and checked; and each column's load vectors for the combined designs."""
    basis = model.project.basis
    fck, fy = basis.fck_footing, basis.fy
    cover = basis.cover_footing
    out, loads = [], {}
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
                                                "the column; ties or a combined footing required"})
        if unsized:
            checks.append({"ok": False, "text": f"bearing or eccentricity not met within a {MAX_PAD:.1f} m pad: "
                                                "combined or raft footing required"})
        if "D" in fixed and not mlim_ok:
            checks.append({"ok": False, "text": "bending at the column faces exceeds the singly reinforced limit at the "
                                                "fixed depth (cl 34.2.3)"})
        loads[c.id] = cb.Col(c.id, c.x, c.y, c.b, c.d, res.vec["DL"][sl], res.vec["LL"][sl],
                             np.maximum(res.vec["EX"][sl] + 0.3 * res.vec["EY"][sl], 0.3 * res.vec["EX"][sl] + res.vec["EY"][sl]))
        q_hi, q_lo = _pressures(1.10 * P0, serv[0][1][3], serv[0][1][4], Bx, By)
        out.append({"id": ref.get("id") or "F" + c.id[1:], "column": c.id, "x": c.x, "y": c.y, "Bx": Bx, "By": By, "D": D,
                    "P_service": P0, "Pu": Pu, "qu": qu, "ast_x": ast_x, "ast_y": ast_y,
                    "bars_x": f"{bx_bars[0]} @ {bx_bars[1]:.0f}" if bx_bars else "-",
                    "bars_y": f"{by_bars[0]} @ {by_bars[1]:.0f}" if by_bars else "-",
                    "bars": {"x": list(bx_bars[:2]) if bx_bars else None, "y": list(by_bars[:2]) if by_bars else None},
                    "checks": checks, "status": "ok" if all(ch["ok"] or ch.get("warn") for ch in checks) else "fail",
                    "combined_with": [], "uplift": uplift, "unsized": unsized,
                    "columns": [c.id], "type": "fdn.isolated.pad", "strap": None,
                    "outlines": [cb.rect_poly(c.x - Bx / 2, c.y - By / 2, c.x + Bx / 2, c.y + By / 2)],
                    "pressure": {"q_max": q_hi, "q_min": q_lo, "uniform": abs(q_hi - q_lo) < 1e-6 * max(q_hi, 1.0), "combo": "DL+LL"},
                    "reactions": {"columns": [{"id": c.id, "P_service": P0}]},
                    "quantities": None})
    return out, loads


def design_footings(model, res) -> tuple[list, list]:
    """Every column's pad, then the combined, strap and trapezoidal footings the types and the rules ask for.
    Returns (footing records, notes). A record keeps the keys of the isolated pad and adds `type`, `columns`,
    `outlines`, `strap`, `pressure`, `reactions`, `quantities` (see docs and results_json)."""
    pads, loads = _size_pads(model, res)
    return _arrange(model, pads, loads)


# ------------------------------------------------------------------------------------------ arrangement
def _bbox_of(rec):
    return cb.bbox(rec["outlines"])


def _pieces(rec):
    return [cb.bbox([p]) for p in rec["outlines"]]


def _gap(a, b) -> float:
    """Clear distance between two footings, as the larger of the gaps along X and Y of their closest pieces
    (negative when the pieces overlap in plan); the same measure the pads were always compared by."""
    best = math.inf
    for p in _pieces(a):
        for q in _pieces(b):
            gx = max(p[0] - q[2], q[0] - p[2])
            gy = max(p[1] - q[3], q[1] - p[3])
            best = min(best, max(gx, gy))
    return best


def _crossing(rec, plot) -> tuple[bool, str, float]:
    """Does a pad stand over the plot line? (the test the pads always had), the side ('x'/'y') and the overshoot."""
    if not plot:
        return False, "", 0.0
    x0, y0, x1, y1 = _bbox_of(rec)
    if x0 < plot.x0 or x1 > plot.x1 or y0 < plot.y0 or y1 > plot.y1:
        over_x = max(plot.x0 - x0, x1 - plot.x1, 0.0)
        over_y = max(plot.y0 - y0, y1 - plot.y1, 0.0)
        return True, ("x" if over_x >= over_y else "y"), max(over_x, over_y)
    return False, "", 0.0


def _margin(rec, plot) -> float | None:
    if not plot:
        return None
    x0, y0, x1, y1 = _bbox_of(rec)
    return min(x0 - plot.x0, plot.x1 - x1, y0 - plot.y0, plot.y1 - y1)


def _failed(r) -> bool:
    return "failed" in r


def _gap_text(g: float) -> str:
    return f"overlap by {-g:.2f} m" if g < 0 else f"stand {g:.2f} m apart, under the {COMBINE_GAP:.1f} m minimum"


def _names(members) -> str:
    """The marks of the footings in a cluster, with the columns of those that already stand under several."""
    out = []
    for m in sorted(members, key=lambda m: _mark_order(m["rec"]["id"])):
        out.append(m["rec"]["id"] + (f" ({', '.join(m['cols'])})" if len(m["cols"]) > 1 else ""))
    return ", ".join(out)


ASPECT_MAX = 6.0   # a combined footing longer than this many times its width is a strip: not chosen by the engine


class _Arrange:
    def __init__(self, model, pads, loads):
        self.model = model
        self.basis = model.project.basis
        self.plot = model.project.plot
        self.loads = loads
        self.refs = model.scheme.footings
        self.auto_policy = getattr(model.scheme, "footing_auto", True)
        self.notes: list[dict] = []
        self.order = [p["column"] for p in pads]
        self.units: list[dict] = []
        for p in pads:
            ref = self.refs.get(p["column"], {})
            eligible = self.auto_policy and ref.get("type", "default") == "default" and not ref.get("group")
            self.units.append({"cols": [p["column"]], "rec": p, "eligible": eligible, "final": False, "stuck": False,
                               "auto_group": False})

    # ---- designing a footing for a set of columns
    def design(self, kind: str, cids: list[str], ident: str, reason: str, fixed: dict | None = None) -> dict:
        cols = [self.loads[c] for c in cids]
        fixed = fixed or {}
        if kind == "raft":
            return rf.design_raft(self.basis, cols, fixed, self.plot, ident, reason)
        if kind == "strap":
            axis = cb._collinear(cols)
            if axis is None or len(cols) != 2:
                return {"failed": "a strap footing joins two columns in a line along X or Y", "columns": cids}
            ext, inn = self._exterior(cols, axis)
            return cb.design_strap(self.basis, ext, inn, axis, fixed, self.plot, ident, reason)
        return cb.design_combined(self.basis, cols, kind, fixed, self.plot, ident, reason)

    def try_design(self, kind: str, cids: list[str], ident: str, reason: str):
        """The engine's own choice: a footing that designs cleanly and is not a strip in disguise, else (None, why)."""
        rec = self.design(kind, cids, ident, reason)
        if _failed(rec):
            return None, rec["failed"]
        if rec["status"] != "ok":
            bad = next((c["text"] for c in rec["checks"] if not c["ok"] and not c.get("warn")), "its checks fail")
            return None, f"a {kind if kind != 'trap' else 'trapezoidal'} footing under {', '.join(cids)} was tried and fails: {bad}"
        short, long_ = sorted((rec["Bx"], rec["By"]))
        if kind not in ("strap", "raft", "strip") and long_ > ASPECT_MAX * short:
            return None, (f"a combined footing under {', '.join(cids)} would be {long_:.1f} x {short:.1f} m, a strip rather than "
                          "a footing: a strip footing on springs (fdn.strip.column) or a raft (fdn.raft.flat) is needed")
        return rec, ""

    def _exterior(self, cols, axis):
        """The column the strap hangs off: the one nearer the plot line behind it (else the lighter one)."""
        a, b = sorted(cols, key=lambda c: (c.x if axis == "x" else c.y))
        if self.plot is None:
            return (a, b) if float((a.D + a.L)[2]) <= float((b.D + b.L)[2]) else (b, a)
        lo, hi = (self.plot.x0, self.plot.x1) if axis == "x" else (self.plot.y0, self.plot.y1)
        da = (a.x if axis == "x" else a.y) - lo
        db = hi - (b.x if axis == "x" else b.y)
        return (a, b) if da <= db else (b, a)

    # ---- user-made groups
    def user_groups(self):
        groups: dict[str, list[str]] = {}
        for cid in self.order:
            ref = self.refs.get(cid, {})
            if ref.get("group"):
                groups.setdefault(ref["spec"], []).append(cid)
        for spec, cids in groups.items():
            ref = self.refs[cids[0]]
            kind = {"fdn.combined.rect": "rect", "fdn.combined.trapezoidal": "trap", "fdn.strap": "strap", "fdn.raft.flat": "raft",
                    "fdn.strip.column": "strip"}[ref["type"]]
            rec = self.design(kind, cids, ref["id"], "", ref.get("fixed", {}))
            members = [u for u in self.units if u["cols"][0] in cids]
            if _failed(rec):          # not designable (columns not in a line, no room, ...): flagged like a planned type, pads for reference
                label = {"rect": "combined footing", "trap": "trapezoidal combined footing", "strap": "strap footing", "raft": "raft"}[kind]
                for u in members:
                    u["final"] = True
                    r = u["rec"]
                    r["id"] = f"{spec}-{u['cols'][0]}"
                    r["status"] = "flagged"
                    r["checks"].append({"ok": False, "warn": True,
                                        "text": f"{label} under {', '.join(cids)} not designed: {rec['failed']}; its loads are carried; "
                                                "the figures shown are for an isolated pad, for reference"})
                self.notes.append({"severity": "warning", "code": "FDN-GROUP",
                                   "message": f"{spec}: {label} under {', '.join(cids)} not designed: {rec['failed']}", "where": ", ".join(cids)})
                continue
            self.replace(members, rec, eligible=False)

    def replace(self, members, rec, eligible, auto_group=False, auto=False):
        first = min(self.units.index(m) for m in members)
        for m in members:
            self.units.remove(m)
        self.units.insert(first, {"cols": list(rec["columns"]), "rec": rec, "eligible": eligible, "final": True,
                                  "stuck": False, "auto_group": auto_group, "auto": auto})

    # ---- the rules
    def mark(self, cids) -> str:
        ids = [u["rec"]["id"] for u in self.units if set(u["cols"]) & set(cids)]
        return sorted(ids, key=_mark_order)[0]

    def pad_units(self):
        return [u for u in self.units if u["eligible"] and not u["final"] and not u["stuck"] and len(u["cols"]) == 1]

    def aligned(self, c1, c2):
        """'x' if the two columns share a y, 'y' if they share an x, else None."""
        if abs(c1.y - c2.y) <= cb.COLLINEAR_TOL:
            return "x"
        if abs(c1.x - c2.x) <= cb.COLLINEAR_TOL:
            return "y"
        return None

    def pile_caps(self):
        """A column whose footing type is fdn.pile.cap: piles and a cap under it, from the pile data of the basis."""
        for u in list(self.units):
            cid = u["cols"][0]
            ref = self.refs.get(cid, {})
            if ref.get("type") != "fdn.pile.cap" or len(u["cols"]) != 1:
                continue
            rec = pc.design_pile_cap(self.basis, self.loads[cid], ref.get("fixed", {}), self.plot, ref["id"], "")
            if _failed(rec):                # no pile data, or no group fits: flagged like a planned type, the pad for reference
                u["final"] = True
                r = u["rec"]
                r["status"] = "flagged"
                r["checks"].append({"ok": False, "warn": True,
                                    "text": f"pile cap under {cid} not designed: {rec['failed']}; its load is carried; "
                                            "the figures shown are for an isolated pad, for reference"})
                self.notes.append({"severity": "warning", "code": "FDN-PILE", "message": f"{ref['id']}: pile cap under {cid} not designed: {rec['failed']}",
                                   "where": cid})
                continue
            self.replace([u], rec, eligible=False)

    def run(self):
        self.pile_caps()
        self.user_groups()
        for _ in range(8):
            if not (self.rule_plot() | self.rule_overlap_or_lift()):
                break
        self.finish()
        return [u["rec"] for u in self.units], self.notes

    def _combine_kind(self, cids) -> str:
        cols = [self.loads[c] for c in cids]
        return "trap" if cb.rect_would_cross(cols, self.plot)[0] else "rect"

    def merge(self, members, rec, reason):
        rec["auto_reason"] = reason
        self.notes.append({"severity": "info", "code": "FDN-AUTO", "message": f"{rec['id']}: {reason}",
                           "where": ", ".join(rec["columns"])})
        self.replace(members, rec, eligible=False, auto_group=rec["type"] != "fdn.strap", auto=True)

    def combine_with_nearest(self, u, why: str, others) -> bool:
        """Combine pad u with the nearest column on a line (within COMBINED_MAX_SPAN): rectangular, or trapezoidal when
        a rectangle would cross the plot line. Returns whether a footing was made; else records why on u."""
        c1 = self.loads[u["cols"][0]]
        cands = []
        for v in others:
            c2 = self.loads[v["cols"][0]]
            d = math.hypot(c1.x - c2.x, c1.y - c2.y)
            if self.aligned(c1, c2) and d <= COMBINED_MAX_SPAN:
                cands.append((d, v))
        tried = ""
        for d, v in sorted(cands, key=lambda t: t[0]):
            ids = [u["cols"][0], v["cols"][0]]
            kind = self._combine_kind(ids)
            reason = (f"{why}: {'trapezoidal' if kind == 'trap' else 'rectangular'} combined footing with {ids[1]}, {d:.2f} m away"
                      + (" (a rectangle would cross the plot line)" if kind == "trap" else ""))
            rec, bad = self.try_design(kind, ids, self.mark(ids), reason)
            if rec is None:
                tried = tried or bad
                continue
            self.merge([u, v], rec, reason)
            return True
        u["stuck"] = True
        u["stuck_why"] = tried or f"no column on its line within {COMBINED_MAX_SPAN:g} m to combine with"
        return False

    def rule_plot(self) -> bool:
        """Rule 3: a pad over the plot line: strap with an interior column within 6 m, else a combined footing."""
        changed = False
        for u in list(self.pad_units()):
            if u not in self.units:
                continue
            crosses, side, over = _crossing(u["rec"], self.plot)
            if not crosses:
                continue
            cid = u["cols"][0]
            c1 = self.loads[cid]
            others = [v for v in self.pad_units() if v is not u]
            done, tried = False, ""
            for axis in ([side] + [a for a in ("x", "y") if a != side]):
                lo, hi = (self.plot.x0, self.plot.x1) if axis == "x" else (self.plot.y0, self.plot.y1)
                pos1 = c1.x if axis == "x" else c1.y
                inward = 1.0 if (pos1 - lo) < (hi - pos1) else -1.0
                cands = []
                for v in others:
                    c2 = self.loads[v["cols"][0]]
                    if self.aligned(c1, c2) != axis:
                        continue
                    l = ((c2.x - c1.x) if axis == "x" else (c2.y - c1.y)) * inward
                    if 0.3 < l <= STRAP_MAX_SPAN and not _crossing(v["rec"], self.plot)[0]:
                        cands.append((l, v))
                for l, v in sorted(cands, key=lambda t: t[0]):
                    reason = (f"pad under {cid} would stand {over:.2f} m over the plot line and cannot be centred on its column: "
                              f"strap footing with {v['cols'][0]}, {l:.2f} m away on the same line (within {STRAP_MAX_SPAN:g} m)")
                    rec, bad = self.try_design("strap", [cid, v["cols"][0]], self.mark([cid, v["cols"][0]]), reason)
                    if rec is None:
                        tried = tried or bad
                        continue
                    self.merge([u, v], rec, reason)
                    done = True
                    break
                if done:
                    break
            if done:
                changed = True
                continue
            why = (f"pad under {cid} would stand {over:.2f} m over the plot line and no interior column on its line is within "
                   f"{STRAP_MAX_SPAN:g} m for a strap footing" + (f" ({tried})" if tried else ""))
            if self.combine_with_nearest(u, why, others):
                changed = True
            else:
                u["stuck_why"] = f"{why}; {u['stuck_why']}: an eccentric footing is needed"
        return changed

    def rule_overlap_or_lift(self) -> bool:
        """Rules 4 and 5, and the pads MAX_PAD or an uplift leave unsolved: combine with neighbours on a line."""
        changed = False
        for u in list(self.pad_units()):
            if u not in self.units or u["final"]:
                continue
            rec = u["rec"]
            if not (rec["unsized"] or rec["uplift"]):
                continue
            cid = u["cols"][0]
            why = (f"pad under {cid} cannot be sized within {MAX_PAD:.1f} m (SBC {self.basis.sbc:.0f} kN/m2)" if rec["unsized"]
                   else f"column {cid} is in tension under DL - E and its pad cannot hold it")
            if self.combine_with_nearest(u, why, [v for v in self.pad_units() if v is not u]):
                changed = True
        # overlapping footings, as clusters; footings the engine has already combined join them
        # (a strap the engine made joins a cluster only through a raft: a raft that has grown over it takes its columns in)
        pu = self.pad_units() + [u for u in self.units if u["final"] and (u["auto_group"] or
                                                                           (u.get("auto") and u["rec"]["type"] == "fdn.strap"))]
        parent = {id(u): id(u) for u in pu}
        by = {id(u): u for u in pu}

        def find(k):
            while parent[k] != k:
                parent[k] = parent[parent[k]]
                k = parent[k]
            return k
        gaps = {}
        for i, a in enumerate(pu):
            for b in pu[i + 1:]:
                g = _gap(a["rec"], b["rec"])
                if "fdn.strap" in (a["rec"]["type"], b["rec"]["type"]) and "fdn.raft.flat" not in (a["rec"]["type"], b["rec"]["type"]):
                    continue
                if g < COMBINE_GAP and not (a["auto_group"] and b["auto_group"] and g >= 0):
                    gaps[(id(a), id(b))] = g
                    parent[find(id(a))] = find(id(b))
        clusters: dict[int, list] = {}
        for k in parent:
            clusters.setdefault(find(k), []).append(by[k])
        for members in clusters.values():
            if len(members) < 2:
                continue
            ids_m = {id(m) for m in members}
            g = min(v for (a, b), v in gaps.items() if a in ids_m and b in ids_m)
            cids = [c for m in members for c in m["cols"]]
            names = _names(members)
            cols = [self.loads[c] for c in cids]
            why = None
            if cb._collinear(cols) is None:
                reason = (f"{len(cids)} columns not in a line, footings {names} {_gap_text(g)}: one raft under them "
                          "(rigid method, IS 2950)")
                new, bad = self.try_design("raft", cids, self.mark(cids), reason)
                if new is not None:
                    self.merge(members, new, reason)
                    changed = True
                    continue
                why = f"footings {names} {_gap_text(g)} and their columns are not in a line: a raft is needed ({bad})"
            else:
                kind = self._combine_kind(cids)
                if len(cids) == 2:
                    reason = f"footings {names} {_gap_text(g)}: one combined footing"
                else:
                    # three or more in a line: a continuous strip, as a beam on Winkler springs (the soil pressure peaks under the columns)
                    reason = (f"{len(cids)} columns in a line, footings {names} {_gap_text(g)}: one continuous strip footing "
                              "under the run (beam on Winkler springs, IS 2950)")
                    new, bad = self.try_design("strip", cids, self.mark(cids), reason)
                    if new is not None:
                        self.merge(members, new, reason)
                        changed = True
                        continue
                    reason = (f"{len(cids)} columns in a line, footings {names} {_gap_text(g)}: one combined footing over "
                              f"the run; a strip footing on springs was tried and did not work ({bad})")
                new, bad = self.try_design(kind, cids, self.mark(cids), reason)
                if new is not None:
                    self.merge(members, new, reason)
                    changed = True
                    continue
                why = bad
            for m in members:
                if not m["final"]:
                    m["stuck"] = True
                    m["stuck_why"] = why
        return changed

    # ---- reasons, flags, notes
    def finish(self):
        recs = [u["rec"] for u in self.units]
        basis, plot = self.basis, self.plot
        for u in self.units:
            rec = u["rec"]
            if "auto_reason" not in rec and u["eligible"] and u.get("stuck_why"):
                # a pad the rules looked at and could not improve: say why it stays a pad (plain pads keep the family's reason)
                others = [r for r in recs if r is not rec]
                gap = min((_gap(rec, r) for r in others), default=None)
                near = "no neighbouring footing" if gap is None else (f"overlaps the nearest footing by {-gap:.2f} m" if gap < 0
                                                                      else f"nearest footing {gap:.2f} m clear")
                rec["auto_reason"] = f"isolated pad, kept: {near}; {u['stuck_why']}"
        # footings that touch: the pads' own test (150 mm), and pads the rules found too close but could not combine
        for i, f in enumerate(recs):
            for g in recs[i + 1:]:
                fu, gu = self.units[i], self.units[recs.index(g)]
                close = _gap(f, g) < EDGE_GAP or (fu.get("stuck") and gu.get("stuck") and _gap(f, g) < COMBINE_GAP)
                if close:
                    f["combined_with"].append(g["id"])
                    g["combined_with"].append(f["id"])
        for u in self.units:
            f = u["rec"]
            cross, _, _ = _crossing(f, plot)
            why = u.get("stuck_why")
            if f["combined_with"]:
                f["status"] = "flagged" if f["status"] == "flagged" else "combine"
                cause = f"; {why}" if why else ("" if u["eligible"] else "; give these columns a combined footing type, or a raft (fdn.raft.flat)")
                f["checks"].append({"ok": False, "text": "overlaps or comes within 150 mm of " + ", ".join(f["combined_with"])
                                    + ": combined or raft footing required" + cause})
            if cross and f["type"] in ("fdn.isolated.pad", "fdn.pile.cap"):
                f["status"] = "flagged" if f["status"] == "flagged" else "combine"
                f["checks"].append({"ok": False, "text": ("crosses the plot line: strap or eccentric footing required" if f["type"] == "fdn.isolated.pad" else
                                                          "the pile cap crosses the plot line: fewer or smaller piles, or tie it to a neighbour")
                                    + (f"; {why}" if why and not f["combined_with"] else "")})
            if (f["uplift"] or f["unsized"]):
                f["status"] = "combine"
                if why and not f["combined_with"] and not cross:
                    f["checks"].append({"ok": False, "text": f"the engine looked for a combined footing: {why}"})
        notes = self.notes
        up = [f["id"] for f in recs if f["uplift"] and f["type"] == "fdn.isolated.pad"]
        if up:
            notes.append({"severity": "warning", "code": "FDN-UPLIFT",
                          "message": f"{', '.join(up)}: column in tension under DL - E; ties or a combined footing required",
                          "where": ", ".join(up)})
        for g in _groups(recs):
            notes.append({"severity": "warning", "code": "FDN-COMB",
                          "message": f"footings {', '.join(g)} overlap: design a combined footing or raft for this group",
                          "where": ", ".join(g)})
        total = sum((f["quantities"]["plan_area"] if f.get("quantities") else f["Bx"] * f["By"]) for f in recs
                    if f.get("type") not in ("fdn.raft.flat", "fdn.pile.cap"))
        xs = [c.x for c in self.model.scheme.columns]
        ys = [c.y for c in self.model.scheme.columns]
        plan_area = (max(xs) - min(xs)) * (max(ys) - min(ys))
        if total > 0.5 * plan_area:
            notes.append({"severity": "warning", "code": "FDN-RAFT",
                          "message": f"isolated footings cover {100 * total / plan_area:.0f} % of the building footprint; "
                                     "a raft is usually more economical above about 50 %"})
        if basis.sbc < 100:
            notes.append({"severity": "warning", "code": "FDN-PILES",
                          "message": f"SBC {basis.sbc:.0f} kN/m2 is below 100: too low for shallow footings, consider piles "
                                     "(never chosen automatically: set a footing's type to fdn.pile.cap, with pile_layers or pile_capacity in the design basis)"})


def _arrange(model, pads, loads):
    return _Arrange(model, pads, loads).run()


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
