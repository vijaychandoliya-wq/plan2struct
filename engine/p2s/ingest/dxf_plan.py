"""Read an architectural floor plan (DXF) into walls, openings, room labels and zones.

Walls are drawn by architects as pairs of parallel face lines broken at doors and windows.
This reader pairs face lines into centre-lines with a thickness, joins the pieces of one wall
across its openings, classifies each opening from the door and glazing layers, and snaps wall
ends onto the centre-line of the wall they run into.

Walls are taken as straight when they stay within DRIFT of an axis over their length, which
absorbs hand-drawn wobble; anything more diagonal is reported as a warning (Phase 0 reads
orthogonal plans only).
"""
from __future__ import annotations

import math
from collections import defaultdict
from pathlib import Path

import ezdxf
from ezdxf import recover

from ..model import Label, Opening, Plan, Rect, Wall

LAYERS = {
    "wall": ("A-WALL", "WALL", "WALLS"),
    "door": ("A-DOOR", "DOOR", "DOORS"),
    "glaz": ("A-GLAZ", "WINDOW", "WINDOWS", "A-WIND"),
    "room": ("A-ANNO-ROOM", "ROOM", "ROOM-NAME", "A-AREA-IDEN"),
    "zones": ("A-BALC", "A-STAIR", "A-LIFT", "A-PARK", "A-DRIVE", "A-PLOT"),
}
T_MIN, T_MAX = 0.09, 0.40          # accepted wall thicknesses, m
TOL = 0.005                        # 5 mm geometric tolerance
DRIFT = 0.02                       # a wall may be this far (m) off its axis and still count as straight ...
ANGLE_TOL = 0.0175                 # ... or about 1 degree of tilt over its length, whichever is larger
CLUSTER = 0.01                     # wall lines this close (m) together are one line drawn twice
DUP_GAP = 0.15                     # single-line walls this close (m) that overlap along their length are one wall drawn twice
MAX_PLAIN_OPENING = 2.0            # a gap without door/window symbols longer than this splits the wall
MAX_OPENING = 3.6
UNIT_SCALE = {"mm": 0.001, "cm": 0.01, "m": 1.0, "in": 0.0254, "ft": 0.3048}   # metres per drawing unit
SINGLE_LINE_T = 0.23               # a wall drawn as one centre-line (no second face) is taken as 230 mm brick


def _unit_scale(doc) -> float:
    code = doc.header.get("$INSUNITS", 4)
    return {1: 0.0254, 2: 0.3048, 4: 0.001, 5: 0.01, 6: 1.0}.get(code, 0.001)


def _on(layer: str, kind: str) -> bool:
    return layer.upper() in LAYERS[kind]


def _segments(msp, kind: str, s: float, types=("LINE", "LWPOLYLINE")):
    """All straight segments on the layers of `kind`, in metres."""
    out = []
    for e in msp:
        layer = e.dxf.layer
        if not _on(layer, kind) or e.dxftype() not in types:
            continue
        if e.dxftype() == "LINE":
            out.append((e.dxf.start.x * s, e.dxf.start.y * s, e.dxf.end.x * s, e.dxf.end.y * s))
        elif e.dxftype() == "LWPOLYLINE":
            pts = [(float(p[0]) * s, float(p[1]) * s) for p in e.get_points("xy")]
            if e.closed:
                pts.append(pts[0])
            out += [(a[0], a[1], b[0], b[1]) for a, b in zip(pts, pts[1:])]
    return out


def _merge_intervals(iv):
    iv = sorted(iv)
    out = []
    for a, b in iv:
        if out and a <= out[-1][1] + TOL:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [tuple(x) for x in out]


def _cluster(lines: dict[float, list[tuple[float, float]]]) -> dict[float, list[tuple[float, float]]]:
    """Merge wall lines whose positions differ by less than CLUSTER (drift in the drawing) into one line."""
    groups: list[list[float]] = []
    for k in sorted(lines):
        if groups and k - groups[-1][-1] <= CLUSTER:
            groups[-1].append(k)
        else:
            groups.append([k])
    out = {}
    for g in groups:
        out[round(sum(g) / len(g), 4)] = _merge_intervals([iv for k in g for iv in lines[k]])
    return out


