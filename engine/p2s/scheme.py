"""Structural scheme from an architectural plan: columns, beams, slab panels, plinth beams.

Rules (each one is reported in the scheme notes so the engineer can see why a member exists):
  * columns at every junction of load-bearing (>= 200 mm) walls and at free wall ends;
  * extra columns where a wall run would otherwise span more than basis.max_span, placed on an
    existing grid line when one falls inside the span;
  * a beam under every load-bearing wall, split at columns;
  * frame-completion beams between aligned columns with no wall, so every column is framed in
    both directions; never through a stair or lift well; flagged as a visible beam drop;
  * slab panels are the regions enclosed by beams (cells merged across edges with no beam);
  * plinth tie beams on every column line;
  * columns that clash with parking bays or drive aisles on the stilt sheet are flagged.
"""
from __future__ import annotations

import math
from collections import defaultdict

from .codes import is875
from .model import Beam, Column, Panel, Plan, Project, Rect, Scheme

TOL = 0.01
MAIN_WALL_T = 0.20
MERGE_DIST = 0.6   # m; columns closer than this are one column drawn twice (a duplicate junction)
MIN_BAY = 2.0      # m; a wall between two columns closer than this is not beamed: its clear span cannot take a
                   # 400 mm beam under IS 13920 cl 6.1.3 (depth <= clear span / 4), so both columns stay
MAX_FRAME_BEAM = 6.0


def _r(v: float) -> float:
    return round(v, 3)


def _note(notes, severity, code, message, where=""):
    notes.append({"severity": severity, "code": code, "message": message, "where": where})


def _rect_overlap(a: Rect, b: Rect, tol: float = 0.0) -> bool:
    return a.x0 < b.x1 - tol and b.x0 < a.x1 - tol and a.y0 < b.y1 - tol and b.y0 < a.y1 - tol


def _segment_in_rects(x1, y1, x2, y2, rects: list[Rect]) -> bool:
    seg = Rect(min(x1, x2) - 1e-6, min(y1, y2) - 1e-6, max(x1, x2) + 1e-6, max(y1, y2) + 1e-6)
    for r in rects:
        inner = Rect(r.x0 + TOL, r.y0 + TOL, r.x1 - TOL, r.y1 - TOL)
        if _rect_overlap(seg, inner):
            return True
    return False


def _room_at(plan: Plan, x: float, y: float, rect: Rect | None = None) -> str:
    if rect is not None:
        inside = [lb.text for lb in plan.labels if rect.contains(lb.x, lb.y)]
        if inside:
            return " + ".join(dict.fromkeys(inside))
    best, dist = "", 1e9
    for lb in plan.labels:
        d = math.hypot(lb.x - x, lb.y - y)
        if d < dist:
            best, dist = lb.text, d
    return best


def _place_columns(walls, basis, notes):
    cols: dict[tuple[float, float], str] = {}
    hs = [w for w in walls if w.horizontal]
    vs = [w for w in walls if not w.horizontal]
    for h in hs:
        for v in vs:
            x, y = v.x1, h.y1
            if min(h.x1, h.x2) - TOL <= x <= max(h.x1, h.x2) + TOL and \
               min(v.y1, v.y2) - TOL <= y <= max(v.y1, v.y2) + TOL:
                cols[(_r(x), _r(y))] = "wall junction"
    for w in walls:
        for x, y in ((w.x1, w.y1), (w.x2, w.y2)):
            if (_r(x), _r(y)) not in cols and w.length > 1.0:
                cols[(_r(x), _r(y))] = "free end of wall"
    cols = _merge_close_columns(cols, walls)
    _prune_close(cols, walls, basis, notes)
    # span limit along every wall run
    changed = True
    while changed:
        changed = False
        xs = sorted({k[0] for k in cols})
        ys = sorted({k[1] for k in cols})
        for w in walls:
            if w.horizontal:
                on = sorted(k[0] for k in cols if abs(k[1] - w.y1) < TOL
                            and min(w.x1, w.x2) - TOL <= k[0] <= max(w.x1, w.x2) + TOL)
                grid = xs
            else:
                on = sorted(k[1] for k in cols if abs(k[0] - w.x1) < TOL
                            and min(w.y1, w.y2) - TOL <= k[1] <= max(w.y1, w.y2) + TOL)
                grid = ys
            for a, b in zip(on, on[1:]):
                if b - a > basis.max_span + TOL:
                    mid = (a + b) / 2
                    cands = [g for g in grid if a + 1.5 < g < b - 1.5]
                    pos = min(cands, key=lambda g: abs(g - mid)) if cands else _r(mid)
                    key = (_r(pos), _r(w.y1)) if w.horizontal else (_r(w.x1), _r(pos))
                    cols[key] = f"span {b - a:.2f} m exceeds {basis.max_span:.1f} m"
                    changed = True
                    break
            if changed:
                break
    return _merge_close_columns(cols, walls)


