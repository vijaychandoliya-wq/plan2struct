"""Column design to IS 456:2000 (cl 25 slenderness and minimum eccentricity, cl 39 biaxial
bending by strain compatibility) and IS 13920:2016 (cl 7: strong column / weak beam, capacity
shear, special confining hoops). Analysis in kN, m; design in N, mm."""
from __future__ import annotations

import math
from functools import lru_cache

import numpy as np

from ..codes import is456, is13920
from . import circular, joints as joint_design
from .common import BAR_AREA, floor_to

TIE = 8


def layouts(b: float, d: float, cover: float):
    """Symmetric bar layouts sorted by steel area: (n, dia, kx, ky).
    kx = intermediate bars on each face parallel to X (length b); ky on each face parallel to Y."""
    out = []
    for dia in (12, 16, 20, 25):
        for n in range(4, 25, 2):
            extra = n - 4
            if extra % 2:
                continue
            half = extra // 2
            kx = round(half * b / (b + d))
            ky = half - kx
            area = n * BAR_AREA[dia]
            p = area / (b * d)
            if p < 0.008 - 1e-9 or p > 0.04:
                continue
            span_x = b - 2 * cover - dia
            span_y = d - 2 * cover - dia
            sx, sy = span_x / (kx + 1), span_y / (ky + 1)
            if min(sx, sy) - dia < max(dia, 25):        # clear spacing
                continue
            if max(sx, sy) > 300:                        # IS 456 cl 26.5.3.1(g)
                continue
            out.append((area, n, dia, kx, ky))
    out.sort()
    return [o[1:] for o in out]


def bar_xy(b, d, cover, n, dia, kx, ky):
    xb = b / 2 - cover - dia / 2          # cover = nominal cover to longitudinal bars
    yb = d / 2 - cover - dia / 2
    pts = []
    for y in (-yb, yb):
        for x in np.linspace(-xb, xb, kx + 2):
            pts.append((x, y))
    for x in (-xb, xb):
        for y in np.linspace(-yb, yb, ky + 2)[1:-1]:
            pts.append((x, y))
    return np.array(pts)


@lru_cache(maxsize=4096)
def curves(b, d, cover, n, dia, kx, ky, fck, fy):
    pts = bar_xy(b, d, cover, n, dia, kx, ky)
    a = np.full(len(pts), BAR_AREA[dia])
    cx = is456.interaction_curve(fck, fy, b, d, d / 2 - pts[:, 1], a)     # about X: depth along Y
    cy = is456.interaction_curve(fck, fy, d, b, b / 2 - pts[:, 0], a)     # about Y: depth along X
    return cx, cy


@lru_cache(maxsize=4096)
def rust_curves(b, d, cover, n, dia, kx, ky, fck, fy):
    """curves() computed by the Rust kernel: ((P, M) about X, (P, M) about Y) as float64 bytes."""
    from ..analysis.frame3d import rust_core
    k = rust_core().is456
    pts = bar_xy(b, d, cover, n, dia, kx, ky)
    a = [float(BAR_AREA[dia])] * len(pts)
    cx = k.interaction_curve(fck, fy, b, d, [float(v) for v in d / 2 - pts[:, 1]], a)
    cy = k.interaction_curve(fck, fy, d, b, [float(v) for v in b / 2 - pts[:, 0]], a)
    return cx, cy


def check_point(pu, mux, muy, b, d, lay, cover, fck, fy):
    """Biaxial check, IS 456 cl 39.6. Returns utilisation (<= 1 passes)."""
    n, dia, kx, ky = lay
    asc = n * BAR_AREA[dia]
    pz = is456.puz(fck, fy, b * d, asc)
    if pu >= pz:
        return 9.99
    cx, cy = curves(b, d, cover, n, dia, kx, ky, fck, fy)
    m1x = is456.moment_at(pu, cx)
    m1y = is456.moment_at(pu, cy)
    if m1x <= 0 or m1y <= 0:
        return 9.99
    an = is456.alpha_n(max(pu, 0.0), pz)
    return (mux / m1x) ** an + (muy / m1y) ** an


