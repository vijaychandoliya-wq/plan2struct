"""Regenerate ``fixtures/section/benchmarks.json``, the oracle results for ``p2s.codes.section``.

Not collected by pytest. Run it with a Python that has the oracle, which the project
environment must NOT get (the tests only read the committed JSON):

    uv venv oracle-venv && uv pip install --python oracle-venv/bin/python structuralcodes
    oracle-venv/bin/python engine/tests/make_section_benchmarks.py

Oracle: structuralcodes 0.7.3 (Apache-2.0), used for what it is independent in: Marin
integration of a polygon with holes (shapely), its ParabolaRectangle law, its point-bar
integration and moment arms, and its axis/sign conventions. The IS 456 laws are fed to it:

* concrete: ParabolaRectangle, peak 0.446 fck (is456.FCD_FACTOR), eps_c2 = 0.002, eps_cu = 0.0035;
* bars: UserDefined law = Fig 23A steel stress (is456.steel_stress) less the concrete stress at
  the same strain (the displaced concrete, as is456.interaction_curve removes it), flat beyond
  +-0.01 strain (the law is extended to +-1e4 so the xu -> 0 limit of the family stays flat).

The ultimate strain plane is IS 456 cl 39.1 and is written out again here (``plane``), not
imported from the kernel: xu <= D with 0.0035 at the compressed face, otherwise the plane
through eps = 0.002 at 3D/7 (0.0035 - 0.75 eps_min at the face). Capacity at fixed N and fixed
compression direction is the root of N(tau) - n, found with brentq on the oracle's own
integrator. structuralcodes' built-in ``calculate_bending_strength`` is not used: its fixed-
pivot bisection keeps 0.0035 at the compressed face for every load, which is not the
cl 39.1 pivot above the balanced load (measured on a 300x500 section: 32.0 against 24.3 MN.m at
N = 2700 kN, i.e. +31 %, while below the xu = D load it equals the cl 39.1 plane to 4 digits).

Before the benchmark sections are computed the oracle is checked against
``is456.interaction_curve`` on plain rectangles; the deviations are stored in the JSON.
"""
from __future__ import annotations

import json
import math
import os
import platform
import sys

import numpy as np
import scipy
import shapely
import structuralcodes
from scipy.optimize import brentq
from shapely import affinity
from shapely.geometry import Point
from shapely.geometry import Polygon as SPoly
from structuralcodes.geometry import CompoundGeometry, PointGeometry, SurfaceGeometry
from structuralcodes.materials.basic import GenericMaterial
from structuralcodes.materials.constitutive_laws import ParabolaRectangle, UserDefined
from structuralcodes.sections import BeamSection

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from p2s.codes import is456                                                  # noqa: E402

OUT = os.path.join(HERE, "fixtures", "section", "benchmarks.json")
EPS_C2, EPS_CU = 0.002, 0.0035


# ---------------------------------------------------------------- oracle wrapper

def plane(tau: float, depth: float) -> tuple[float, float]:
    """IS 456 cl 39.1 ultimate plane eps(d) = eps_top - kappa d (compression positive), d from the
    compressed face. tau <= 1: xu = tau D. tau in (1, 2]: strain e = 0.002 (tau - 1) at the far face,
    eps_top = 0.0035 - 0.75 e, which keeps eps = 0.002 at 3D/7; tau = 2 is uniform 0.002."""
    if tau <= 1.0:
        return EPS_CU, EPS_CU / (tau * depth)
    e = EPS_C2 * (tau - 1.0)
    top = EPS_CU - 0.75 * e
    return top, max(top - e, 0.0) / depth