def _arms(walls, x, y):
    """Number of wall arms meeting at (x, y): 2 = corner, 3 = tee, 4 = cross."""
    n = 0
    for w in walls:
        if w.horizontal and abs(w.y1 - y) < TOL and min(w.x1, w.x2) - TOL <= x <= max(w.x1, w.x2) + TOL:
            n += (x > min(w.x1, w.x2) + TOL) + (x < max(w.x1, w.x2) - TOL)
        elif not w.horizontal and abs(w.x1 - x) < TOL and min(w.y1, w.y2) - TOL <= y <= max(w.y1, w.y2) + TOL:
            n += (y > min(w.y1, w.y2) + TOL) + (y < max(w.y1, w.y2) - TOL)
    return n


def _merge_close_columns(cols, walls, snap: float = MERGE_DIST):
    """Columns closer than `snap` are one column: a drawn-twice junction, or a short stub wall whose two ends
    would leave a clear span too short to beam (IS 13920 cl 6.1.3 limits depth to clear span / 4). The column
    with more wall arms is kept, then junction columns over free ends."""
    out = {}
    for p in sorted(cols, key=lambda q: (cols[q] != "wall junction", -_arms(walls, *q), q)):
        if any(math.hypot(p[0] - q[0], p[1] - q[1]) < snap for q in out):
            continue
        out[p] = cols[p]
    return out


def _prune_close(cols, walls, basis, notes, min_gap: float = 2.5):
    """Drop tee-junction columns closer than min_gap to a neighbour on the same line, so short stiff
    bays do not form; the wall there is carried on a secondary beam instead."""
    xs = [v for w in walls for v in (w.x1, w.x2)]
    ys = [v for w in walls for v in (w.y1, w.y2)]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    order = sorted(cols, key=lambda p: (_arms(walls, *p), p))
    for p in order:
        x, y = p
        if cols.get(p) != "wall junction" or _arms(walls, x, y) != 3:
            continue
        if abs(x - x0) < TOL or abs(x - x1) < TOL or abs(y - y0) < TOL or abs(y - y1) < TOL:
            continue                                       # keep the perimeter frame intact
        same_x = sorted(q[1] for q in cols if abs(q[0] - x) < TOL and q != p)
        same_y = sorted(q[0] for q in cols if abs(q[1] - y) < TOL and q != p)
        near = [abs(v - y) for v in same_x] + [abs(v - x) for v in same_y]
        if not near or min(near) >= min_gap:
            continue
        below = max((v for v in same_x if v < y), default=None)
        above = min((v for v in same_x if v > y), default=None)
        left = max((v for v in same_y if v < x), default=None)
        right = min((v for v in same_y if v > x), default=None)
        spans = [b - a for a, b in ((below, above), (left, right)) if a is not None and b is not None]
        if spans and max(spans) > basis.max_span:
            continue
        del cols[p]
        _note(notes, "info", "SCH-PRUNE", f"no column at wall junction ({x:g}, {y:g}): within {min_gap} m of another "
              "column; the wall is carried on a secondary beam", "")


