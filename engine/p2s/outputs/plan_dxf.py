"""Architectural plan export (phase H2): a sheet of the project document as a DXF the engine's own reader takes back.

Layers follow what `ingest.dxf_plan` reads, so the round trip DXF -> project -> DXF -> project gives the same walls,
openings, rooms and zones:

    A-WALL        two face lines per wall piece, broken at every opening
    A-WALL-PATT   a solid fill of each wall piece (ignored by the reader; it makes the plan look like a plan)
    A-DOOR        the leaf and the swing arc of a door, hinged at the near jamb
    A-GLAZ        three lines across a window
    A-ANNO-ROOM   the room names, at their seed points
    A-BALC, A-STAIR, A-LIFT, A-PARK, A-DRIVE, A-PLOT   the zone outlines

Coordinates are metres ($INSUNITS 6). What a DXF cannot say is dropped: sill and head heights are re-derived by the reader
(a window up to 0.75 m wide is a ventilator), a plain opening wider than 2 m reads back as a break in the wall, and a door
always swings to the same side. Walls are orthogonal only, as everywhere in the engine."""
from __future__ import annotations

import ezdxf

from ..doc.convert import ZONE_LAYER, plan_from_graph
from ..doc.models import PlanGraph
from ..model import Plan

LAYERS = {"A-WALL": 7, "A-WALL-PATT": 8, "A-DOOR": 3, "A-GLAZ": 5, "A-ANNO-ROOM": 2,
          "A-BALC": 6, "A-STAIR": 4, "A-LIFT": 4, "A-PARK": 9, "A-DRIVE": 9, "A-PLOT": 1}
TEXT_HEIGHT = 0.18


def _pieces(w):
    """The solid pieces of a wall along its axis, as (a, b) in drawing coordinates between its openings."""
    horizontal = abs(w.y2 - w.y1) < 1e-9
    a0, a1 = (w.x1, w.x2) if horizontal else (w.y1, w.y2)
    sign = 1.0 if a1 >= a0 else -1.0                           # openings are distances from node a, toward node b
    gaps = sorted((*sorted((a0 + sign * o.start, a0 + sign * o.end)), o) for o in w.openings)
    lo, hi = min(a0, a1), max(a0, a1)
    out, cursor = [], lo
    for g0, g1, _ in gaps:
        if g0 > cursor + 1e-9:
            out.append((cursor, g0))
        cursor = max(cursor, g1)
    if hi > cursor + 1e-9:
        out.append((cursor, hi))
    return horizontal, (w.y1 if horizontal else w.x1), out, gaps


def build(plan: Plan, fill: bool = True) -> "ezdxf.document.Drawing":
    """The DXF drawing (R2010, metres) of a plan."""
    doc = ezdxf.new("R2010", setup=True)
    doc.header["$INSUNITS"] = 6
    doc.header["$MEASUREMENT"] = 1
    for name, color in LAYERS.items():
        doc.layers.add(name, color=color)
    msp = doc.modelspace()

    def xy(horizontal: bool, along: float, across: float):
        return (along, across) if horizontal else (across, along)

    for w in plan.walls:
        horizontal, c, pieces, gaps = _pieces(w)
        h = w.t / 2.0
        for a, b in pieces:
            for off in (-h, h):
                msp.add_line(xy(horizontal, a, c + off), xy(horizontal, b, c + off), dxfattribs={"layer": "A-WALL"})
            if fill:
                hatch = msp.add_hatch(color=8, dxfattribs={"layer": "A-WALL-PATT"})
                hatch.paths.add_polyline_path([xy(horizontal, a, c - h), xy(horizontal, b, c - h),
                                               xy(horizontal, b, c + h), xy(horizontal, a, c + h)], is_closed=True)
        for g0, g1, o in gaps:
            width = g1 - g0
            if o.kind == "door":
                hinge = xy(horizontal, g0, c)
                leaf = xy(horizontal, g0, c + width)
                msp.add_line(hinge, leaf, dxfattribs={"layer": "A-DOOR"})
                msp.add_arc(hinge, width, 0.0, 90.0, dxfattribs={"layer": "A-DOOR"})
            elif o.kind == "window":
                for off in (-h, 0.0, h):
                    msp.add_line(xy(horizontal, g0, c + off), xy(horizontal, g1, c + off), dxfattribs={"layer": "A-GLAZ"})
    for lb in plan.labels:
        msp.add_text(lb.text, height=TEXT_HEIGHT, dxfattribs={"layer": "A-ANNO-ROOM", "insert": (lb.x, lb.y)})
    for layer, rects in plan.rects.items():
        for r in rects:
            msp.add_lwpolyline([(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1)], close=True, dxfattribs={"layer": layer})
    return doc


def from_graph(graph: PlanGraph, name: str) -> tuple["ezdxf.document.Drawing", list[str]]:
    """The DXF of a project sheet, and the notes about what could not be drawn (walls off the axes)."""
    plan = plan_from_graph(graph, name)
    return build(plan), list(plan.warnings)


def write(plan: Plan, path: str, fill: bool = True) -> dict:
    """Write a plan as a DXF file; returns the counts of what was drawn."""
    build(plan, fill).saveas(path)
    return {"path": path, "walls": len(plan.walls), "openings": sum(len(w.openings) for w in plan.walls),
            "rooms": len(plan.labels), "zones": sum(len(v) for v in plan.rects.values())}


assert set(ZONE_LAYER.values()) <= set(LAYERS), "every zone layer needs a layer table entry"