def _subtract(iv, cuts):
    """Subtract the union of `cuts` from interval iv=(a,b)."""
    pieces = [iv]
    for c0, c1 in cuts:
        nxt = []
        for a, b in pieces:
            if c1 <= a or c0 >= b:
                nxt.append((a, b))
                continue
            if c0 > a:
                nxt.append((a, c0))
            if c1 < b:
                nxt.append((c1, b))
        pieces = nxt
    return [p for p in pieces if p[1] - p[0] > 0.05]


def _pair_faces(lines_by_offset: dict[float, list[tuple[float, float]]]):
    """Pair parallel face lines into wall pieces (offset_centre, thickness, a, b)."""
    offsets = sorted(lines_by_offset)
    pieces = []
    for i, o1 in enumerate(offsets):
        for o2 in offsets[i + 1:]:
            t = o2 - o1
            if t > T_MAX + TOL:
                break
            if t < T_MIN - TOL:
                continue
            between = [o for o in offsets if o1 + TOL < o < o2 - TOL]
            cuts = [iv for o in between for iv in lines_by_offset[o]]
            for a1, b1 in lines_by_offset[o1]:
                for a2, b2 in lines_by_offset[o2]:
                    a, b = max(a1, a2), min(b1, b2)
                    if b - a <= 0.05:
                        continue
                    for pa, pb in _subtract((a, b), cuts):
                        pieces.append((round((o1 + o2) / 2, 4), round(t, 3), pa, pb))
    return pieces


def _axis_lines(segs):
    """Sort straight wall lines into horizontal and vertical lines keyed by position. Returns (horiz, vert, skew)."""
    horiz, vert = defaultdict(list), defaultdict(list)
    skew = 0
    for x1, y1, x2, y2 in segs:
        dx, dy = abs(x2 - x1), abs(y2 - y1)
        if dx > TOL and dy <= max(DRIFT, ANGLE_TOL * dx):
            horiz[round((y1 + y2) / 2, 4)].append((min(x1, x2), max(x1, x2)))
        elif dy > TOL and dx <= max(DRIFT, ANGLE_TOL * dy):
            vert[round((x1 + x2) / 2, 4)].append((min(y1, y2), max(y1, y2)))
        else:
            skew += 1
    return _cluster(horiz), _cluster(vert), skew


def _merge_near(items):
    """Single-line walls within DUP_GAP of each other that overlap along their length are one wall drawn
    twice (room and wall outlines drawn with a little drift), so they become one centre-line."""
    groups = []                                   # [offsets, intervals]
    for o, _, a, b in sorted(items):
        for offs, ivs in groups:
            if abs(o - sum(offs) / len(offs)) <= DUP_GAP and any(min(b, y) - max(a, x) > 0.3 for x, y in ivs):
                offs.append(o)
                ivs.append((a, b))
                break
        else:
            groups.append(([o], [(a, b)]))
    return [(round(sum(offs) / len(offs), 4), SINGLE_LINE_T, pa, pb)
            for offs, ivs in groups for pa, pb in _merge_intervals(ivs)]


def _single_lines(lines, pairs):
    """Wall lines that no pair of faces explains are walls drawn as one line, so the line is the centre-line."""
    covered = defaultdict(list)
    for c, t, a, b in pairs:
        covered[round(c - t / 2, 4)].append((a, b))
        covered[round(c + t / 2, 4)].append((a, b))
    out = []
    for o, ivs in lines.items():
        cuts = [iv for k, v in covered.items() if abs(k - o) <= DUP_GAP for iv in v]   # a line beside a paired wall is that wall, drawn again
        for a, b in ivs:
            for pa, pb in _subtract((a, b), cuts):
                if pb - pa > 0.3:
                    out.append((o, SINGLE_LINE_T, pa, pb))
    return _merge_near(out)