def _beam_segments(walls, cols):
    """Beam spans under walls, split at columns and at junctions with other load-bearing walls
    (beam-on-beam supports); returns list of (x1,y1,x2,y2,t,on_wall)."""
    segs = []
    for w in walls:
        if w.horizontal:
            on = {k[0] for k in cols if abs(k[1] - w.y1) < TOL
                  and min(w.x1, w.x2) - TOL <= k[0] <= max(w.x1, w.x2) + TOL}
            on |= {o.x1 for o in walls if not o.horizontal and min(w.x1, w.x2) - TOL <= o.x1 <= max(w.x1, w.x2) + TOL
                   and min(o.y1, o.y2) - TOL <= w.y1 <= max(o.y1, o.y2) + TOL}
            on = sorted({_r(v) for v in on})
            segs += [(a, w.y1, b, w.y1, w.t, True) for a, b in zip(on, on[1:]) if b - a > 0.01]
        else:
            on = {k[1] for k in cols if abs(k[0] - w.x1) < TOL
                  and min(w.y1, w.y2) - TOL <= k[1] <= max(w.y1, w.y2) + TOL}
            on |= {o.y1 for o in walls if o.horizontal and min(w.y1, w.y2) - TOL <= o.y1 <= max(w.y1, w.y2) + TOL
                   and min(o.x1, o.x2) - TOL <= w.x1 <= max(o.x1, o.x2) + TOL}
            on = sorted({_r(v) for v in on})
            segs += [(w.x1, a, w.x1, b, w.t, True) for a, b in zip(on, on[1:]) if b - a > 0.01]
    return segs


def _covered(segs, x1, y1, x2, y2) -> bool:
    """Is the straight segment (x1,y1)-(x2,y2) fully covered by beam segments?"""
    horiz = abs(y1 - y2) < TOL
    lo, hi = (min(x1, x2), max(x1, x2)) if horiz else (min(y1, y2), max(y1, y2))
    ivs = []
    for s in segs:
        sh = abs(s[1] - s[3]) < TOL
        if sh != horiz:
            continue
        if horiz and abs(s[1] - y1) < TOL:
            ivs.append((min(s[0], s[2]), max(s[0], s[2])))
        elif not horiz and abs(s[0] - x1) < TOL:
            ivs.append((min(s[1], s[3]), max(s[1], s[3])))
    ivs.sort()
    reach = lo
    for a, b in ivs:
        if a > reach + TOL:
            break
        reach = max(reach, b)
    return reach >= hi - TOL


def _frame_completion(segs, cols, holes, max_len):
    extra = []
    pts = sorted(cols)
    by_y, by_x = defaultdict(list), defaultdict(list)
    for x, y in pts:
        by_y[y].append(x)
        by_x[x].append(y)
    for y, xs in by_y.items():
        xs.sort()
        for a, b in zip(xs, xs[1:]):
            if b - a <= max_len and not _covered(segs, a, y, b, y) and not _segment_in_rects(a, y, b, y, holes):
                extra.append((a, y, b, y, 0.23, False))
    for x, ys in by_x.items():
        ys.sort()
        for a, b in zip(ys, ys[1:]):
            if b - a <= max_len and not _covered(segs, x, a, x, b) and not _segment_in_rects(x, a, x, b, holes):
                extra.append((x, a, x, b, 0.23, False))
    return extra


def _split_at_crossings(segs):
    """Split beams where another beam meets or crosses them (beam-on-beam supports)."""
    pts = set()
    for s in segs:
        pts.add((_r(s[0]), _r(s[1])))
        pts.add((_r(s[2]), _r(s[3])))
    hs = [s for s in segs if abs(s[1] - s[3]) < TOL]
    vs = [s for s in segs if abs(s[0] - s[2]) < TOL]
    for h in hs:
        for v in vs:
            x, y = v[0], h[1]
            if min(h[0], h[2]) - TOL <= x <= max(h[0], h[2]) + TOL and min(v[1], v[3]) - TOL <= y <= max(v[1], v[3]) + TOL:
                pts.add((_r(x), _r(y)))
    out = []
    for s in segs:
        x1, y1, x2, y2, t, on_wall = s
        horiz = abs(y1 - y2) < TOL
        if horiz:
            cuts = sorted({p[0] for p in pts if abs(p[1] - y1) < TOL and min(x1, x2) + TOL < p[0] < max(x1, x2) - TOL})
            stops = [min(x1, x2)] + cuts + [max(x1, x2)]
            out += [(a, y1, b, y1, t, on_wall) for a, b in zip(stops, stops[1:])]
        else:
            cuts = sorted({p[1] for p in pts if abs(p[0] - x1) < TOL and min(y1, y2) + TOL < p[1] < max(y1, y2) - TOL})
            stops = [min(y1, y2)] + cuts + [max(y1, y2)]
            out += [(x1, a, x1, b, t, on_wall) for a, b in zip(stops, stops[1:])]
    uniq = {}
    for s in out:
        key = tuple(_r(v) for v in s[:4])
        if key not in uniq or (s[5] and not uniq[key][5]):
            uniq[key] = s
    return list(uniq.values())