def _beta(model, li, col, axis):
    """Joint stiffness ratio sum(Kc)/(sum(Kc)+sum(Kb)) at level index li (IS 456 Annex E)."""
    lv = model.levels[li]
    if lv.kind == "foundation":
        return 0.0
    kc = 0.0
    for lj in (li - 1, li):
        if 0 <= lj < len(model.levels) - 1:
            h = model.levels[lj + 1].z - model.levels[lj].z
            if col.shape == "circle":
                I = math.pi * col.b ** 4 / 64
            else:
                I = col.b * col.d ** 3 / 12 if axis == "x" else col.d * col.b ** 3 / 12
            kc += I / h
    kb = 0.0
    group = "plinth" if lv.kind == "plinth" else "floor"
    for bm in model.scheme.beams:
        if bm.group != group:
            continue
        along_y = not bm.horizontal
        if (axis == "x") != along_y:
            continue
        if (abs(bm.x1 - col.x) < 0.01 and abs(bm.y1 - col.y) < 0.01) or (abs(bm.x2 - col.x) < 0.01 and abs(bm.y2 - col.y) < 0.01):
            bb, DD = bm.size(lv.name)
            kb += bb * DD ** 3 / 12 / bm.length
    return kc / (kc + kb) if kc + kb > 0 else 1.0


def _shallow_depth(model, li, col, axis=None):
    """Depth (m) of the shallower beam framing into the column at the level above storey li, cl 25.1.3(b).

    axis "x" or "y" takes the beams that set the column's stiffness ratio in that direction (see _beta),
    so the unsupported length and the effective length factor refer to the same frame. None takes every
    beam framing in. Returns None when no beam frames into the column."""
    nxt = model.levels[li + 1]
    group = "plinth" if nxt.kind == "plinth" else "floor"
    found = []
    for bm in model.scheme.beams:
        if bm.group != group:
            continue
        if axis is not None and (axis == "x") != (not bm.horizontal):
            continue
        if (abs(bm.x1 - col.x) < .01 and abs(bm.y1 - col.y) < .01) or (abs(bm.x2 - col.x) < .01 and abs(bm.y2 - col.y) < .01):
            found.append(bm.size(nxt.name)[1])
    return min(found) if found else None


JOINT_TOL = 0.01   # m: a beam end within this distance (in x and in y) of a column frames into it


def joint_beam_moments(model, beams_design, li, col):
    """Sum of beam moment capacities at a joint for sway in X and Y (IS 13920 cl 7.2.1).

    This scans every beam; design_columns uses JointBeams, which gives the same results
    from an index. This function is the reference the index is tested against."""
    lv = model.levels[li]
    out = {}
    for axis, horiz in (("X", True), ("Y", False)):
        left = right = (0.0, 0.0)
        for key, bd in beams_design.items():
            if not key.startswith(lv.name + ":"):
                continue
            if (abs(bd["y1"] - bd["y2"]) < 1e-6) != horiz:
                continue
            if abs(bd["x1"] - col.x) < JOINT_TOL and abs(bd["y1"] - col.y) < JOINT_TOL:
                right = tuple(bd["cap"]["L"])          # beam starts here and runs +X / +Y
            elif abs(bd["x2"] - col.x) < JOINT_TOL and abs(bd["y2"] - col.y) < JOINT_TOL:
                left = tuple(bd["cap"]["R"])
        out[axis] = max(left[0] + right[1], left[1] + right[0])   # kNm
    return out


