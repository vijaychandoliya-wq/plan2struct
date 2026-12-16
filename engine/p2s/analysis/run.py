"""Run the analyses: gravity (gross sections), wind and seismic (cracked sections, IS 1893
cl 6.4.3.1), equivalent static base shear (cl 7.6), modal response spectrum with CQC (cl 7.7),
scaling to the static base shear (cl 7.7.3), accidental torsion (cl 7.8.2), drift (cl 7.11.1)
and the torsional irregularity check (Table 5).

Every load case is turned into one flat result vector with a fixed layout, so combinations
are plain vector arithmetic:
  beams   : My (sagging +), Vz, T at N_ST stations from face to face of supports
  columns : the 12 local end forces (see frame3d.Frame.end_forces)
  supports: 6 global reactions per foundation node
  drift   : (dx, dy) per column per storey
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field

import numpy as np

from ..codes import is1893
from .build import G_ACC, Model
from . import frame_io, patterns
from .frame3d import LoadCase, rust_core

N_ST = 7


@dataclass
class Layout:
    n: int = 0
    beam: dict = field(default_factory=dict)       # element -> slice (3 * N_ST)
    col: dict = field(default_factory=dict)        # element -> slice (12)
    react: dict = field(default_factory=dict)      # node -> slice (6)
    drift: dict = field(default_factory=dict)      # element -> slice (2)
    xs: dict = field(default_factory=dict)         # beam element -> station positions (m from node 1)

    def take(self, k):
        s = slice(self.n, self.n + k)
        self.n += k
        return s


@dataclass
class Results:
    model: Model
    layout: Layout
    vec: dict = field(default_factory=dict)
    modal: dict = field(default_factory=dict)
    seismic: dict = field(default_factory=dict)
    drift: list = field(default_factory=list)
    torsion: list = field(default_factory=list)
    mode_shapes: list = field(default_factory=list)
    gravity_check: dict = field(default_factory=dict)
    patterns: "patterns.PatternSet" = field(default_factory=lambda: patterns.PatternSet())


def _layout(m: Model) -> Layout:
    f = m.frame
    lay = Layout()
    col_at = {}
    for key, e in m.col_el.items():
        lvl, cid = key.split(":")
        c = next(c for c in m.scheme.columns if c.id == cid)
        col_at[(round(c.x, 3), round(c.y, 3))] = c
    touch = {}
    for el in f.elements:
        for n in (el.n1, el.n2):
            touch[n] = touch.get(n, 0) + 1
    for key, e in m.beam_el.items():
        el = f.elements[e]
        L = f.length(e)
        horiz = abs(f.xyz[el.n1][1] - f.xyz[el.n2][1]) < 1e-6

        def half(n):
            c = col_at.get((round(f.xyz[n][0], 3), round(f.xyz[n][1], 3)))
            if c is None:
                return 0.0 if touch[n] == 1 and not f.is_support(n) else 0.115     # a cantilever tip is designed to its end
            return (c.b if horiz else c.d) / 2
        a, b = half(el.n1), L - half(el.n2)
        lay.xs[e] = np.linspace(a, b, N_ST)
        lay.beam[e] = lay.take(3 * N_ST)
    for e in m.col_el.values():
        lay.col[e] = lay.take(12)
    for n in f.support_nodes():
        lay.react[n] = lay.take(6)
    for e in m.col_el.values():
        lay.drift[e] = lay.take(2)
    return lay


def _vector(m: Model, lay: Layout, u: np.ndarray, case: LoadCase | None, lateral: bool) -> np.ndarray:
    f = m.frame
    out = np.zeros(lay.n)
    for e, sl in lay.beam.items():
        fe = f.end_forces(u, e, lateral, case)
        st = f.stations(e, fe, lay.xs[e], case)
        out[sl] = np.r_[st["My"], st["Vz"], st["T"]]
    for e, sl in lay.col.items():
        out[sl] = f.end_forces(u, e, lateral, case)
    R = f.reactions(u, case, lateral)
    for n, sl in lay.react.items():
        out[sl] = R[n]
    for e, sl in lay.drift.items():
        el = f.elements[e]
        out[sl] = u[6 * el.n2:6 * el.n2 + 2] - u[6 * el.n1:6 * el.n1 + 2]
    return out


def _rust_vector(m: Model, lay: Layout):
    """_vector computed by the Rust kernel: the model is parsed and its element stiffness
    formed once, and each call recovers the whole vector in one pass."""
    rec = rust_core().Recovery(
        frame_io.dumps(m.frame, []),
        beams=[(e, sl.start, [float(x) for x in lay.xs[e]]) for e, sl in lay.beam.items()],
        columns=[(e, sl.start) for e, sl in lay.col.items()],
        reactions=[(n, sl.start) for n, sl in lay.react.items()],
        drift=[(e, sl.start) for e, sl in lay.drift.items()],
        size=lay.n,
    )

    def vector(u: np.ndarray, case: LoadCase | None, lateral: bool) -> np.ndarray:
        cj = None if case is None else json.dumps(frame_io.case_to_dict(case, lateral))
        out = rec.vector(np.ascontiguousarray(u, "<f8").tobytes(), cj, lateral)
        return np.frombuffer(out, "<f8").copy()
    return vector


def _pattern_note(m: Model, ps) -> None:
    """Replace the panel-level LD-PATTERN note of the builder with what the beam lines actually needed."""
    m.notes[:] = [n for n in m.notes if n["code"] != "LD-PATTERN"]
    multi = [ln for ln in ps.lines if len(ln.spans) > 1]
    need = ps.patterned()
    if not multi:
        return
    if need:
        worst = max(need, key=lambda ln: ln.ratio)
        m.notes.append({"severity": "info", "code": "LD-PATTERN", "where": "", "message":
                        f"imposed load is over 3/4 of dead load on {len(need)} of {len(multi)} continuous beam lines "
                        f"(worst {worst.line} at {worst.level}, {worst.ratio:.2f}): live-load patterns run on them, "
                        f"{len(ps.cases)} extra load case{'s' if len(ps.cases) != 1 else ''} (IS 456 cl 22.4.1)"})
    else:
        m.notes.append({"severity": "info", "code": "LD-PATTERN", "where": "", "message":
                        "imposed load <= 3/4 dead load on every span of every continuous beam line: full imposed "
                        "load on all spans is used (IS 456 cl 22.4.1(b))"})


def _vectoriser(m: Model, lay: Layout):
    """A function (u, case, lateral) -> result vector, on the frame's solver."""
    if m.frame.solver == "rust":
        return _rust_vector(m, lay)
    return lambda u, case, lateral: _vector(m, lay, u, case, lateral)


