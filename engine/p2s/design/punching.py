"""Punching shear at a slab-column connection, IS 456:2000 cl 31.6 and the moment transfer of cl 31.3.3.

The critical section is the perimeter at d/2 from a support rectangle (a column, a column head or a drop panel),
cut where the slab ends (cl 31.6.1, Fig. 13, 14): a side exists where the slab goes on beyond it, so an interior
column has four sides, an edge column three and a corner column two. A free edge is taken flush with the column's
outer face. The shear stress is the sum of V / (b0 d) (cl 31.6.2.1) and the part of the unbalanced moment that is
carried by eccentricity of shear, a fraction (1 - alpha) of it about the centroid of the section (cl 31.6.2.2),
varying linearly across the section. IS 456 gives alpha (cl 31.3.3) and says to vary the stress linearly; the
section properties below are the ones that follow from that (the same J as ACI 318 R8.4.4.2.3 gives for an interior,
edge and corner column, which the tests check).

Units: N and mm; moments in N.mm. Directions are those of the slab's span: `x` is the stress and moment of slabs
spanning along X (a moment in the x-z plane), `y` likewise.
"""
from __future__ import annotations

import math

import numpy as np


def critical_section(rect: tuple, d: float, quad: dict) -> list[tuple]:
    """Segments (x1, y1, x2, y2) of the perimeter at d/2 from the support rectangle `rect` = (x0, y0, x1, y1).

    `quad` says which of the four quadrants round the support (NE, NW, SE, SW) have slab. A side of the section
    exists when the slab is on at least one side of it; it runs d/2 past the corner of the support towards a quadrant
    with slab, and stops at the support's corner towards one without (the free edge, flush with the face)."""
    x0, y0, x1, y1 = rect
    h = d / 2.0
    ne, nw, se, sw = (bool(quad[k]) for k in ("NE", "NW", "SE", "SW"))
    segs = []
    if ne or se:                                            # east side
        segs.append((x1 + h, y0 - h if se else y0, x1 + h, y1 + h if ne else y1))
    if nw or sw:                                            # west side
        segs.append((x0 - h, y0 - h if sw else y0, x0 - h, y1 + h if nw else y1))
    if ne or nw:                                            # north side
        segs.append((x0 - h if nw else x0, y1 + h, x1 + h if ne else x1, y1 + h))
    if se or sw:                                            # south side
        segs.append((x0 - h if sw else x0, y0 - h, x1 + h if se else x1, y0 - h))
    return segs


def offset_section(rect: tuple, d: float, quad: dict, extra: float) -> list[tuple]:
    """The same section pushed out by `extra` more (the next perimeter of shear reinforcement)."""
    return critical_section(rect, d + 2.0 * extra, quad)


def properties(segs: list[tuple], d: float) -> dict:
    """Perimeter b0, area b0 d, centroid, the polar-like J of each direction and the extreme-fibre distances.

    A segment of length L parallel to the direction of stress variation adds d L^3 / 12 + L d^3 / 12 + d L e^2 (e is the
    distance of its mid-point from the centroid); one across it adds d L e^2."""
    L = [math.hypot(x2 - x1, y2 - y1) for x1, y1, x2, y2 in segs]
    b0 = sum(L)
    if b0 <= 0:
        raise ValueError("a critical section with no perimeter")
    xm = [(s[0] + s[2]) / 2 for s in segs]
    ym = [(s[1] + s[3]) / 2 for s in segs]
    xc = sum(l * x for l, x in zip(L, xm)) / b0
    yc = sum(l * y for l, y in zip(L, ym)) / b0
    xs = [v for s in segs for v in (s[0], s[2])]
    ys = [v for s in segs for v in (s[1], s[3])]
    jx = jy = 0.0
    for (x1, y1, x2, y2), l, mx, my in zip(segs, L, xm, ym):
        along_x = abs(y2 - y1) < 1e-9
        if along_x:
            jx += d * l ** 3 / 12 + l * d ** 3 / 12 + d * l * (mx - xc) ** 2
            jy += d * l * (my - yc) ** 2
        else:
            jy += d * l ** 3 / 12 + l * d ** 3 / 12 + d * l * (my - yc) ** 2
            jx += d * l * (mx - xc) ** 2
    return {"b0": b0, "A": b0 * d, "xc": xc, "yc": yc, "Jx": jx, "Jy": jy,
            "cx": max(abs(min(xs) - xc), abs(max(xs) - xc)), "cy": max(abs(min(ys) - yc), abs(max(ys) - yc)),
            "a1": max(xs) - min(xs), "a2": max(ys) - min(ys)}


