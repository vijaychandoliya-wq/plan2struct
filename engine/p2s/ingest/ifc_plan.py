"""An architect's IFC as plan sheets (phase H4): the IFC counterpart of ingest/dxf_plan.py.

Per building storey it reads the walls (IfcWall and its standard case), the doors, windows and plain openings cut in
them, the room names (IfcSpace), and the stairs, lifts and balconies, and gives a `Plan` for each: the same thing the DXF
reader gives, so everything after it (the plan graph, the editor, the structural scheme) is unchanged.

Geometry comes from IfcOpenShell's own tessellation in world coordinates, not from the axis or the profile of each wall,
so it does not matter how the architect modelled a wall (swept profile, mapped item, boolean, mesh). A wall's footprint is
the projection of its mesh on the plan; its centre line and thickness are the long axis and the short side of the smallest
rectangle around that footprint.

What it does with what the engine cannot take:
  * the whole model is turned by the dominant wall direction when that is not on the X and Y axes (a building drawn at
    30 degrees to north), and moved to the origin when it is georeferenced far away; both are reported;
  * a wall more than 3 degrees off the axes after that is left out, with a note, as in the DXF export;
  * walls under 0.5 m high (parapets, kerbs), thicker than 1 m, or shorter than 0.2 m are left out, with a count;
  * a wall lying on another (the same line within 20 mm, one inside the other) is merged into it, and its openings go with it;
  * columns, beams, slabs and footings in the file are not read: the engine designs its own, and the count is reported.
"""
from __future__ import annotations

import math
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

try:
    import ifcopenshell
    import ifcopenshell.geom
    import ifcopenshell.util.element as _el
    import ifcopenshell.util.unit as _unit
    import shapely
    from shapely.geometry import Point, Polygon
    AVAILABLE = True
except ImportError:                                            # pragma: no cover - only where ifcopenshell is not installed
    AVAILABLE = False

from ..doc.convert import ZONE_LAYER
from ..model import Label, Opening, Plan, Rect, Wall
from .dxf_plan import _snap_ends

AXIS_TOL = math.radians(3.0)       # a wall this close to an axis is straightened onto it
MIN_HEIGHT = 0.5                   # m: shorter walls are parapets and kerbs
MIN_LENGTH = 0.2
MAX_THICKNESS = 1.0                # WallSpec's own limit
MIN_OPENING = 0.3                  # m, width and height
FAR = 500.0                        # m: a model whose walls are this far from the origin is moved to it
ZONE_WORDS = {
    "lift": ("lift", "elevator"),
    "stair": ("stair",),
    "balcony": ("balcon", "veranda"),
    "parking": ("parking", "garage"),
    "drive": ("driveway",),
}
OPEN_ZONES = {"balcony", "parking", "drive"}                   # no walls round them: a room name there would find no closed room
OPENING_LAYER = {"door": "IFC-DOOR", "window": "IFC-WINDOW", "opening": "IFC-OPENING"}


def require():
    if not AVAILABLE:
        raise RuntimeError("reading an IFC needs ifcopenshell: pip install ifcopenshell")


@dataclass
class StoreyPlan:
    name: str
    elevation: float                                   # m
    plan: Plan
    shapes: list[tuple[str, list[tuple[float, float]], bool]] = field(default_factory=list)   # layer, points, closed
    texts: list[dict] = field(default_factory=list)    # {"at": [x, y], "h", "rot", "text", "layer"}


@dataclass
class IfcPlans:
    storeys: dict[str, StoreyPlan]
    rotation: float = 0.0                              # degrees the model was turned by (anticlockwise) to square it
    shift: tuple[float, float] = (0.0, 0.0)            # metres the model was moved by
    warnings: list[str] = field(default_factory=list)
    ignored: dict[str, int] = field(default_factory=dict)   # IFC class -> how many, not read

    def pick(self, storey: str | None = None) -> StoreyPlan:
        """The storey asked for (by name, case ignored), or the one with the most walls."""
        if storey is not None:
            hit = [s for n, s in self.storeys.items() if n.lower() == storey.lower()]
            if not hit:
                raise ValueError(f"no storey named {storey!r}; the storeys are {', '.join(self.storeys)}")
            return hit[0]
        if not self.storeys:
            raise ValueError("the IFC has no walls")
        return max(self.storeys.values(), key=lambda s: (len(s.plan.walls), s.elevation))