class JointBeams:
    """joint_beam_moments for one set of beam designs, without scanning every beam per joint.

    Beam ends are indexed by level, direction and a grid of JOINT_TOL cells. A query takes
    the beams with an end in the cells around the joint, applies exactly the tests of
    joint_beam_moments in the original beam order (so a later beam still overrides an
    earlier one), and caches the answer: beam designs do not change while columns are
    designed."""

    def __init__(self, model, beams_design: dict):
        self.model = model
        self._ends: dict[tuple, list] = {}          # (level, horizontal, end, cell) -> [(order, bd)]
        self._cache: dict[tuple, dict] = {}
        names = [lv.name for lv in model.levels]
        for order, (key, bd) in enumerate(beams_design.items()):
            horiz = abs(bd["y1"] - bd["y2"]) < 1e-6
            for name in names:
                if key.startswith(name + ":"):
                    for end, (x, y) in ((1, (bd["x1"], bd["y1"])), (2, (bd["x2"], bd["y2"]))):
                        self._ends.setdefault((name, horiz, end, self._cell(x, y)), []).append((order, bd))

    @staticmethod
    def _cell(x: float, y: float) -> tuple[int, int]:
        return math.floor(x / JOINT_TOL), math.floor(y / JOINT_TOL)

    def _near(self, name: str, horiz: bool, x: float, y: float) -> list:
        """Beams of a level and direction with either end in the 5 x 5 cells around (x, y),
        in their original order. Any end within JOINT_TOL lies in the inner 3 x 3; the outer
        ring absorbs rounding of the cell division."""
        cx, cy = self._cell(x, y)
        found = {}
        for end in (1, 2):
            for i in range(cx - 2, cx + 3):
                for j in range(cy - 2, cy + 3):
                    for order, bd in self._ends.get((name, horiz, end, (i, j)), ()):
                        found[order] = bd
        return [found[k] for k in sorted(found)]

    def framing(self, li: int, col) -> dict:
        """The beam ending at the column and the beam starting from it, along each axis, as
        {"X": (left, right), "Y": (left, right)} of beam records or None. Same tests, same override order as
        moments()."""
        name = self.model.levels[li].name
        out = {}
        for axis, horiz in (("X", True), ("Y", False)):
            left = right = None
            for bd in self._near(name, horiz, col.x, col.y):
                if abs(bd["x1"] - col.x) < JOINT_TOL and abs(bd["y1"] - col.y) < JOINT_TOL:
                    right = bd
                elif abs(bd["x2"] - col.x) < JOINT_TOL and abs(bd["y2"] - col.y) < JOINT_TOL:
                    left = bd
            out[axis] = (left, right)
        return out

    def moments(self, li: int, col) -> dict:
        """Same as joint_beam_moments(model, beams_design, li, col)."""
        key = (li, col.x, col.y)
        if key not in self._cache:
            name = self.model.levels[li].name
            out = {}
            for axis, horiz in (("X", True), ("Y", False)):
                left = right = (0.0, 0.0)
                for bd in self._near(name, horiz, col.x, col.y):
                    if abs(bd["x1"] - col.x) < JOINT_TOL and abs(bd["y1"] - col.y) < JOINT_TOL:
                        right = tuple(bd["cap"]["L"])
                    elif abs(bd["x2"] - col.x) < JOINT_TOL and abs(bd["y2"] - col.y) < JOINT_TOL:
                        left = tuple(bd["cap"]["R"])
                out[axis] = max(left[0] + right[1], left[1] + right[0])   # kNm
            self._cache[key] = out
        return dict(self._cache[key])