def _panels(segs, plan: Plan, notes):
    xs = sorted({_r(s[0]) for s in segs} | {_r(s[2]) for s in segs})
    ys = sorted({_r(s[1]) for s in segs} | {_r(s[3]) for s in segs})
    nx, ny = len(xs) - 1, len(ys) - 1
    parent = {(i, j): (i, j) for i in range(nx) for j in range(ny)}

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    footprint = _footprint(plan)
    inside = {(i, j): footprint.contains((xs[i] + xs[i + 1]) / 2, (ys[j] + ys[j + 1]) / 2)
              for i in range(nx) for j in range(ny)}
    for i in range(nx):
        for j in range(ny):
            if not inside[(i, j)]:
                continue
            if i + 1 < nx and inside[(i + 1, j)] and not _covered(segs, xs[i + 1], ys[j], xs[i + 1], ys[j + 1]):
                parent[find((i, j))] = find((i + 1, j))
            if j + 1 < ny and inside[(i, j + 1)] and not _covered(segs, xs[i], ys[j + 1], xs[i + 1], ys[j + 1]):
                parent[find((i, j))] = find((i, j + 1))
    regions = defaultdict(list)
    for c, ok in inside.items():
        if ok:
            regions[find(c)].append(c)
    rects = []
    for cells in regions.values():
        i0, i1 = min(c[0] for c in cells), max(c[0] for c in cells)
        j0, j1 = min(c[1] for c in cells), max(c[1] for c in cells)
        if len(cells) == (i1 - i0 + 1) * (j1 - j0 + 1):
            rects.append(Rect(xs[i0], ys[j0], xs[i1 + 1], ys[j1 + 1]))
        else:
            _note(notes, "warning", "SCH-PANEL", "slab region is not rectangular; split into cells, add a beam to close it",
                  f"x {xs[i0]}-{xs[i1 + 1]}, y {ys[j0]}-{ys[j1 + 1]}")
            rects += [Rect(xs[c[0]], ys[c[1]], xs[c[0] + 1], ys[c[1] + 1]) for c in cells]
    rects.sort(key=lambda r: (-r.y1, r.x0))
    stairs = plan.rects.get("A-STAIR", [])
    lifts = plan.rects.get("A-LIFT", [])
    panels = []
    for k, r in enumerate(rects, 1):
        cx, cy = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2
        kind = "stair" if any(s.contains(cx, cy) for s in stairs) else \
               "lift" if any(s.contains(cx, cy) for s in lifts) else "slab"
        panels.append(Panel(f"S{k}", r.x0, r.y0, r.x1, r.y1, kind, label=_room_at(plan, cx, cy, r)))
    return panels


def _footprint(plan: Plan) -> Rect:
    xs = [v for w in plan.walls for v in (w.x1, w.x2)]
    ys = [v for w in plan.walls for v in (w.y1, w.y2)]
    return Rect(min(xs), min(ys), max(xs), max(ys))