# ---------------------------------------------------------------------------------------------------- geometry
def _shapes(f, elements) -> dict[int, tuple[np.ndarray, np.ndarray]]:
    """{step id: (vertices (n, 3) in metres and world coordinates, triangles (m, 3))} for the elements that have a body."""
    out: dict[int, tuple[np.ndarray, np.ndarray]] = {}
    if not elements:
        return out
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)
    it = ifcopenshell.geom.iterator(settings, f, max(1, os.cpu_count() or 1), include=list(elements))
    if it.initialize():
        while True:
            sh = it.get()
            g = sh.geometry
            v = np.asarray(g.verts, float).reshape(-1, 3)
            t = np.asarray(g.faces, int).reshape(-1, 3)
            if len(v) and len(t):
                out[sh.id] = (v, t)
            if not it.next():
                break
    return out


def _footprint(v: np.ndarray, t: np.ndarray):
    """The outline of a mesh seen from above: the union of its triangles projected on the plan, or None."""
    p = v[:, :2][t]
    a = 0.5 * np.abs((p[:, 1, 0] - p[:, 0, 0]) * (p[:, 2, 1] - p[:, 0, 1]) - (p[:, 2, 0] - p[:, 0, 0]) * (p[:, 1, 1] - p[:, 0, 1]))
    p = p[a > 1e-8]
    if not len(p):
        return None
    u = shapely.union_all(shapely.polygons(p)).buffer(0.002, join_style=2).buffer(-0.002, join_style=2)
    if u.is_empty:
        return None
    if u.geom_type == "MultiPolygon":
        parts = sorted(u.geoms, key=lambda g: -g.area)
        return parts[0], sum(g.area for g in parts[1:]) > 0.05 * u.area
    return u, False


def _rect(poly):
    """(centre, unit direction of the long side, long side, short side) of the smallest rectangle around a polygon."""
    r = poly.minimum_rotated_rectangle
    if r.geom_type != "Polygon":
        return None
    c = np.asarray(r.exterior.coords)[:4]
    e1, e2 = c[1] - c[0], c[2] - c[1]
    l1, l2 = float(np.hypot(*e1)), float(np.hypot(*e2))
    d, long_, short = (e1 / l1, l1, l2) if l1 >= l2 else (e2 / l2, l2, l1)
    return c.mean(axis=0), d, long_, short


def _fold(a: float) -> float:
    """An angle folded into (-45, 45] degrees, in radians: how far a direction is from the nearest axis."""
    a = (a + math.pi / 4) % (math.pi / 2) - math.pi / 4
    return a


def _pts(poly) -> list[tuple[float, float]]:
    return [(round(x, 3), round(y, 3)) for x, y in list(poly.exterior.coords)[:-1]]


def _spans(v: np.ndarray):
    return v.min(axis=0), v.max(axis=0)


# ---------------------------------------------------------------------------------------------------- the file
def _storey_of(el):
    """The building storey an element belongs to, through containment or aggregation, or None."""
    seen = 0
    cur = el
    while cur is not None and seen < 8:
        if cur.is_a("IfcBuildingStorey"):
            return cur
        cur = _el.get_container(cur) or _el.get_aggregate(cur)
        seen += 1
    return None


def _label(sp) -> str:
    for a in (sp.LongName, sp.Name):
        if a and str(a).strip():
            return str(a).strip()
    return ""


NOT_A_ZONE = ("lobby", "foyer", "machine", "waiting", "entrance", "vestibule")   # next to a lift or stair, not it