def _symbols_in(points, horiz, c, t, a, b):
    pad = t / 2 + 0.06
    for x, y in points:
        along, across = (x, y) if horiz else (y, x)
        if a - TOL <= along <= b + TOL and abs(across - c) <= pad:
            return True
    return False


def _join_runs(pieces, horiz, door_pts, glaz_pts, warnings):
    """Join collinear pieces of equal thickness across openings into walls."""
    groups = defaultdict(list)
    for c, t, a, b in pieces:
        groups[(c, t)].append((a, b))
    walls = []
    for (c, t), ivs in sorted(groups.items()):
        ivs = _merge_intervals(ivs)
        run = [ivs[0]]
        openings = []

        def flush():
            a0, a1 = run[0][0], run[-1][1]
            ops = [Opening(k, s0 - a0, s1 - a0) for k, s0, s1 in openings]
            if horiz:
                walls.append(Wall(a0, c, a1, c, t, ops))
            else:
                walls.append(Wall(c, a0, c, a1, t, ops))

        for a, b in ivs[1:]:
            g0, g1 = run[-1][1], a
            gap = g1 - g0
            is_door = _symbols_in(door_pts, horiz, c, t, g0, g1)
            is_glaz = _symbols_in(glaz_pts, horiz, c, t, g0, g1)
            if gap <= MAX_OPENING and (is_door or is_glaz or gap <= MAX_PLAIN_OPENING):
                kind = "door" if is_door else "window" if is_glaz else "opening"
                openings.append((kind, g0, g1))
                run.append((a, b))
            else:
                flush()
                run, openings = [(a, b)], []
        flush()
    return walls


def _snap_ends(walls: list[Wall]):
    """Move each wall end onto the centre-line of a perpendicular wall it runs into."""
    for w in walls:
        others = [o for o in walls if o.horizontal != w.horizontal]
        for end in (0, 1):
            if w.horizontal:
                x, y = (w.x1, w.y1) if end == 0 else (w.x2, w.y2)
                for o in others:
                    lo, hi = min(o.y1, o.y2) - o.t / 2 - TOL, max(o.y1, o.y2) + o.t / 2 + TOL
                    if abs(x - o.x1) <= o.t / 2 + w.t / 2 + TOL and lo <= y <= hi:
                        shift = o.x1 - x
                        if end == 0:
                            w.x1 = o.x1
                        else:
                            w.x2 = o.x1
                        for op in w.openings:
                            if end == 0:
                                op.start -= shift
                                op.end -= shift
                        break
            else:
                x, y = (w.x1, w.y1) if end == 0 else (w.x2, w.y2)
                for o in others:
                    lo, hi = min(o.x1, o.x2) - o.t / 2 - TOL, max(o.x1, o.x2) + o.t / 2 + TOL
                    if abs(y - o.y1) <= o.t / 2 + w.t / 2 + TOL and lo <= x <= hi:
                        shift = o.y1 - y
                        if end == 0:
                            w.y1 = o.y1
                        else:
                            w.y2 = o.y1
                        for op in w.openings:
                            if end == 0:
                                op.start -= shift
                                op.end -= shift
                        break
    for w in walls:
        for f in ("x1", "y1", "x2", "y2"):
            setattr(w, f, round(getattr(w, f), 4))


def _opening_heights(w: Wall):
    for op in w.openings:
        if op.kind == "window":
            width = op.end - op.start
            op.sill, op.head = (1.5, 2.1) if width <= 0.75 else (0.9, 2.1)   # ventilator vs window
        else:
            op.sill, op.head = 0.0, 2.1


def open_dxf(path: str | Path):
    """Open a DXF in ezdxf's recover mode, which repairs the structural faults that CAD exporters often
    leave (bad handles, missing tables, broken pointers) instead of refusing the file. Returns the
    drawing and the problems it could not repair."""
    try:
        doc, auditor = recover.readfile(str(path))
    except ezdxf.DXFStructureError as exc:
        raise ValueError(f"{Path(path).name} is not a readable DXF file: {exc}") from exc
    unfixed = [e.message for e in auditor.errors] if auditor.has_errors else []
    return doc, unfixed