def _cantilevers(plan: Plan, panels: list[Panel], segs, notes):
    fp = _footprint(plan)
    out = []
    for k, r in enumerate(plan.rects.get("A-BALC", []), 1):
        if abs(r.y1 - fp.y0) < TOL:
            edge, line = "S", ("h", fp.y0)
        elif abs(r.y0 - fp.y1) < TOL:
            edge, line = "N", ("h", fp.y1)
        elif abs(r.x1 - fp.x0) < TOL:
            edge, line = "W", ("v", fp.x0)
        elif abs(r.x0 - fp.x1) < TOL:
            edge, line = "E", ("v", fp.x1)
        else:
            _note(notes, "warning", "SCH-BALC", "balcony outline does not touch the building edge; ignored",
                  f"x {r.x0}-{r.x1}, y {r.y0}-{r.y1}")
            continue
        p = Panel(f"CS{k}", r.x0, r.y0, r.x1, r.y1, "cantilever", label="BALCONY", edge=edge)
        p.support_beam = f"{line[0]}:{line[1]}"
        out.append(p)
        proj = (r.y1 - r.y0) if edge in "NS" else (r.x1 - r.x0)
        if proj > 1.5:
            _note(notes, "warning", "SCH-CANT", f"cantilever projects {proj:.2f} m; above 1.5 m needs a back-span check", p.id)
    return out


def _orient(cols, segs, basis, footprint: Rect):
    """Column b (along X) and d (along Y). Long side along the wall on the building edge,
    along the longer framing span inside."""
    small, large = basis.min_column
    out = {}
    for (x, y), why in cols.items():
        on_x_edge = abs(y - footprint.y0) < TOL or abs(y - footprint.y1) < TOL   # wall runs along X
        on_y_edge = abs(x - footprint.x0) < TOL or abs(x - footprint.x1) < TOL
        span_x = sum(abs(s[2] - s[0]) for s in segs if abs(s[1] - s[3]) < TOL and abs(s[1] - y) < TOL
                     and (abs(s[0] - x) < TOL or abs(s[2] - x) < TOL))
        span_y = sum(abs(s[3] - s[1]) for s in segs if abs(s[0] - s[2]) < TOL and abs(s[0] - x) < TOL
                     and (abs(s[1] - y) < TOL or abs(s[3] - y) < TOL))
        if on_x_edge and not on_y_edge:
            along_x = True
        elif on_y_edge and not on_x_edge:
            along_x = False
        else:
            along_x = span_x >= span_y
        out[(x, y)] = (large, small) if along_x else (small, large)
    return out


def _parking_check(project: Project, columns: list[Column], notes):
    for name, plan in project.plans.items():
        bays = plan.rects.get("A-PARK", []) + plan.rects.get("A-DRIVE", [])
        if not bays:
            continue
        for c in columns:
            r = Rect(c.x - c.b / 2, c.y - c.d / 2, c.x + c.b / 2, c.y + c.d / 2)
            for bay in bays:
                if _rect_overlap(r, bay):
                    _note(notes, "warning", "SCH-PARK",
                          f"column {c.id} ({c.b * 1000:.0f}x{c.d * 1000:.0f}) intrudes into a parking bay or drive aisle on sheet '{name}'",
                          c.id)
                    break