def _zone_of(*words) -> str | None:
    text = " ".join(str(w).lower() for w in words if w)
    if any(k in text for k in NOT_A_ZONE):
        return None
    for kind, keys in ZONE_WORDS.items():
        if any(k in text for k in keys):
            return kind
    return None


def _iou(a: Rect, b: Rect) -> float:
    w = min(a.x1, b.x1) - max(a.x0, b.x0)
    h = min(a.y1, b.y1) - max(a.y0, b.y0)
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    return inter / ((a.x1 - a.x0) * (a.y1 - a.y0) + (b.x1 - b.x0) * (b.y1 - b.y0) - inter)


def read(path: str | Path, rotate: bool = True) -> IfcPlans:
    """Every storey of the IFC as a plan. Raises ValueError for a file that cannot be read."""
    require()
    try:
        f = ifcopenshell.open(str(path))
    except Exception as exc:                                    # ifcopenshell raises plain Exception subclasses for junk
        raise ValueError(f"not a readable IFC: {exc}") from exc
    if f.schema not in ("IFC2X3", "IFC4", "IFC4X3"):
        raise ValueError(f"IFC schema {f.schema} is not supported")

    notes: list[str] = []
    walls_e = list(f.by_type("IfcWall"))
    doors_e = list(f.by_type("IfcDoor"))
    windows_e = list(f.by_type("IfcWindow"))
    spaces_e = list(f.by_type("IfcSpace"))
    stairs_e = list(f.by_type("IfcStair")) + list(f.by_type("IfcStairFlight"))
    lifts_e = [e for e in f.by_type("IfcTransportElement") if (getattr(e, "PredefinedType", None) or "") == "ELEVATOR"]
    openings_e = list(f.by_type("IfcOpeningElement"))
    shapes = _shapes(f, walls_e + doors_e + windows_e + spaces_e + stairs_e + lifts_e + openings_e)
    ignored = {c: n for c in ("IfcColumn", "IfcBeam", "IfcSlab", "IfcFooting", "IfcCurtainWall") if (n := len(f.by_type(c)))}

    def has(e):
        return e.id() in shapes

    # --- the whole model squared up: turn by the dominant wall direction, move it home if it is far away
    foot0 = {e.id(): _footprint(*shapes[e.id()]) for e in walls_e if has(e)}
    rects0 = {i: _rect(p[0]) for i, p in foot0.items() if p}
    rects0 = {i: r for i, r in rects0.items() if r and r[2] >= MIN_LENGTH}
    rot = 0.0
    if rotate and rects0:
        w = np.array([r[2] for r in rects0.values()])
        a = np.array([math.atan2(r[1][1], r[1][0]) for r in rects0.values()])
        psi = math.atan2((w * np.sin(4 * a)).sum(), (w * np.cos(4 * a)).sum()) / 4
        share = w[np.abs([_fold(x - psi) for x in a]) <= AXIS_TOL].sum() / w.sum()
        if abs(psi) > math.radians(0.3) and share >= 0.6:
            rot = psi
    shift = (0.0, 0.0)
    if rot:
        c, s = math.cos(-rot), math.sin(-rot)
        for i, (v, t) in list(shapes.items()):
            shapes[i] = (np.column_stack([c * v[:, 0] - s * v[:, 1], s * v[:, 0] + c * v[:, 1], v[:, 2]]), t)
    if foot0:
        pts = np.vstack([shapes[i][0] for i in foot0])
        if max(abs(pts[:, 0].min()), abs(pts[:, 1].min())) > FAR:
            shift = (round(float(pts[:, 0].min()), 0), round(float(pts[:, 1].min()), 0))
            for i, (v, t) in list(shapes.items()):
                shapes[i] = (v - np.array([shift[0], shift[1], 0.0]), t)
    if rot:
        notes.append(f"the model was turned {-math.degrees(rot):+.2f} degrees to put its walls on the X and Y axes")
    if shift != (0.0, 0.0):
        notes.append(f"the model was {math.hypot(*shift):,.0f} m from the origin and was moved to it by ({-shift[0]:,.0f}, {-shift[1]:,.0f}) m")

    # --- storeys, by elevation
    scale = _unit.calculate_unit_scale(f)
    storeys = sorted(f.by_type("IfcBuildingStorey"), key=lambda s: (s.Elevation or 0.0))
    names: dict[int, str] = {}
    for i, st in enumerate(storeys):
        base = str(st.Name or st.LongName or f"Storey {i + 1}").strip() or f"Storey {i + 1}"
        names[st.id()] = base if base not in names.values() else f"{base} #{st.id()}"
    elev = {st.id(): float((st.Elevation or 0.0) * scale) for st in storeys}
    out: dict[int, StoreyPlan] = {st.id(): StoreyPlan(names[st.id()], elev[st.id()], Plan(names[st.id()])) for st in storeys}

    def storey_for(e):
        st = _storey_of(e)
        if st is not None:
            return out[st.id()]
        if not out:                                             # a file with no storeys: one pseudo storey
            out[0] = StoreyPlan("Level 0", 0.0, Plan("Level 0"))
            names[0] = "Level 0"
        if len(out) == 1:
            return next(iter(out.values()))
        z = float(shapes[e.id()][0][:, 2].min()) if has(e) else 0.0
        return min(out.values(), key=lambda sp: abs(sp.elevation - z))

    # --- walls
    sk = {"low": 0, "thin": 0, "short": 0, "thick": 0, "off": 0, "curved": 0}
    straight: dict[int, tuple[StoreyPlan, Wall, Polygon, float, float]] = {}
    for e in walls_e:
        if not has(e):
            continue
        v, t = shapes[e.id()]
        fp = _footprint(v, t)
        if fp is None:
            continue
        poly, split = fp
        rc = _rect(poly)
        if rc is None:
            continue
        c, d, length, thick = rc
        z0, z1 = float(v[:, 2].min()), float(v[:, 2].max())
        if z1 - z0 < MIN_HEIGHT:
            sk["low"] += 1
            continue
        if length < MIN_LENGTH:
            sk["short"] += 1
            continue
        if thick > MAX_THICKNESS:
            sk["thick"] += 1
            continue
        if thick < 0.04:
            sk["thin"] += 1
            continue
        ang = math.atan2(d[1], d[0])
        if abs(_fold(ang)) > AXIS_TOL:
            sk["off"] += 1
            continue
        if split or poly.area < 0.85 * poly.minimum_rotated_rectangle.area:
            sk["curved"] += 1
        horiz = abs(math.sin(ang)) < math.sqrt(0.5)
        cx, cy, length = float(c[0]), float(c[1]), float(length)
        if horiz:
            w = Wall(cx - length / 2, cy, cx + length / 2, cy, round(float(thick), 3))
        else:
            w = Wall(cx, cy - length / 2, cx, cy + length / 2, round(float(thick), 3))
        sp = storey_for(e)
        straight[e.id()] = (sp, w, poly, z0, z1)
        sp.plan.walls.append(w)
        sp.shapes.append(("IFC-WALL", _pts(poly), True))
    for key, msg in (("low", "{} walls under 0.5 m high (parapets, kerbs) were left out"),
                     ("short", "{} walls shorter than 0.2 m were left out"),
                     ("thick", "{} walls thicker than 1 m were left out"),
                     ("thin", "{} walls thinner than 40 mm were left out"),
                     ("off", "{} walls more than 3 degrees off the X and Y axes were left out"),
                     ("curved", "{} walls are not straight rectangles on plan: the rectangle around each was used")):
        if sk[key]:
            notes.append(msg.format(sk[key]))
    merged = _merge_duplicates(straight, out)
    if merged:
        notes.append(f"{len(merged)} walls lying on other walls were merged into them")
    for sp in out.values():
        _snap_ends(sp.plan.walls)
        for w in sp.plan.walls:                                 # no negative zeros, plain floats
            w.x1, w.y1, w.x2, w.y2 = (float(v) + 0.0 for v in (w.x1, w.y1, w.x2, w.y2))

    # --- doors, windows and plain openings, measured along the walls as they now stand
    def place(wall_id: int, kind: str, v: np.ndarray) -> bool:
        sp, w, poly, z0, z1 = straight[wall_id]
        lo, hi = _spans(v)
        a, b = (lo[0] - w.x1, hi[0] - w.x1) if w.horizontal else (lo[1] - w.y1, hi[1] - w.y1)
        L = w.length
        a, b = max(a, 0.0), min(b, L)
        sill, head = max(lo[2] - z0, 0.0), min(hi[2] - z0, z1 - z0)
        if b - a < MIN_OPENING or head - sill < MIN_OPENING:
            return False
        if any(a < o.end - 1e-3 and b > o.start + 1e-3 for o in w.openings):
            notes.append("an opening that overlaps another in the same wall was left out")
            return False
        w.openings.append(Opening(kind, round(float(a), 3), round(float(b), 3), round(float(sill), 3), round(float(head), 3)))
        x0, y0, x1, y1 = float(lo[0]), float(lo[1]), float(hi[0]), float(hi[1])
        sp.shapes.append((OPENING_LAYER[kind], [(round(x0, 3), round(y0, 3)), (round(x1, 3), round(y0, 3)), (round(x1, 3), round(y1, 3)), (round(x0, 3), round(y1, 3))], True))
        return True

    filled: set[int] = set()
    for e in walls_e:
        if e.id() not in straight and e.id() not in merged:
            continue
        host_id = merged.get(e.id(), e.id())
        for rel in e.HasOpenings or []:
            op = rel.RelatedOpeningElement
            fillers = [r.RelatedBuildingElement for r in (op.HasFillings or [])]
            kinds = [("door" if x.is_a("IfcDoor") else "window" if x.is_a("IfcWindow") else "opening") for x in fillers]
            src = [x for x in fillers if has(x)]
            if src:
                kind = kinds[fillers.index(src[0])]
                v = np.vstack([shapes[x.id()][0] for x in src])
            elif has(op):
                kind = "door" if "door" in kinds else "window" if "window" in kinds else "opening"
                v = shapes[op.id()][0]
            else:
                continue
            filled.update(x.id() for x in fillers)
            place(host_id, kind, v)
    for e in doors_e + windows_e:                               # doors and windows that fill no opening: the wall they stand in
        if e.id() in filled or not has(e):
            continue
        v = shapes[e.id()][0]
        centre = Point(float(v[:, 0].mean()), float(v[:, 1].mean()))
        st = _storey_of(e)
        host = None
        for wid, (sp, w, poly, z0, z1) in straight.items():
            if (st is None or sp is out.get(st.id())) and poly.distance(centre) <= 0.05 and z0 - 0.2 <= v[:, 2].min() <= z1:
                host = wid
                break
        if host is None:
            notes.append(f"{e.is_a()[3:].lower()} {e.Name or e.id()} stands in no wall and was left out")
            continue
        place(host, "door" if e.is_a("IfcDoor") else "window", v)

    # --- rooms and zones
    for e in spaces_e:
        if not has(e):
            continue
        fp = _footprint(*shapes[e.id()])
        if fp is None:
            continue
        poly = fp[0]
        sp = storey_for(e)
        name = _label(e)
        kind = _zone_of(e.Name, e.LongName, e.ObjectType)
        rp = poly.representative_point()
        if name and kind not in OPEN_ZONES:
            sp.plan.labels.append(Label(name, round(rp.x, 3), round(rp.y, 3)))
            sp.texts.append({"at": [round(rp.x, 3), round(rp.y, 3)], "h": 0.2, "rot": 0.0, "text": name[:80], "layer": "IFC-SPACE"})
        sp.shapes.append(("IFC-SPACE", _pts(poly), True))
        if kind:
            minx, miny, maxx, maxy = poly.bounds
            _add_zone(sp, kind, Rect(round(minx, 3), round(miny, 3), round(maxx, 3), round(maxy, 3)))
    parents: dict[int, list] = {}
    for e in stairs_e:
        if has(e):
            key = (_el.get_aggregate(e).id() if e.is_a("IfcStairFlight") and _el.get_aggregate(e) is not None else e.id())
            parents.setdefault(key, []).append(e)
    for key, parts in parents.items():
        v = np.vstack([shapes[p.id()][0] for p in parts])
        lo, hi = _spans(v)
        _add_zone(storey_for(parts[0]), "stair", Rect(round(lo[0], 3), round(lo[1], 3), round(hi[0], 3), round(hi[1], 3)))
    for e in lifts_e:
        if has(e):
            lo, hi = _spans(shapes[e.id()][0])
            _add_zone(storey_for(e), "lift", Rect(round(lo[0], 3), round(lo[1], 3), round(hi[0], 3), round(hi[1], 3)))

    if ignored:
        notes.append("not read, the engine designs its own: " + ", ".join(f"{n} {c[3:].lower()}s" for c, n in ignored.items()))
    result = {sp.name: sp for sp in out.values() if sp.plan.walls or sp.plan.labels}
    for sp in result.values():
        sp.plan.warnings = list(notes)
    return IfcPlans(result, round(-math.degrees(rot), 4) + 0.0, shift, notes, ignored)