def design_columns(model, res, cmb, beams_design) -> dict:
    basis = model.project.basis
    lay = res.layout
    fck, fy = basis.fck_column, basis.fy
    cover = basis.cover_column
    levels = model.levels
    names = [lv.name for lv in levels]
    cols = {c.id: c for c in model.scheme.columns}
    out = {}
    # ---------------------------------------------------------------- per storey
    for key, e in model.col_el.items():
        lname, cid = key.split(":")
        li = names.index(lname)
        c = cols[cid]
        b, d = c.b * 1000, c.d * 1000
        h = (levels[li + 1].z - levels[li].z) * 1000
        # cl 25.1.3(b): clear height to the underside of the shallower beam in each direction
        D_any = _shallow_depth(model, li, c)
        D_any = 0.4 if D_any is None else D_any
        Dx = _shallow_depth(model, li, c, "x")
        Dy = _shallow_depth(model, li, c, "y")
        Dx = D_any if Dx is None else Dx
        Dy = D_any if Dy is None else Dy
        l0 = h - D_any * 1000                  # clear height, shallowest beam (used for IS 13920 confinement)
        l0x, l0y = h - Dx * 1000, h - Dy * 1000
        kx = is456.effective_length_factor(_beta(model, li, c, "x"), _beta(model, li + 1, c, "x"), sway=True)
        ky = is456.effective_length_factor(_beta(model, li, c, "y"), _beta(model, li + 1, c, "y"), sway=True)
        lex, ley = kx * l0x, ky * l0y
        ex_min = is456.min_eccentricity(l0x, d)
        ey_min = is456.min_eccentricity(l0y, b)
        sl = lay.col[e]
        pts = []
        for cb in cmb:
            g = cb["g"][sl]
            E = cb["e"][sl] * cb["f"] if cb["e"] is not None else np.zeros(12)
            for end, (ip, imx, imy, sgn) in (("bottom", (0, 4, 5, 1)), ("top", (6, 10, 11, -1))):
                sm = model.slab_col_moments.get((key, end))        # a flat slab's gravity moment into the column (IS 456 cl 31.4.5)
                for s in ((1, -1) if cb["e"] is not None else (1,)):
                    pu = (sgn * g[ip] + s * E[ip]) * 1e3
                    mux = (abs(g[imx]) + E[imx]) * 1e6
                    muy = (abs(g[imy]) + E[imy]) * 1e6
                    if sm:
                        mux += (cb["gd"] * sm["mux"][0] + cb["gl"] * sm["mux"][1]) * 1e6
                        muy += (cb["gd"] * sm["muy"][0] + cb["gl"] * sm["muy"][1]) * 1e6
                    if is456.is_slender(lex, d):
                        mux += is456.additional_moment(max(pu, 0), lex, d)
                    if is456.is_slender(ley, b):
                        muy += is456.additional_moment(max(pu, 0), ley, b)
                    pts.append((pu, mux, muy, cb["name"] + (" (+E)" if s > 0 else " (-E)") * (cb["e"] is not None), end,
                                cb["seismic"]))
        circ = c.shape == "circle"
        helical = circ and c.type == "col.rc.helical"
        opts = circular.layouts(b, cover) if circ else layouts(b, d, cover)
        out[key] = {"key": key, "id": cid, "level": lname, "storey": f"{lname} to {names[li + 1]}",
                    "b": b, "d": d, "h": h, "l0": l0, "lex": lex, "ley": ley, "kx": kx, "ky": ky,
                    "ex_min": ex_min, "ey_min": ey_min, "points": pts, "options": opts, "opt": 0,
                    "x": c.x, "y": c.y, "li": li, "circle": circ, "helical": helical,
                    "bonus_td": circular.helix_td(b, cover, fck, fy) if helical else None}
    # ---------------------------------------------------------------- choose steel
    rust = model.frame.solver == "rust"
    if rust:
        from ..analysis.frame3d import rust_core
        kernel = rust_core().is456
        for cd in out.values():
            if not cd["circle"]:
                cd["_pts"] = np.array([p[:3] for p in cd["points"]], "<f8").reshape(-1, 3).tobytes()

    def evaluate(cd, k):
        if cd["circle"]:                       # the polygon section kernel (numpy), whichever solver ran the frame
            return circular.evaluate(cd, k, fck, fy, cover)
        if rust:
            return evaluate_rust(cd, k)
        return evaluate_python(cd, k)

    def evaluate_rust(cd, k):
        n, dia, kx_, ky_ = cd["options"][k]
        pz = is456.puz(fck, fy, cd["b"] * cd["d"], n * BAR_AREA[dia])
        cx, cy = rust_curves(cd["b"], cd["d"], cover, n, dia, kx_, ky_, fck, fy)
        worst, i = kernel.column_utilisation(cd["_pts"], cd["ex_min"], cd["ey_min"], pz, *cx, *cy)
        if i is None:
            return worst, None
        pu, mux, muy, name, end, _ = cd["points"][i]
        return worst, (pu / 1e3, mux / 1e6, muy / 1e6, name, end)

    def evaluate_python(cd, k):
        lay_ = cd["options"][k]
        worst, gov = 0.0, None
        for pu, mux, muy, name, end, _ in cd["points"]:
            u1 = check_point(pu, max(mux, abs(pu) * cd["ex_min"]), muy, cd["b"], cd["d"], lay_, cover, fck, fy)
            u2 = check_point(pu, mux, max(muy, abs(pu) * cd["ey_min"]), cd["b"], cd["d"], lay_, cover, fck, fy)
            u = max(u1, u2)
            if u > worst:
                worst, gov = u, (pu / 1e3, mux / 1e6, muy / 1e6, name, end)
        return worst, gov

    for cd in out.values():
        cd["opt"] = None
        for k in range(len(cd["options"])):
            u, gov = evaluate(cd, k)
            if u <= 1.0:
                cd["opt"], cd["util"], cd["gov"] = k, u, gov
                break
        if cd["opt"] is None:
            cd["opt"] = len(cd["options"]) - 1 if cd["options"] else None
            if cd["opt"] is not None:
                cd["util"], cd["gov"] = evaluate(cd, cd["opt"])
            else:
                cd["util"], cd["gov"] = 9.99, None

    # ---------------------------------------------------------------- strong column / weak beam
    def mcap(cd, axis):
        """Smallest moment capacity over the seismic design axial loads (kNm)."""
        if cd is None or cd["opt"] is None:
            return 0.0
        n, dia, kx, ky = cd["options"][cd["opt"]]
        if cd["circle"]:
            return circular.mcap(cd, cd["opt"], axis, fck, fy, cover) / 1e6
        ps = [p[0] for p in cd["points"] if p[5]] or [p[0] for p in cd["points"]]
        if rust:
            cx, cy = rust_curves(cd["b"], cd["d"], cover, n, dia, kx, ky, fck, fy)
            return kernel.min_moment_at(np.array(ps, "<f8").tobytes(), *(cx if axis == "x" else cy)) / 1e6
        cx, cy = curves(cd["b"], cd["d"], cover, n, dia, kx, ky, fck, fy)
        cur = cx if axis == "x" else cy
        return min(is456.moment_at(p, cur) for p in ps) / 1e6

    joints = JointBeams(model, beams_design)
    scwb = []
    for it in range(12):
        bumped = False
        scwb = []
        for c in model.scheme.columns:
            for li in range(1, len(levels) - 1):
                below = out.get(f"{names[li - 1]}:{c.id}")
                above = out.get(f"{names[li]}:{c.id}")
                if below is None or above is None:
                    continue
                mb = joints.moments(li, c)
                for axis, beam_axis in (("y", "X"), ("x", "Y")):
                    if mb[beam_axis] <= 0:
                        continue
                    mc = mcap(below, axis) + mcap(above, axis)
                    ratio = mc / mb[beam_axis]
                    ok = ratio >= is13920.SCWB_FACTOR
                    scwb.append({"joint": f"{names[li]}:{c.id}", "dir": beam_axis, "Mc": mc, "Mb": mb[beam_axis],
                                 "ratio": ratio, "ok": ok})
                    if not ok:
                        for cd in (below, above):
                            if cd["opt"] is not None and cd["opt"] + 1 < len(cd["options"]):
                                cd["opt"] += 1
                                cd["util"], cd["gov"] = evaluate(cd, cd["opt"])
                                bumped = True
        if not bumped:
            break

    # ---------------------------------------------------------------- joint shear (IS 13920 cl 9)
    # The pull on a joint is the beams' steel, which is inflated while a beam framing in still fails and is about to be
    # resized, and columns only ever grow. So a column is not asked to grow for a joint until its beams have settled.

    def _end_kind(bd, joint_end):
        """Condition of a beam's end at the joint: the beam record's ends are (start, far)."""
        return bd["ends"][joint_end] if bd is not None and bd.get("ends") else "rigid"

    for c in (model.scheme.columns if basis.joint_shear else ()):
        for li in range(1, len(levels)):
            below = out.get(f"{names[li - 1]}:{c.id}")
            above = out.get(f"{names[li]}:{c.id}") if li < len(levels) - 1 else None
            if below is None:
                continue
            frame = joints.framing(li, c)
            # a free end is detached from the joint; a pinned one still confines it but pulls nothing
            beams_at = {ax: tuple(None if _end_kind(bd, end) == "free" else bd
                                  for bd, end in zip(pair, (1, 0))) for ax, pair in frame.items()}
            if not any(bd is not None for pair in beams_at.values() for bd in pair):
                continue
            gov = min((cd for cd in (below, above) if cd is not None), key=lambda cd: cd["b"] * cd["d"])
            h_j = sum(cd["h"] for cd in (below, above) if cd is not None) / (2 if above is not None else 1)
            sizes = {"X": (gov["b"], gov["d"]), "Y": (gov["d"], gov["b"])}       # (depth along the beams, breadth across)
            conf = {ax: tuple(joint_design.confined(bd, sizes[ax][1]) for bd in pair) for ax, pair in beams_at.items()}
            faces = sum(sum(f) for f in conf.values())
            opposite = any(all(f) for f in conf.values())
            failed = False
            stable = not any(bd is not None and bd["resize"] for pair in frame.values() for bd in pair)
            for ax, (left, right) in beams_at.items():
                wj, bc = sizes[ax]
                r = joint_design.joint_shear(fck, fy, left, right, wj, bc, h_j, faces,
                                             _end_kind(left, 1), _end_kind(right, 0), opposite)
                if r is not None:
                    gov.setdefault("joint_shear", []).append({"joint": f"{names[li]}:{c.id}", "level": names[li],
                                                              "dir": ax, "stable": stable, **r})
                    failed = failed or not r["ok"]
            if failed and stable and not gov["circle"]:
                # the size that would pass (in mm), so the pipeline can grow the column in one step
                sized = joint_design.grow_for_joint(fck, fy, beams_at, gov["b"], gov["d"], h_j, c.fixed)
                if sized is not None:
                    prev = gov.get("grow_to") or (0.0, 0.0)
                    gov["grow_to"] = (max(prev[0], sized[0] / 1000), max(prev[1], sized[1] / 1000))

    # ---------------------------------------------------------------- detailing: steel never reduces downwards
    # bars of a storey lap onto the bars of the storey below, so a lower storey keeps at least the layout above
    for c in model.scheme.columns:
        for li in range(len(levels) - 2, 0, -1):
            above = out.get(f"{names[li]}:{c.id}")
            below = out.get(f"{names[li - 1]}:{c.id}")
            if (below is None or above is None or above["opt"] is None or below["opt"] is None
                    or below["options"] != above["options"] or below["opt"] >= above["opt"]):
                continue
            below["opt"] = above["opt"]
            below["util"], below["gov"] = evaluate(below, below["opt"])
            below["carried_from"] = names[li]

    # ---------------------------------------------------------------- shear and confinement
    for key, cd in out.items():
        c = cols[cd["id"]]
        checks = []
        status, resize = "ok", None
        if cd["opt"] is None or cd["util"] > 1.0:
            status = "fail"
            resize = "grow"
            checks.append({"ok": False, "text": f"no bar layout up to 4 % passes (utilisation {cd['util']:.2f}); enlarge column"})
        n, dia, kx, ky = cd["options"][cd["opt"]] if cd["opt"] is not None else (4, 12, 0, 0)
        b, d, h = cd["b"], cd["d"], cd["h"]
        asc = n * BAR_AREA[dia]
        sl = lay.col[model.col_el[key]]
        v_an = 0.0
        for cb in cmb:
            g = cb["g"][sl]
            E = cb["e"][sl] * cb["f"] if cb["e"] is not None else np.zeros(12)
            v_an = max(v_an, abs(g[1]) + E[1], abs(g[2]) + E[2], abs(g[7]) + E[7], abs(g[8]) + E[8])
        v_an *= 1e3
        li = cd["li"]
        v_cap = 0.0
        if li + 1 < len(levels) and levels[li + 1].kind != "foundation":
            mb = joints.moments(li + 1, c)
            v_cap = 1.4 * max(mb.values()) * 1e6 / h        # IS 13920 cl 7.5
        vu = max(v_an, v_cap)
        if cd["circle"]:
            tie, tchecks, tfail, tv, tc = circular.hoop_design(cd, n, dia, vu, fck, fy, cover)
            checks.extend(tchecks)
            if tfail:
                status, resize = "fail", "grow"
            if cd["helical"]:
                checks.append({"ok": True, "text": (
                    f"helix {tie['dia']} mm at {tie['s_lo']:.0f} mm pitch: volume ratio meets cl 39.4, strength taken as "
                    f"{circular.HELIX_BONUS:g} x that of a tied column" if tie.get("bonus") else
                    f"helix {tie['dia']} mm at {tie['s_lo']:.0f} mm pitch: cl 39.4's volume ratio cannot be met within "
                    f"25 mm / 3 phi pitch, so the 1.05 factor is not taken (strength as a tied column)")})
        else:
            p_min = min(p[0] for p in cd["points"]) * 1e3
            delta = min(1 + 3 * max(p_min, 0) / (b * d * fck), 1.5)                 # IS 456 cl 40.2.2
            dmin = min(b, d)
            deff = dmin - cover - dia / 2
            tv = vu / (b * deff)
            tc = delta * is456.tau_c(100 * asc / 2 / (b * d), fck)
            if tv > is456.tau_c_max(fck):
                status, resize = "fail", "grow"
                checks.append({"ok": False, "text": f"shear stress {tv:.2f} > tau_c,max"})
            lo = is13920.confining_length(max(b, d), cd["l0"])
            tie = None
            for td in (8, 10, 12):
                hc = cover - td                                                      # clear cover to the hoop
                core_l, core_s = max(b, d) - 2 * hc, min(b, d) - 2 * hc               # to outside of hoop
                legs_long = max(2, math.ceil(core_l / 300 - 1e-9) + 1)
                legs_short = max(2, math.ceil(core_s / 300 - 1e-9) + 1)
                hh = max(core_l / (legs_long - 1), core_s / (legs_short - 1))      # h <= 300 with crossties
                ak = core_l * core_s
                a1 = BAR_AREA[td]
                s_conf = is13920.confining_spacing(dmin, dia)
                k1 = 0.18 * hh * fck / fy * (b * d / ak - 1)
                k2 = 0.05 * hh * fck / fy
                s_ash = a1 / max(k1, k2)
                vus = max(vu - tc * b * deff, 0)
                legs = 2
                s_v = 0.87 * is456.stirrup_fy(fy) * legs * a1 * deff / vus if vus > 0 else math.inf   # cl 40.4
                s_lo = floor_to(min(s_conf, s_ash, s_v), 5)
                s_out = floor_to(min(dmin / 2, 16 * dia, 300, s_v, 48 * td), 5)
                if s_lo >= 65:
                    tie = {"dia": td, "s_lo": s_lo, "s_out": max(s_out, s_lo), "lo": lo, "legs_long": legs_long,
                           "legs_short": legs_short, "h": hh, "Ash": max(k1, k2) * s_lo}
                    break
            if tie is None:
                status, resize = "fail", "grow"
                checks.append({"ok": False, "text": "confining hoops closer than 65 mm required"})
                tie = {"dia": 12, "s_lo": 65, "s_out": 150, "lo": lo, "legs_long": legs_long, "legs_short": legs_short}
        if min(b, d) < is13920.MIN_COLUMN_DIM:
            checks.append({"ok": False, "text": f"least dimension {min(b, d):.0f} < 300 mm (IS 13920 cl 7.1.2)"})
            status, resize = "fail", "grow"
        if min(b, d) < 20 * dia:
            checks.append({"ok": False, "warn": True, "text": f"least dimension below 20 x bar diameter (IS 13920 cl 7.1.2)"})
        if lev_slender := (is456.is_slender(cd["lex"], d) or is456.is_slender(cd["ley"], b)):
            checks.append({"ok": True, "text": f"slender (lex/D {cd['lex'] / d:.1f}, ley/b {cd['ley'] / b:.1f}): additional moments included (IS 456 cl 39.7.1)"})
        if cd.get("carried_from"):
            checks.append({"ok": True, "text": f"longitudinal bars carried down from the {cd['carried_from']} storey "
                                               f"(steel is not reduced below a storey; laps in the central half of the column per IS 13920)"})
        gov_name = cd["gov"][3] if cd["gov"] else "-"
        if cd["circle"]:
            checks.append({"ok": cd["util"] <= 1.0, "text": f"resultant moment against the strain-compatibility surface of the circle "
                           f"{cd['util']:.2f} <= 1.0 (IS 456 cl 39.1, 39.5) at {gov_name}"})
        else:
            checks.append({"ok": cd["util"] <= 1.0, "text": f"biaxial interaction {cd['util']:.2f} <= 1.0 (IS 456 cl 39.6) at {gov_name}"})
        loading = circular.loading_class(*(cd["gov"][0] * 1e3, cd["gov"][1] * 1e6, cd["gov"][2] * 1e6), cd["ex_min"], cd["ey_min"], b, d) \
            if cd["gov"] else {"class": "none", "ex": None, "ey": None}
        my_scwb = [s for s in scwb if s["joint"].endswith(":" + cd["id"]) and s["joint"].split(":")[0] == levels[li + 1].name]
        for s in my_scwb:
            checks.append({"ok": s["ok"], "text": f"strong column/weak beam at {levels[li + 1].name} ({s['dir']}): "
                           f"{s['Mc']:.0f}/{s['Mb']:.0f} = {s['ratio']:.2f} >= 1.4 (IS 13920 cl 7.2.1)"})
            if not s["ok"]:
                status, resize = "fail", "grow"
        for js in cd.get("joint_shear", ()):
            kind = {4: "all four faces", 3: "three faces"}.get(js["faces"], f"{js['faces']} of 4 faces")
            checks.append({"ok": js["ok"], "text": (
                f"beam-column joint at {js['level']} (beams along {js['dir']}): shear {js['Vj']:.0f} kN "
                f"{'<=' if js['ok'] else '>'} {js['Vc']:.0f} kN = {js['coef']:g} sqrt(fck) x {js['bj']:.0f} x {js['wj']:.0f} mm "
                f"(beams confine {kind}; bars pull {js['T']:.0f} kN at 1.25 fy, column shear {js['Vcol']:.0f} kN) "
                "(IS 13920 cl 9)")})
            if not js["ok"]:
                status = "fail"
                resize = "grow" if js["stable"] else resize
        ag = circular.area(b) if cd["circle"] else b * d
        if tie.get("kind") == "helix":
            ties_text = f"helix {tie['dia']} @ {tie['s_lo']:.0f} pitch" + (", 1.05 x strength" if tie.get("bonus") else "")
        elif cd["circle"]:
            ties_text = f"hoops {tie['dia']} @ {tie['s_lo']:.0f} (lo {tie['lo']:.0f}), @ {tie['s_out']:.0f} elsewhere"
        else:
            ties_text = f"{tie['dia']} @ {tie['s_lo']:.0f} (lo {tie['lo']:.0f}), @ {tie['s_out']:.0f} elsewhere"
        cd.update({"bars": [n, dia], "layout": [n, dia, kx, ky], "p": 100 * asc / ag, "asc": asc,
                   "ties": tie, "Vu": vu / 1e3, "v_cap": v_cap / 1e3, "tv": tv, "tc": tc, "loading": loading,
                   "text": {"main": f"{n}-{dia}", "ties": ties_text},
                   "checks": checks, "status": status, "resize": resize,
                   "governing": cd.get("gov")})
        for k in ("points", "options", "_pts", "_mcap", "_arr"):
            cd.pop(k, None)
    return out, scwb
