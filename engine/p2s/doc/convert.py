"""Conversions between the project document and the engine's model.

    graph_from_plan(Plan)  -> PlanGraph     a DXF sheet as read by ingest.dxf_plan, made editable
    plan_from_graph(PlanGraph) -> Plan      what the scheme generator and the load builder read
    doc_from_v1(folder)    -> ProjectDoc    a v1 folder: project.json plus one DXF per sheet
    project_from_doc(doc)  -> Project       the engine's Project

The round trip Plan -> PlanGraph -> Plan is exact: walls keep their direction and order, openings
keep their start and end, labels and zone rectangles keep their coordinates. Nodes are shared only
where wall ends coincide exactly, so nothing moves.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..ingest.dxf_plan import ANGLE_TOL, DRIFT, TOL, read_plan
from ..model import Label, Level, Opening, Plan, Project, Rect, Wall
from .models import LevelSpec, OpeningSpec, PlanGraph, PlanNode, ProjectDoc, RoomSpec, TankSpec, WallSpec, ZoneSpec, make_basis

# zone kind <-> the DXF layer the scheme generator and load builder look for
ZONE_LAYER = {"balcony": "A-BALC", "stair": "A-STAIR", "lift": "A-LIFT", "parking": "A-PARK",
              "drive": "A-DRIVE", "plot": "A-PLOT"}
LAYER_ZONE = {v: k for k, v in ZONE_LAYER.items()}


def graph_from_plan(plan: Plan) -> PlanGraph:
    nodes: dict[str, PlanNode] = {}
    node_at: dict[tuple[float, float], str] = {}

    def node(x: float, y: float) -> str:
        key = (x, y)
        if key not in node_at:
            nid = f"n{len(node_at) + 1}"
            node_at[key] = nid
            nodes[nid] = PlanNode(x=x, y=y)
        return node_at[key]

    walls, openings = {}, {}
    for i, w in enumerate(plan.walls, 1):
        wid = f"w{i}"
        walls[wid] = WallSpec(a=node(w.x1, w.y1), b=node(w.x2, w.y2), t=w.t)
        for op in w.openings:
            openings[f"o{len(openings) + 1}"] = OpeningSpec(wall=wid, kind=op.kind, start=op.start, end=op.end,
                                                            sill=op.sill, head=op.head)
    rooms = {f"r{i}": RoomSpec(seed=(lb.x, lb.y), name=lb.text) for i, lb in enumerate(plan.labels, 1)}
    zones = {}
    for layer, rects in plan.rects.items():
        if layer not in LAYER_ZONE:
            raise ValueError(f"{plan.name}: zone layer {layer} has no zone kind")
        for r in rects:
            zones[f"z{len(zones) + 1}"] = ZoneSpec(kind=LAYER_ZONE[layer],
                                                   poly=[(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1)])
    return PlanGraph(nodes=nodes, walls=walls, openings=openings, rooms=rooms, zones=zones, notes=list(plan.warnings))


def plan_from_graph(g: PlanGraph, name: str) -> Plan:
    """The engine reads walls on the X and Y axes only. Walls within the DXF reader's tolerance of an
    axis are set exactly on it; walls further off are left out with a warning, as the reader does."""
    by_wall: dict[str, list[Opening]] = {}
    for o in g.openings.values():
        by_wall.setdefault(o.wall, []).append(Opening(o.kind, o.start, o.end, o.sill, o.head))
    walls, skew = [], []
    for wid, w in g.walls.items():
        a, b = g.nodes[w.a], g.nodes[w.b]
        x1, y1, x2, y2 = a.x, a.y, b.x, b.y
        dx, dy = abs(x2 - x1), abs(y2 - y1)
        if dx > TOL and dy <= max(DRIFT, ANGLE_TOL * dx):
            y1 = y2 = (y1 + y2) / 2
        elif dy > TOL and dx <= max(DRIFT, ANGLE_TOL * dy):
            x1 = x2 = (x1 + x2) / 2
        else:
            skew.append(wid)
            continue
        walls.append(Wall(x1, y1, x2, y2, w.t, by_wall.get(wid, [])))
    notes = list(g.notes)
    if skew:
        notes.append(f"{len(skew)} walls more than about 1 degree off the X or Y axis are not framed "
                     f"({', '.join(skew[:6])}{', ...' if len(skew) > 6 else ''}); the engine reads orthogonal plans only")
    labels = [Label(r.name, r.seed[0], r.seed[1]) for r in g.rooms.values()]
    rects: dict[str, list[Rect]] = {}
    for z in g.zones.values():
        xs, ys = [p[0] for p in z.poly], [p[1] for p in z.poly]
        rects.setdefault(ZONE_LAYER[z.kind], []).append(Rect(min(xs), min(ys), max(xs), max(ys)))
    return Plan(name, walls, labels, rects, notes)


def doc_from_v1(folder: str | Path, cfg: dict | None = None) -> ProjectDoc:
    """A v1 project folder (project.json naming DXF sheets) as a project document."""
    folder = Path(folder)
    if cfg is None:
        cfg = json.loads((folder / "project.json").read_text())
    basis = cfg.get("basis", {})
    make_basis(basis)                     # report a bad basis field before reading drawings, as v1 did
    sheets = {name: graph_from_plan(read_plan(folder / fn, name, units=cfg.get("units")))
              for name, fn in cfg["sheets"].items()}
    levels = [LevelSpec(name=lv["name"], z=float(lv["z"]), kind=lv["kind"], sheet=lv.get("sheet_above"))
              for lv in cfg["levels"]]
    tank = cfg.get("tank")
    if tank:
        tank = TankSpec(rect=tuple(tank["rect"]), load=float(tank["load"]), level=tank["level"], note=tank.get("note", ""))
    return ProjectDoc(name=cfg.get("name", folder.name), basis=basis, levels=levels, sheets=sheets,
                      structure_sheet=cfg.get("structure_sheet") or None,
                      parapet_height=float(cfg.get("parapet_height", 1.0)), tank=tank or None)


def project_from_doc(doc: ProjectDoc) -> Project:
    basis = make_basis(doc.basis)
    plans = {name: plan_from_graph(g, name) for name, g in doc.sheets.items()}
    levels = [Level("Foundation", -basis.foundation_depth, "foundation")]
    for lv in sorted(doc.levels, key=lambda lv: lv.z):
        levels.append(Level(lv.name, float(lv.z), lv.kind, lv.sheet))
    for lo, hi in zip(levels, levels[1:]):
        lo.storey_height_above = round(hi.z - lo.z, 4)
    levels[-1].storey_height_above = float(doc.parapet_height)

    plot = None
    if doc.site.plot:
        xs, ys = [p[0] for p in doc.site.plot], [p[1] for p in doc.site.plot]
        plot = Rect(min(xs), min(ys), max(xs), max(ys))
    else:
        for p in plans.values():
            if "A-PLOT" in p.rects:
                plot = p.rects["A-PLOT"][0]
                break
    tank = None
    if doc.tank:
        t = doc.tank
        tank = {"rect": Rect(*t.rect), "load": float(t.load), "level": t.level, "note": t.note}
    proj = Project(doc.name, basis, levels, plans, plot, tank)
    proj.structure_sheet = doc.structure_sheet or next(iter(plans))
    return proj