def _merge_duplicates(straight: dict, out: dict) -> dict[int, int]:
    """Drop each wall that lies on another one (same line within 20 mm, nearly all of it inside the other): {dropped id: kept id}.
    The longer wall is kept; at equal length the thicker."""
    groups: dict[tuple[int, bool], list[int]] = {}
    for eid, (sp, w, poly, z0, z1) in straight.items():
        groups.setdefault((id(sp), w.horizontal), []).append(eid)
    dropped: dict[int, int] = {}

    def span(w):
        return (w.x1, w.x2) if w.horizontal else (w.y1, w.y2)

    for (_, horiz), ids in groups.items():
        perp = lambda i: straight[i][1].y1 if horiz else straight[i][1].x1                  # noqa: E731
        ids.sort(key=perp)
        for n, i in enumerate(ids):
            if i in dropped:
                continue
            for j in ids[n + 1:]:
                if perp(j) - perp(i) > 0.02:
                    break
                if j in dropped or i in dropped:
                    continue
                wi, wj = straight[i][1], straight[j][1]
                (a0, a1), (b0, b1) = span(wi), span(wj)
                overlap = min(a1, b1) - max(a0, b0)
                if overlap >= 0.9 * min(a1 - a0, b1 - b0):
                    keep, drop = (i, j) if (a1 - a0, wi.t) >= (b1 - b0, wj.t) else (j, i)
                    dropped[drop] = keep
                    sp = straight[drop][0]
                    sp.plan.walls = [w for w in sp.plan.walls if w is not straight[drop][1]]
                    del straight[drop]
                    if drop == i:
                        break
    return dropped


def _add_zone(sp: StoreyPlan, kind: str, rect: Rect) -> None:
    layer = ZONE_LAYER[kind]
    if any(_iou(rect, r) > 0.5 for r in sp.plan.rects.get(layer, [])):      # a stair space and its stair: one zone
        return
    sp.plan.rects.setdefault(layer, []).append(rect)
    sp.shapes.append((f"IFC-{kind.upper()}", [(rect.x0, rect.y0), (rect.x1, rect.y0), (rect.x1, rect.y1), (rect.x0, rect.y1)], True))


def read_plan(path: str | Path, name: str | None = None, storey: str | None = None) -> Plan:
    """One storey of an IFC as a Plan, as `read_plan` of the DXF reader does: the storey named, or the one with most walls."""
    plans = read(path)
    sp = plans.pick(storey)
    if name:
        sp.plan.name = name
    return sp.plan