def alpha(a1: float, a2: float) -> float:
    """Fraction of the unbalanced moment carried by flexure, cl 31.3.3: 1 / (1 + (2/3) sqrt(a1 / a2)); a1 is the
    dimension of the critical section in the direction of the moment, a2 across it."""
    return 1.0 / (1.0 + (2.0 / 3.0) * math.sqrt(a1 / a2))


def stress(V: float, Mx: float, My: float, segs: list[tuple], d: float, col_xy: tuple, hogging: bool = True) -> dict:
    """Shear stress N/mm2 at the critical section for a load V (N) and unbalanced moments Mx (slabs spanning along X,
    N.mm) and My (along Y), both magnitudes, at the column centre `col_xy`.

    The moment about the centroid of the section is |M - V e| for a hogging moment at an edge (the column's centre is
    e outside the centroid; V e is the moment of the shear about the centroid and opposes a hogging moment), and |M|
    where the section is symmetric. Both are of the size the section's own geometry gives, so no case is picked by hand.
    The stress is taken at the corner where V/A and both moment terms add: the sign of a moment is open (a lateral
    case acts both ways), so that is the case to design for."""
    p = properties(segs, d)
    ex = abs(p["xc"] - col_xy[0])
    ey = abs(p["yc"] - col_xy[1])
    mx = abs(abs(Mx) - V * ex) if hogging else abs(Mx) + V * ex
    my = abs(abs(My) - V * ey) if hogging else abs(My) + V * ey
    ax, ay = alpha(p["a1"], p["a2"]), alpha(p["a2"], p["a1"])
    t_v = V / p["A"]
    t_x = (1 - ax) * mx * p["cx"] / p["Jx"] if p["Jx"] > 0 else 0.0
    t_y = (1 - ay) * my * p["cy"] / p["Jy"] if p["Jy"] > 0 else 0.0
    return {"tau": t_v + t_x + t_y, "tau_v": t_v, "tau_mx": t_x, "tau_my": t_y, "alpha_x": ax, "alpha_y": ay,
            "Mx_c": mx, "My_c": my, "ex": ex, "ey": ey, **p}


def strength(fck: float, c_short: float, c_long: float) -> tuple[float, float, float]:
    """(ks tau_c, tau_c, 1.5 tau_c) in N/mm2 of cl 31.6.3: ks = 0.5 + beta_c <= 1 with beta_c the short to long side
    of the column or capital, tau_c = 0.25 sqrt(fck) (limit state); 1.5 tau_c is the most that shear reinforcement
    may be asked to carry (cl 31.6.3.2: above it the slab is redesigned)."""
    beta = min(c_short, c_long) / max(c_short, c_long)
    tc = 0.25 * math.sqrt(fck)
    return min(0.5 + beta, 1.0) * tc, tc, 1.5 * tc


def shear_links(V: float, rect: tuple, d: float, quad: dict, w_u: float, fck: float, fyv: float,
                tau_first: float) -> dict:
    """Shear reinforcement, cl 31.6.3.2: the concrete is taken to carry 0.5 tau_c; the links carry the rest of the
    stress on the first perimeter, and reinforcement goes on perimeters d/2 further out until the stress is within
    0.5 tau_c (V falls by w_u times the area inside each perimeter).

    Returns the links' area per perimeter (mm2, 0.87 fyv), the number of perimeters and how far out the last is."""
    tc = 0.25 * math.sqrt(fck)
    first = critical_section(rect, d, quad)
    b0 = properties(first, d)["b0"]
    need = max(tau_first - 0.5 * tc, 0.0) * b0 * d
    asv = need / (0.87 * fyv)
    lines, reach = 1, d / 2.0
    for k in range(1, 12):
        e = d / 2.0 + k * d / 2.0
        segs = critical_section(rect, 2 * e, quad)
        pr = properties(segs, d)
        inside = _area_inside(rect, e, quad)
        v = max(V - w_u * inside, 0.0)
        if v / pr["A"] <= 0.5 * tc:
            break
        lines += 1
        reach = e
    return {"Asv": asv, "lines": lines, "reach": reach, "b0": b0, "carry": need}


def _area_inside(rect: tuple, e: float, quad: dict) -> float:
    """Plan area (mm2) inside the perimeter at e from the support rectangle, over the quadrants that have slab."""
    x0, y0, x1, y1 = rect
    w, h = x1 - x0, y1 - y0
    # the support itself, plus a strip e wide on each side that continues and the corners where both neighbours do
    a = w * h
    ne, nw, se, sw = (bool(quad[k]) for k in ("NE", "NW", "SE", "SW"))
    if ne or se:
        a += e * h
    if nw or sw:
        a += e * h
    if ne or nw:
        a += e * w
    if se or sw:
        a += e * w
    for q in (ne, nw, se, sw):
        if q:
            a += e * e
    return a