class Oracle:
    def __init__(self, outer, holes, bars, fck, fy):
        self.fck, self.fy = fck, fy
        poly = SPoly(outer, holes)
        cx, cy = poly.centroid.coords[0]
        self.cx, self.cy = cx, cy
        poly = affinity.translate(poly, -cx, -cy)
        fcd = is456.FCD_FACTOR * fck
        conc = GenericMaterial(density=2500.0, constitutive_law=ParabolaRectangle(
            fc=fcd, eps_0=-EPS_C2, eps_u=-EPS_CU))
        xo = np.concatenate([[-1e4], np.linspace(-0.01, 0.01, 4001), [1e4]])   # structuralcodes: tension positive
        eff = is456.steel_stress(-xo, fy) - is456.concrete_stress(-xo, fck)   # compression-positive law of the bar
        steel = GenericMaterial(density=7850.0, constitutive_law=UserDefined(xo, -eff))   # flat beyond +-0.01
        parts = [SurfaceGeometry(poly, conc, concrete=True)]
        for x, y, a in bars:
            parts.append(PointGeometry(Point(x - cx, y - cy), math.sqrt(4.0 * a / math.pi), steel))
        self.geo = CompoundGeometry(parts)
        self.integ = BeamSection(self.geo).section_calculator.integrator
        self.ring = np.array(poly.exterior.coords)[:-1]

    def resultants(self, tau: float, angle: float):
        """(N, Mx, My) in the kernel's convention (compression positive, Mx = sum F y, My = sum F x)."""
        u = np.array([math.cos(angle), math.sin(angle)])
        s = self.ring @ u
        smax, depth = float(s.max()), float(s.max() - s.min())
        top, kappa = plane(tau, depth)
        ea, ky, kz = -(top - kappa * smax), -kappa * u[1], kappa * u[0]   # oracle eps = ea + ky z - kz y
        n, my, mz, _ = self.integ.integrate_strain_response_on_geometry(self.geo, [ea, ky, kz])
        return -float(n), -float(my), float(mz)

    def n_range(self):
        return self.resultants(1e-6, 0.0)[0], self.resultants(2.0, 0.0)[0]

    def capacity(self, n: float, angle: float):
        lo, hi = self.n_range()
        if n < lo or n > hi:
            return None
        f = lambda t: self.resultants(t, angle)[0] - n
        if f(1e-6) >= 0:
            tau = 1e-6
        elif f(2.0) <= 0:
            tau = 2.0
        else:
            tau = brentq(f, 1e-6, 2.0, xtol=1e-15, rtol=1e-14, maxiter=200)
        r = self.resultants(tau, angle)
        return r[1], r[2], r[0]


# ---------------------------------------------------------------- sections

def rect_bar_xy(b, d, cover, dia, kx, ky):
    """Same layout as design.columns.bar_xy (cover = clear cover to the bar)."""
    xb, yb = b / 2 - cover - dia / 2, d / 2 - cover - dia / 2
    pts = [(x, y) for y in (-yb, yb) for x in np.linspace(-xb, xb, kx + 2)]
    pts += [(x, y) for x in (-xb, xb) for y in np.linspace(-yb, yb, ky + 2)[1:-1]]
    return [(float(x), float(y)) for x, y in pts]


def along(vertices, counts):
    """Bars at every vertex of the bar polygon plus counts[i] equally spaced on edge i -> i+1."""
    out = []
    for i, (p, q) in enumerate(zip(vertices, vertices[1:] + vertices[:1])):
        out.append(p)
        k = counts[i]
        out += [(p[0] + (q[0] - p[0]) * j / (k + 1), p[1] + (q[1] - p[1]) * j / (k + 1)) for j in range(1, k + 1)]
    return [(float(x), float(y)) for x, y in out]


def circle(D, n_poly, n_bars, dia, c_centre, fck, fy, name):
    r = D / 2
    outer = [(r * math.cos(2 * math.pi * i / n_poly), r * math.sin(2 * math.pi * i / n_poly)) for i in range(n_poly)]
    rb = r - c_centre
    bars = [(rb * math.cos(2 * math.pi * i / n_bars), rb * math.sin(2 * math.pi * i / n_bars), math.pi * dia ** 2 / 4)
            for i in range(n_bars)]
    return dict(name=name, kind="circle", outer=outer, holes=[], bars=bars, fck=fck, fy=fy, diameter=D, fine_n=720,
                angles=[math.radians(7.0 + 30.0 * k) for k in range(12)], n_levels=8)