def generate(project: Project) -> Scheme:
    basis = project.basis
    plan = project.plans[project.structure_sheet]
    notes: list[dict] = []
    walls = [w for w in plan.walls if w.t >= MAIN_WALL_T]
    partitions = [w for w in plan.walls if w.t < MAIN_WALL_T]
    footprint = _footprint(plan)

    cols = _place_columns(walls, basis, notes)
    segs = _beam_segments(walls, cols)
    holes = plan.rects.get("A-STAIR", []) + plan.rects.get("A-LIFT", [])
    extra = _frame_completion(segs, cols, holes, MAX_FRAME_BEAM)
    segs = [s for s in _split_at_crossings(segs + extra) if math.hypot(s[2] - s[0], s[3] - s[1]) > 0.01]
    short = [s for s in segs if math.hypot(s[2] - s[0], s[3] - s[1]) < MIN_BAY
             and (_r(s[0]), _r(s[1])) in cols and (_r(s[2]), _r(s[3])) in cols]
    if short:
        _note(notes, "warning", "SCH-SHORT",
              f"{len(short)} wall piece(s) shorter than {MIN_BAY:g} m between two columns are not beamed: the bay is "
              "too short for a beam of usable depth; the columns are kept and the wall load is taken by them "
              "(check the wall layout here)", ", ".join(f"({s[0]:g}, {s[1]:g})-({s[2]:g}, {s[3]:g})" for s in short[:6]))
        segs = [s for s in segs if s not in short]

    xs = sorted({k[0] for k in cols})
    ys = sorted({k[1] for k in cols})
    grids_x = [(str(i + 1), x) for i, x in enumerate(xs)]
    grids_y = [(chr(ord("A") + i), y) for i, y in enumerate(ys)]
    gx = {x: n for n, x in grids_x}
    gy = {y: n for n, y in grids_y}

    sizes = _orient(cols, segs, basis, footprint)
    columns = []
    for k, (x, y) in enumerate(sorted(cols, key=lambda p: (-p[1], p[0])), 1):
        b, d = sizes[(x, y)]
        columns.append(Column(f"C{k}", x, y, b, d, f"{cols[(x, y)]} at grid {gy[y]}/{gx[x]}"))
    _note(notes, "info", "SCH-COL", f"{len(columns)} columns placed at wall junctions and span limits; "
          f"initial size {basis.min_column[0] * 1000:.0f}x{basis.min_column[1] * 1000:.0f}, re-sized by design", "")

    def depth_for(span, on_wall):
        return max(0.40, math.ceil(span / 12 / 0.05 - 1e-9) * 0.05)

    beams = []
    segs.sort(key=lambda s: (0 if abs(s[1] - s[3]) < TOL else 1, -s[1], s[0], s[0], -s[3]))
    lines = {}
    for s in segs:
        x1, y1, x2, y2, t, on_wall = s
        horiz = abs(y1 - y2) < TOL
        key = ("h", _r(y1)) if horiz else ("v", _r(x1))
        lines.setdefault(key, f"{'H' if horiz else 'V'}-{gy.get(_r(y1), f'y{_r(y1):g}') if horiz else gx.get(_r(x1), f'x{_r(x1):g}')}")
        span = math.hypot(x2 - x1, y2 - y1)
        b = max(0.23, round(t, 3))
        bm = Beam(f"B{len(beams) + 1}", x1, y1, x2, y2, b, depth_for(span, on_wall), "floor", on_wall, line=lines[key])
        if not on_wall:
            r = Rect(min(x1, x2) - 0.5, min(y1, y2) - 0.5, max(x1, x2) + 0.5, max(y1, y2) + 0.5)
            bm.note = f"no wall on this line: visible beam drop in {_room_at(plan, (x1 + x2) / 2, (y1 + y2) / 2)}"
            _note(notes, "info", "SCH-DROP", bm.note, bm.id)
        beams.append(bm)

    # beams carrying cantilever balconies get extra depth for torsion
    cants = _cantilevers(plan, [], segs, notes)
    for c in cants:
        for bm in beams:
            if c.edge in "NS" and bm.horizontal and abs(bm.y1 - (c.y1 if c.edge == "S" else c.y0)) < TOL \
               and min(bm.x1, bm.x2) < c.x1 and max(bm.x1, bm.x2) > c.x0:
                bm.D = max(bm.D, 0.45)
                bm.note = (bm.note + "; " if bm.note else "") + f"supports balcony {c.id} (torsion)"
            if c.edge in "EW" and not bm.horizontal and abs(bm.x1 - (c.x1 if c.edge == "W" else c.x0)) < TOL \
               and min(bm.y1, bm.y2) < c.y1 and max(bm.y1, bm.y2) > c.y0:
                bm.D = max(bm.D, 0.45)
                bm.note = (bm.note + "; " if bm.note else "") + f"supports balcony {c.id} (torsion)"

    # plinth tie beams on every column line (stair and lift wells included)
    pts = sorted(cols)
    pseg = []
    by_y, by_x = defaultdict(list), defaultdict(list)
    for x, y in pts:
        by_y[y].append(x)
        by_x[x].append(y)
    for y, xs_ in by_y.items():
        xs_.sort()
        pseg += [(a, y, b, y) for a, b in zip(xs_, xs_[1:]) if b - a <= 7.5]
    for x, ys_ in by_x.items():
        ys_.sort()
        pseg += [(x, a, x, b) for a, b in zip(ys_, ys_[1:]) if b - a <= 7.5]
    # plinth beams also under the load-bearing walls of the sheet standing on the plinth
    plinth_lv = next((lv for lv in project.levels if lv.kind == "plinth"), None)
    if plinth_lv and plinth_lv.sheet_above in project.plans:
        pw = [w for w in project.plans[plinth_lv.sheet_above].walls if w.t >= MAIN_WALL_T]
        pseg += [s_[:4] for s_ in _beam_segments(pw, cols)]
    pseg = [s_[:4] for s_ in _split_at_crossings([(a, b_, c_, d_, 0.23, True) for a, b_, c_, d_ in pseg])]
    pseg = [s_ for s_ in pseg if math.hypot(s_[2] - s_[0], s_[3] - s_[1]) > 0.01]
    pseg.sort(key=lambda s: (0 if abs(s[1] - s[3]) < TOL else 1, -s[1], s[0]))
    for k, (x1, y1, x2, y2) in enumerate(pseg, 1):
        horiz = abs(y1 - y2) < TOL
        line = f"P{'H' if horiz else 'V'}-{gy.get(_r(y1), f'y{_r(y1):g}') if horiz else gx.get(_r(x1), f'x{_r(x1):g}')}"
        beams.append(Beam(f"PB{k}", x1, y1, x2, y2, 0.23, 0.40, "plinth", True, line=line))

    panels = _panels([s for s in segs], plan, notes)
    panels += cants
    for w in partitions:
        _note(notes, "info", "SCH-PART",
              f"{w.t * 1000:.0f} mm partition ({w.x1:g},{w.y1:g})-({w.x2:g},{w.y2:g}) carried by the slab as an equivalent load", "")
    if any(p.kind == "stair" for p in panels):
        _note(notes, "limit", "LIM-STAIR", "stair flights and landings are applied as loads on the well beams; "
              "the stair itself is not designed in Phase 0", "")

    scheme = Scheme(columns, beams, panels, grids_x, grids_y, notes)
    _parking_check(project, columns, notes)
    return scheme


