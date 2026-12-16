"""A DXF drawn under the plan editor: its line work flattened to polylines in metres, its text, and,
when its layers follow the plan convention (A-WALL, A-DOOR, ...), the walls read as a plan graph
that can be put on a sheet and edited."""
from __future__ import annotations

import io
import tempfile
from collections import Counter
from pathlib import Path

from ezdxf import path as ezpath
from ezdxf import recover
from ezdxf.disassemble import recursive_decompose

from .doc import graph_from_plan
from .ingest import ifc_plan
from .ingest.dxf_plan import UNIT_SCALE, _unit_scale, read_plan

MAX_POINTS = 400_000
MAX_TEXTS = 3_000
CHORD = 0.01            # arcs and curves become chords at most 10 mm off
SKIP = {"TEXT", "MTEXT", "ATTRIB", "ATTDEF", "HATCH", "MPOLYGON", "POINT", "IMAGE", "WIPEOUT", "VIEWPORT", "INSERT"}

UNIT_NAME = {v: k for k, v in UNIT_SCALE.items()}


def _r(v: float) -> float:
    return round(v, 3)


def dxf_underlay(data: bytes, name: str, units: str | None = None) -> dict:
    if units is not None and units not in UNIT_SCALE:
        raise ValueError(f"drawing units must be one of {', '.join(UNIT_SCALE)}, not {units!r}")
    try:
        doc, auditor = recover.read(io.BytesIO(data))
    except Exception as exc:  # ezdxf raises its own DXFStructureError and plain errors for junk
        raise ValueError(f"not a readable DXF: {exc}") from exc
    s = UNIT_SCALE[units] if units else _unit_scale(doc)
    chord = CHORD / s

    paths, texts, layers = [], [], Counter()
    n_pts = 0
    x0 = y0 = float("inf")
    x1 = y1 = float("-inf")
    for e in recursive_decompose(doc.modelspace()):
        t = e.dxftype()
        layer = e.dxf.get("layer", "0")
        if t in ("TEXT", "MTEXT"):
            if len(texts) >= MAX_TEXTS:
                continue
            txt = (e.plain_text() if t == "MTEXT" else e.dxf.get("text", "")).strip()
            if not txt:
                continue
            at = e.dxf.insert
            h = e.dxf.get("char_height" if t == "MTEXT" else "height", 2.5)
            rot = e.get_rotation() if t == "MTEXT" else e.dxf.get("rotation", 0.0)
            texts.append({"at": [_r(at.x * s), _r(at.y * s)], "h": _r(h * s), "rot": round(rot, 2), "text": txt[:80], "layer": layer})
            continue
        if t in SKIP:
            continue
        try:
            p = ezpath.make_path(e)
        except (TypeError, ValueError):
            continue
        for sub in p.sub_paths() if p.has_sub_paths else [p]:
            pts = [(_r(v.x * s), _r(v.y * s)) for v in sub.flattening(chord)]
            if len(pts) < 2:
                continue
            n_pts += len(pts)
            if n_pts > MAX_POINTS:
                raise ValueError(f"the drawing has more than {MAX_POINTS:,} points of line work; "
                                 "purge or freeze what is not the plan and try again")
            closed = sub.is_closed or pts[0] == pts[-1]
            if closed and pts[0] == pts[-1]:
                pts.pop()
            for x, y in pts:
                x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x), max(y1, y)
            paths.append({"layer": layer, "pts": [list(q) for q in pts], "closed": closed})
            layers[layer] += 1

    if not paths:
        raise ValueError("the drawing's model space has no lines to show")

    # the walls, if the layers follow the plan convention
    graph, info = None, None
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "sheet.dxf"
        f.write_bytes(data)
        try:
            plan = read_plan(f, name=name, units=units)
        except (ValueError, KeyError, OSError):
            plan = None
    if plan is not None and plan.walls:
        g = graph_from_plan(plan).model_dump(mode="json", by_alias=True)
        graph = g
        info = {"walls": len(g["walls"]), "openings": len(g["openings"]), "rooms": len(g["rooms"]), "warnings": plan.warnings[:10]}

    return {
        "name": name,
        "units": UNIT_NAME.get(s, f"{s} m"),
        "paths": paths,
        "texts": texts,
        "layers": dict(layers.most_common()),
        "bounds": [[x0, y0], [x1, y1]],
        "points": n_pts,
        "repairs": len(auditor.fixes) if auditor else 0,
        "graph": graph,
        "graph_info": info,
    }


def ifc_underlay(data: bytes, name: str, storey: str | None = None) -> dict:
    """An architect's IFC as an underlay, the shape `dxf_underlay` gives: one storey's walls, openings, rooms and zones
    as line work to trace over, and as a plan graph to put on a sheet. `storey` picks it by name (default: the one with
    the most walls); `storeys` lists them all."""
    ifc_plan.require()
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "model.ifc"
        f.write_bytes(data)
        plans = ifc_plan.read(f)
    if not plans.storeys:
        raise ValueError("the IFC has no walls or rooms that Stambh3D can read (IfcWall, IfcSpace)")
    sp = plans.pick(storey)
    paths, layers = [], Counter()
    x0 = y0 = float("inf")
    x1 = y1 = float("-inf")
    for layer, pts, closed in sp.shapes:
        paths.append({"layer": layer, "pts": [list(p) for p in pts], "closed": closed})
        layers[layer] += 1
        for x, y in pts:
            x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x), max(y1, y)
    if not paths:
        raise ValueError(f"storey {sp.name!r} has nothing to show")
    graph, info = None, None
    if sp.plan.walls:
        g = graph_from_plan(sp.plan).model_dump(mode="json", by_alias=True)
        graph = g
        info = {"walls": len(g["walls"]), "openings": len(g["openings"]), "rooms": len(g["rooms"]), "warnings": plans.warnings[:10]}
    return {
        "name": name,
        "source": "ifc",
        "units": "m",
        "paths": paths,
        "texts": sp.texts[:MAX_TEXTS],
        "layers": dict(layers.most_common()),
        "bounds": [[x0, y0], [x1, y1]],
        "points": sum(len(p["pts"]) for p in paths),
        "repairs": 0,
        "graph": graph,
        "graph_info": info,
        "storey": sp.name,
        "storeys": [{"name": s.name, "elevation": round(s.elevation, 3), "walls": len(s.plan.walls),
                     "openings": sum(len(w.openings) for w in s.plan.walls), "rooms": len(s.plan.labels)} for s in plans.storeys.values()],
        "rotation": plans.rotation,
        "ignored": plans.ignored,
    }