def l_section(b, d, tx, ty, c, dia, counts, fck, fy, name):
    outer = [(0, 0), (b, 0), (b, ty), (tx, ty), (tx, d), (0, d)]
    bar_poly = [(c, c), (b - c, c), (b - c, ty - c), (tx - c, ty - c), (tx - c, d - c), (c, d - c)]
    a = math.pi * dia ** 2 / 4
    return dict(name=name, kind="L", outer=[list(map(float, p)) for p in outer], holes=[],
                bars=[(x, y, a) for x, y in along(bar_poly, counts)], fck=fck, fy=fy,
                angles=[math.radians(11.0 + 22.5 * k) for k in range(16)], n_levels=8)


def t_section(bf, tf, tw, d, c, dia, counts, fck, fy, name):
    outer = [(-tw / 2, 0), (tw / 2, 0), (tw / 2, d - tf), (bf / 2, d - tf), (bf / 2, d), (-bf / 2, d),
             (-bf / 2, d - tf), (-tw / 2, d - tf)]
    bar_poly = [(-tw / 2 + c, c), (tw / 2 - c, c), (tw / 2 - c, d - tf + c), (bf / 2 - c, d - tf + c),
                (bf / 2 - c, d - c), (-bf / 2 + c, d - c), (-bf / 2 + c, d - tf + c), (-tw / 2 + c, d - tf + c)]
    a = math.pi * dia ** 2 / 4
    return dict(name=name, kind="T", outer=[list(map(float, p)) for p in outer], holes=[],
                bars=[(x, y, a) for x, y in along(bar_poly, counts)], fck=fck, fy=fy,
                angles=[math.radians(11.0 + 22.5 * k) for k in range(16)], n_levels=8)


def rect(b, d, cover, dia, kx, ky, fck, fy, angles_deg, name):
    a = math.pi * dia ** 2 / 4
    outer = [(-b / 2, -d / 2), (b / 2, -d / 2), (b / 2, d / 2), (-b / 2, d / 2)]
    return dict(name=name, kind="rectangle", outer=outer, holes=[],
                bars=[(x, y, a) for x, y in rect_bar_xy(b, d, cover, dia, kx, ky)], fck=fck, fy=fy,
                angles=[math.radians(t) for t in angles_deg], n_levels=12)


SECTIONS = [
    circle(400, 180, 8, 20, 50, 25, 415, "circle D400 8T20"),
    circle(600, 180, 12, 25, 60, 30, 500, "circle D600 12T25"),
    circle(900, 180, 16, 25, 60, 40, 500, "circle D900 16T25"),
    l_section(700, 700, 250, 250, 50, 20, [2, 0, 1, 2, 0, 3], 30, 415, "L 700x700 t250 14 bars"),
    l_section(900, 600, 200, 300, 40, 16, [3, 1, 2, 1, 0, 2], 25, 500, "L 900x600 tx200 ty300"),
    t_section(900, 200, 300, 700, 50, 20, [1, 2, 1, 0, 3, 0, 1, 2], 30, 500, "T bf900 tf200 tw300 d700"),
    t_section(600, 250, 250, 900, 40, 16, [0, 3, 1, 0, 1, 0, 1, 3], 40, 415, "T bf600 tf250 tw250 d900"),
    rect(300, 500, 40, 20, 1, 1, 30, 415, [30, 120, 210, 300], "rect 300x500 NA 30deg"),
    rect(350, 600, 40, 25, 2, 2, 40, 500, [60, 150, 240, 330], "rect 350x600 NA 60deg"),
]


def levels(lo, hi, k):
    """Axial loads: 0 and k loads spread over the range (never the exact ends: no capacity there)."""
    fr = np.linspace(0.03, 0.97, k)
    return sorted({0.0, *(float(lo + f * (hi - lo)) for f in fr)})