def preliminary_column_sizes(scheme: Scheme, project: Project, floors: int, intensity: float = 14.0):
    """Grow columns from tributary area so the first analysis starts near the final size.
    Pu = 1.5 x intensity x area x floors; Ag = 1.3 Pu / (0.4 fck (1-p) + 0.67 fy p), p = 1.5 %."""
    basis = project.basis
    trib = defaultdict(float)
    for p in scheme.panels:
        if p.kind == "cantilever":
            continue
        corners = [c for c in scheme.columns if p.x0 - TOL <= c.x <= p.x1 + TOL and p.y0 - TOL <= c.y <= p.y1 + TOL
                   and (abs(c.x - p.x0) < TOL or abs(c.x - p.x1) < TOL) and (abs(c.y - p.y0) < TOL or abs(c.y - p.y1) < TOL)]
        area = (p.x1 - p.x0) * (p.y1 - p.y0)
        for c in corners:
            trib[c.id] += area / max(len(corners), 1)
    stress = 0.4 * basis.fck_column * 0.985 + 0.67 * basis.fy * 0.015
    for c in scheme.columns:
        pu = 1.5 * intensity * trib[c.id] * floors * 1e3
        ag = 1.3 * pu / stress / 1e6
        if c.shape == "circle":
            while "b" not in c.fixed and math.pi * c.b * c.b / 4 < ag - 1e-9:
                c.b = c.d = round(c.b + 0.05, 3)
            continue
        if "b" in c.fixed and "d" in c.fixed:
            continue
        while c.b * c.d < ag - 1e-9:
            if max(c.b, c.d) < 0.60:
                grow_b = c.b >= c.d
            else:
                grow_b = c.b <= c.d
            if "b" in c.fixed:            # a size the user fixed stays; the other one grows
                grow_b = False
            elif "d" in c.fixed:
                grow_b = True
            if grow_b:
                c.b = round(c.b + 0.05, 3)
            else:
                c.d = round(c.d + 0.05, 3)
    return trib