def read_plan(path: str | Path, name: str | None = None, units: str | None = None) -> Plan:
    """Read one DXF sheet. `units` is one of UNIT_SCALE's keys; if omitted the DXF's own $INSUNITS is used."""
    doc, unfixed = open_dxf(path)
    if units is not None and units not in UNIT_SCALE:
        raise ValueError(f"drawing units must be one of {', '.join(UNIT_SCALE)}, not {units!r}")
    s = UNIT_SCALE[units] if units else _unit_scale(doc)
    msp = doc.modelspace()
    plan = Plan(name or Path(path).stem)
    if unfixed:
        plan.warnings.append(f"{len(unfixed)} faults in the DXF could not be repaired (first: {unfixed[0]}); "
                             "check the plan as read")

    horiz, vert, skew = _axis_lines(_segments(msp, "wall", s))
    if skew:
        plan.warnings.append(f"{skew} wall lines more than about 1 degree off straight were ignored "
                             "(Phase 0 reads orthogonal plans only)")
    poly_h, poly_v, _ = _axis_lines(_segments(msp, "wall", s, types=("LWPOLYLINE",)))

    door_pts, glaz_pts = [], []
    for e in msp:
        if _on(e.dxf.layer, "door"):
            if e.dxftype() == "LINE":
                door_pts += [(e.dxf.start.x * s, e.dxf.start.y * s), (e.dxf.end.x * s, e.dxf.end.y * s)]
            elif e.dxftype() == "ARC":
                door_pts.append((e.dxf.center.x * s, e.dxf.center.y * s))
            elif e.dxftype() == "INSERT":
                door_pts.append((e.dxf.insert.x * s, e.dxf.insert.y * s))
        elif _on(e.dxf.layer, "glaz") and e.dxftype() == "LINE":
            glaz_pts.append(((e.dxf.start.x + e.dxf.end.x) / 2 * s, (e.dxf.start.y + e.dxf.end.y) / 2 * s))
        elif _on(e.dxf.layer, "glaz") and e.dxftype() == "INSERT":
            glaz_pts.append((e.dxf.insert.x * s, e.dxf.insert.y * s))

    pairs_h, pairs_v = _pair_faces(horiz), _pair_faces(vert)
    walls = _join_runs(pairs_h + _single_lines(poly_h, pairs_h), True, door_pts, glaz_pts, plan.warnings)
    walls += _join_runs(pairs_v + _single_lines(poly_v, pairs_v), False, door_pts, glaz_pts, plan.warnings)
    _snap_ends(walls)
    for w in walls:
        _opening_heights(w)
    plan.walls = [w for w in walls if w.length > 0.3]

    for e in msp:
        layer = e.dxf.layer.upper()
        if _on(layer, "room") and e.dxftype() in ("TEXT", "MTEXT"):
            if e.dxftype() == "TEXT":
                align, p1, p2 = e.get_placement()
                p = p2 if (p2 is not None and align.name != "LEFT") else p1
                text = e.dxf.text
            else:
                p = e.dxf.insert
                text = e.plain_text()
            plan.labels.append(Label(text.strip(), round(p[0] * s, 4), round(p[1] * s, 4)))
        elif layer in LAYERS["zones"] and e.dxftype() == "LWPOLYLINE":
            pts = [(float(q[0]) * s, float(q[1]) * s) for q in e.get_points("xy")]
            xs, ys = [q[0] for q in pts], [q[1] for q in pts]
            r = Rect(round(min(xs), 4), round(min(ys), 4), round(max(xs), 4), round(max(ys), 4))
            plan.rects.setdefault(layer, []).append(r)
    if not plan.walls:
        plan.warnings.append("no walls recognised: check that walls are on layer A-WALL as paired face lines")
    return plan