def check_rectangles():
    """The oracle against is456.interaction_curve / moment_at on plain rectangles, both axes."""
    cases = [(300, 500, 40, 20, 1, 1, 30, 415), (230, 450, 30, 16, 0, 1, 25, 500), (400, 400, 40, 25, 2, 2, 40, 415),
             (300, 750, 50, 20, 0, 3, 30, 500)]
    rows, worst = [], 0.0
    for b, d, cover, dia, kx, ky, fck, fy in cases:
        xy = rect_bar_xy(b, d, cover, dia, kx, ky)
        a = math.pi * dia ** 2 / 4
        bars = [(x, y, a) for x, y in xy]
        orc = Oracle([(-b / 2, -d / 2), (b / 2, -d / 2), (b / 2, d / 2), (-b / 2, d / 2)], [], bars, fck, fy)
        pts = np.array(xy)
        curves = {"about_x": (is456.interaction_curve(fck, fy, b, d, d / 2 - pts[:, 1], np.full(len(pts), a)), math.pi / 2, 0),
                  "about_y": (is456.interaction_curve(fck, fy, d, b, b / 2 - pts[:, 0], np.full(len(pts), a)), 0.0, 1)}
        pz = is456.puz(fck, fy, b * d, len(pts) * a)
        for axis, (curve, ang, comp) in curves.items():
            peak = max(is456.moment_at(f * pz, curve) for f in np.linspace(0, 0.9, 40))
            for f in np.linspace(0.0, 0.9, 12):
                ref = is456.moment_at(f * pz, curve)
                got = orc.capacity(f * pz, ang)[comp]
                if ref < 0.02 * peak:
                    continue
                dev = abs(got - ref) / ref
                worst = max(worst, dev)
                rows.append(dict(b=b, d=d, fck=fck, fy=fy, axis=axis, load_over_puz=float(f), reference=ref, oracle=got, dev=dev))
    return rows, worst


def main():
    rows, worst = check_rectangles()
    print(f"oracle vs is456.interaction_curve: {len(rows)} points, max deviation {worst:.4%}")
    if worst > 0.005:
        raise SystemExit("the oracle does not reproduce is456.interaction_curve within 0.5 %: benchmark is meaningless")
    out = dict(
        meta=dict(
            oracle=f"structuralcodes {structuralcodes.__version__}", numpy=np.__version__, scipy=scipy.__version__,
            shapely=shapely.__version__, python=platform.python_version(),
            laws="ParabolaRectangle(0.446 fck, 0.002, 0.0035); bars: Fig 23A steel less displaced concrete",
            strain_family="IS 456 cl 39.1 (see plane() in make_section_benchmarks.py)",
            convention="N compression positive; Mx = sum F y, My = sum F x about the gross-polygon centroid; "
                       "angle = outward normal of the compressed side from +x",
            rectangle_check=dict(points=len(rows), max_deviation=worst, rows=rows),
        ),
        sections=[])
    for sec in SECTIONS:
        orc = Oracle(sec["outer"], sec["holes"], sec["bars"], sec["fck"], sec["fy"])
        lo, hi = orc.n_range()
        fine = None
        if sec["kind"] == "circle":              # the same bars in a 720-gon: how far the 180-gon is from the circle
            rr = sec["diameter"] / 2
            ring = [(rr * math.cos(2 * math.pi * i / sec["fine_n"]), rr * math.sin(2 * math.pi * i / sec["fine_n"]))
                    for i in range(sec["fine_n"])]
            fine = Oracle(ring, [], sec["bars"], sec["fck"], sec["fy"])
        pts = []
        for ang in sec["angles"]:
            for n in levels(lo, hi, sec["n_levels"]):
                r = orc.capacity(n, ang)
                if r is not None:
                    pt = dict(n=n, angle=ang, mx=r[0], my=r[1])
                    if fine is not None:
                        rf = fine.capacity(n, ang)
                        pt.update(mx_fine=rf[0], my_fine=rf[1])
                    pts.append(pt)
        print(f"{sec['name']:34s} n_range [{lo:12.0f}, {hi:12.0f}]  {len(pts)} points")
        out["sections"].append(dict(sec, n_range=[lo, hi], centroid=[orc.cx, orc.cy], points=pts))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(out, f, indent=1)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