def _cqc(R: np.ndarray, w: np.ndarray, zeta: float = 0.05) -> np.ndarray:
    nm = len(w)
    rho = np.array([[is1893.cqc_rho(w[i], w[j], zeta) for j in range(nm)] for i in range(nm)])
    return np.sqrt(np.maximum(np.einsum("iq,ij,jq->q", R, rho, R), 0.0))


def analyse(m: Model) -> Results:
    b = m.project.basis
    f = m.frame
    lay = _layout(m)
    res = Results(m, lay)
    vector = _vectoriser(m, lay)

    # ------------------------------------------------ gravity and wind
    res.patterns = patterns.build(m)             # live-load arrangements for the lines that need them (cl 22.4.1)
    grav = f.solve([m.cases["DL"], m.cases["LL"], *res.patterns.cases], lateral=False)
    for k, u in grav.items():
        res.vec[k] = vector(u, m.cases[k], False)
    _pattern_note(m, res.patterns)
    wind = f.solve([m.cases["WLX"], m.cases["WLY"]], lateral=True)
    for k, u in wind.items():
        res.vec[k] = vector(u, m.cases[k], True)

    applied = {k: -sum(v[2] for v in m.cases[k].nodal.values())
               + -sum((bb - a) * (qa + qb) / 2 for e, pcs in m.cases[k].dist.items() for a, bb, qa, qb in pcs)
               for k in ("DL", "LL")}
    reacted = {k: float(sum(res.vec[k][sl][2] for sl in lay.react.values())) for k in ("DL", "LL")}
    res.gravity_check = {k: {"applied": applied[k], "reactions": reacted[k]} for k in ("DL", "LL")}

    # ------------------------------------------------ seismic weights and static base shear
    levels = m.seismic
    W = sum(s["W"] for s in levels)
    h = max(s["h"] for s in levels)
    out = {"W": W, "h": h, "zone": b.zone, "Z": is1893.ZONE_FACTOR[b.zone], "I": b.importance,
           "R": b.response_reduction, "soil": b.soil, "levels": []}
    dims = {"X": levels[0]["bx"], "Y": levels[0]["by"]}
    for d in ("X", "Y"):
        ta = is1893.ta_empirical(h, dims[d], b.frame_type)
        sa = is1893.sa_by_g(ta, b.soil, "static")
        ah = is1893.ah(b.zone, b.importance, b.response_reduction, sa)
        vb_static = ah * W
        vb_min = is1893.MIN_BASE_SHEAR_RATIO[b.zone] * W
        out[d] = {"Ta": ta, "Sa_g": sa, "Ah": ah, "VB_static": vb_static, "VB_min": vb_min,
                  "VB_design": max(vb_static, vb_min)}
    out["dynamic_required"] = is1893.dynamic_required(b.zone, h, regular=True)

    # equivalent static and accidental torsion cases (forces at the centre of mass)
    st_cases = []
    for d in ("X", "Y"):
        Q = is1893.vertical_distribution([s["W"] for s in levels], [s["h"] for s in levels], out[d]["VB_design"])
        eq, tor = LoadCase(f"EQ{d}"), LoadCase(f"TOR{d}")
        for k, (s, q) in enumerate(zip(levels, Q)):
            bperp = s["by"] if d == "X" else s["bx"]
            eq.master[k] = np.array([q, 0, 0] if d == "X" else [0, q, 0], float)
            tor.master[k] = np.array([0, 0, q * 0.05 * bperp])
        out[d]["Q"] = Q
        st_cases += [eq, tor]
    static = f.solve(st_cases, lateral=True)
    for c in st_cases:
        res.vec[c.name] = vector(static[c.name], c, True)

    # ------------------------------------------------ modal analysis and response spectrum
    w, phi, mass = f.modal()
    T = 2 * math.pi / w
    nmode = len(w)
    nd = len(levels)
    rX = np.zeros(3 * nd); rX[0::3] = 1
    rY = np.zeros(3 * nd); rY[1::3] = 1
    Mtot = sum(s["W"] for s in levels) / G_ACC
    GX = phi.T @ (mass * rX)
    GY = phi.T @ (mass * rY)
    GR = phi.T @ (mass * np.tile([0, 0, 1.0], nd))
    MR = sum(mass[2::3])
    modal_rows = []
    cumx = cumy = 0.0
    for k in range(nmode):
        px, py, pr = GX[k] ** 2 / Mtot, GY[k] ** 2 / Mtot, GR[k] ** 2 / MR
        cumx += px
        cumy += py
        dom = max((px, "X"), (py, "Y"), (pr, "Torsion"))[1]
        modal_rows.append({"mode": k + 1, "T": T[k], "mx": px, "my": py, "mrz": pr, "sum_x": cumx, "sum_y": cumy,
                           "dominant": dom})
    res.modal = {"modes": modal_rows}

    for d, G in (("X", GX), ("Y", GY)):
        Sa = np.array([is1893.ah(b.zone, b.importance, b.response_reduction, is1893.sa_by_g(t, b.soil, "rsa"))
                       for t in T]) * G_ACC
        R = np.zeros((nmode, lay.n))
        Vmode = np.zeros(nmode)
        storey = np.zeros((nmode, nd))
        for k in range(nmode):
            q = phi[:, k] * G[k] * Sa[k] / w[k] ** 2
            u = f.expand(q)
            R[k] = vector(u, None, True)
            Vmode[k] = G[k] ** 2 * Sa[k]
            forces = mass * phi[:, k] * G[k] * Sa[k]
            fdir = forces[0::3] if d == "X" else forces[1::3]
            storey[k] = np.cumsum(fdir[::-1])[::-1]
        vb = float(_cqc(Vmode[:, None], w)[0])
        scale = max(1.0, out[d]["VB_design"] / vb)
        res.vec[f"RSA{d}"] = _cqc(R, w) * scale
        res.vec[f"E{d}"] = res.vec[f"RSA{d}"] + np.abs(res.vec[f"TOR{d}"])
        sv = _cqc(storey, w) * scale
        out[d].update({"VB_rsa": vb, "scale": scale,
                       "storey_shear": [{"level": s["level"], "V": float(v)} for s, v in zip(levels, sv)]})
    out["levels"] = [{"level": s["level"], "h": s["h"], "W": s["W"], "cm": s["cm"]} for s in levels]
    res.seismic = out

    # mode shapes for the viewer (first three modes, scaled to unit max displacement)
    for k in range(min(3, nmode)):
        u = f.expand(phi[:, k])
        disp = u.reshape(-1, 6)[:, :3]
        s = np.max(np.abs(disp)) or 1.0
        res.mode_shapes.append({"mode": k + 1, "T": T[k], "disp": (disp / s).round(4).tolist()})

    # ------------------------------------------------ drift and torsional irregularity
    col_level = {}
    for key, e in m.col_el.items():
        col_level[e] = key.split(":")[0]
    names = [lv.name for lv in m.levels]
    for li in range(1, len(names) - 1):
        lvl = names[li]
        hgt = m.levels[li + 1].z - m.levels[li].z
        es = [e for e, n in col_level.items() if n == lvl]
        row = {"storey": f"{lvl} to {names[li + 1]}", "h": hgt}
        for d, comp in (("X", 0), ("Y", 1)):
            dr = max(res.vec[f"E{d}"][lay.drift[e]][comp] for e in es)
            row[f"drift_{d}"] = dr
            row[f"ratio_{d}"] = dr / hgt
            st = res.vec[f"EQ{d}"]
            vals = [abs(st[lay.drift[e]][comp]) for e in es]
            row[f"torsion_{d}"] = max(vals) / max(min(vals), 1e-12)
        row["ok"] = max(row["ratio_X"], row["ratio_Y"]) <= is1893.DRIFT_LIMIT
        res.drift.append(row)
    return res
