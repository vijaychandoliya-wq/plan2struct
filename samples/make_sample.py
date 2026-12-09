"""Generate a sample G+4 residential architectural drawing set (stilt + 4 floors, two 2BHK
flats per floor, central stair and lift) as DXF files drawn the way architects draw:
double-line walls broken at openings, door swings, window glazing lines, room names.

Run:  .venv/bin/python samples/make_sample.py
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import ezdxf

OUT = Path(__file__).parent / "g4-residential"
MM = 1000.0

# Wall centre-lines in metres: (x1, y1, x2, y2, thickness, [(kind, centre_along, width)])
# Building 16.0 m (x) by 12.0 m (y). Left flat x 0-6.5, core x 6.5-9.5, right flat x 9.5-16.
TYPICAL_WALLS = [
    # external walls
    (0, 0, 16, 0, 0.23, [("window", 1.75, 1.8), ("window", 5.0, 1.5), ("door", 8.0, 1.2),
                          ("window", 11.0, 1.5), ("window", 14.25, 1.8)]),
    (0, 12, 16, 12, 0.23, [("window", 1.75, 1.5), ("window", 5.0, 0.6), ("window", 11.0, 0.6),
                            ("window", 14.25, 1.5)]),
    (0, 0, 0, 12, 0.23, [("window", 6.25, 1.2), ("window", 10.0, 1.2)]),
    (16, 0, 16, 12, 0.23, [("window", 6.25, 1.2), ("window", 10.0, 1.2)]),
    # core walls (lobby, stair, lift) full depth
    (6.5, 0, 6.5, 12, 0.23, [("door", 2.5, 1.0)]),
    (9.5, 0, 9.5, 12, 0.23, [("door", 2.5, 1.0)]),
    (6.5, 4.5, 9.5, 4.5, 0.23, [("opening", 8.0, 1.5)]),
    (6.5, 10.0, 9.5, 10.0, 0.23, []),
    # left flat
    (0, 4.5, 6.5, 4.5, 0.23, [("door", 1.75, 0.9), ("door", 5.0, 0.9)]),
    (3.5, 4.5, 3.5, 12, 0.23, [("door", 8.75, 0.75)]),
    (0, 8.0, 6.5, 8.0, 0.23, [("door", 2.75, 0.9), ("door", 4.25, 0.75)]),
    (3.5, 10.0, 6.5, 10.0, 0.115, [("door", 5.0, 0.75)]),
    # right flat (mirror)
    (9.5, 4.5, 16, 4.5, 0.23, [("door", 11.0, 0.9), ("door", 14.25, 0.9)]),
    (12.5, 4.5, 12.5, 12, 0.23, [("door", 8.75, 0.75)]),
    (9.5, 8.0, 16, 8.0, 0.23, [("door", 11.75, 0.75), ("door", 13.25, 0.9)]),
    (9.5, 10.0, 12.5, 10.0, 0.115, [("door", 11.0, 0.75)]),
]
TYPICAL_ROOMS = [
    ("LIVING / DINING", 3.25, 2.25), ("BEDROOM 1", 1.75, 6.25), ("KITCHEN", 5.0, 6.25),
    ("BEDROOM 2", 1.75, 10.0), ("TOILET", 5.0, 9.0), ("BATH", 5.0, 11.0),
    ("LIVING / DINING", 12.75, 2.25), ("BEDROOM 1", 14.25, 6.25), ("KITCHEN", 11.0, 6.25),
    ("BEDROOM 2", 14.25, 10.0), ("TOILET", 11.0, 9.0), ("BATH", 11.0, 11.0),
    ("LOBBY", 8.0, 2.25), ("STAIR", 8.0, 7.25), ("LIFT", 8.0, 11.0),
]
TYPICAL_RECTS = {
    "A-BALC": [(0.4, -1.2, 6.1, 0.0), (9.9, -1.2, 15.6, 0.0)],
    "A-STAIR": [(6.5, 4.5, 9.5, 10.0)],
    "A-LIFT": [(6.5, 10.0, 9.5, 12.0)],
}

STILT_WALLS = [
    (6.5, 4.5, 6.5, 12, 0.23, [("door", 7.0, 1.0)]),
    (9.5, 4.5, 9.5, 12, 0.23, []),
    (6.5, 4.5, 9.5, 4.5, 0.23, [("opening", 8.0, 1.5)]),
    (6.5, 10.0, 9.5, 10.0, 0.23, []),
    (6.5, 12, 9.5, 12, 0.23, []),
]
STILT_ROOMS = [("STILT PARKING", 3.25, 6.0), ("STILT PARKING", 12.75, 6.0),
               ("STAIR", 8.0, 7.25), ("LIFT", 8.0, 11.0), ("ENTRANCE", 8.0, 2.25)]
STILT_RECTS = {
    "A-PARK": [(0.25, 0.25, 3.25, 5.25), (3.75, 0.25, 6.25, 5.25), (9.75, 0.25, 12.25, 5.25),
               (12.75, 0.25, 15.75, 5.25), (0.25, 6.75, 3.25, 11.75), (12.75, 6.75, 15.75, 11.75)],
    "A-DRIVE": [(0.25, 5.4, 6.25, 6.6), (9.75, 5.4, 15.75, 6.6)],
    "A-STAIR": [(6.5, 4.5, 9.5, 10.0)],
    "A-LIFT": [(6.5, 10.0, 9.5, 12.0)],
}

TERRACE_WALLS = [  # 1.0 m parapets (115) on the perimeter, stair cabin walls
    (0, 0, 16, 0, 0.115, []), (0, 12, 16, 12, 0.115, []), (0, 0, 0, 12, 0.115, []),
    (16, 0, 16, 12, 0.115, []),
]
TERRACE_ROOMS = [("TERRACE", 3.25, 6.0), ("TERRACE", 12.75, 6.0), ("STAIR", 8.0, 7.25),
                 ("LIFT MACHINE", 8.0, 11.0), ("TERRACE", 8.0, 2.25)]
TERRACE_RECTS = {"A-STAIR": [(6.5, 4.5, 9.5, 10.0)], "A-LIFT": [(6.5, 10.0, 9.5, 12.0)]}


def _layers(doc):
    for name, color in [("A-WALL", 7), ("A-DOOR", 3), ("A-GLAZ", 4), ("A-ANNO-ROOM", 2),
                        ("A-BALC", 6), ("A-STAIR", 1), ("A-LIFT", 1), ("A-PARK", 8),
                        ("A-DRIVE", 8), ("A-PLOT", 9)]:
        doc.layers.add(name, color=color)


def _draw_wall(msp, w):
    x1, y1, x2, y2, t, openings = w
    horiz = abs(y1 - y2) < 1e-9
    a0, a1 = (min(x1, x2), max(x1, x2)) if horiz else (min(y1, y2), max(y1, y2))
    c = y1 if horiz else x1
    gaps = sorted((oc - ow / 2, oc + ow / 2, k) for k, oc, ow in openings)
    # face lines run t/2 past each end so they meet the crossing wall's faces
    pieces, s = [], a0 - t / 2
    for g0, g1, _ in gaps:
        pieces.append((s, g0))
        s = g1
    pieces.append((s, a1 + t / 2))
    for off in (-t / 2, t / 2):
        for p0, p1 in pieces:
            if horiz:
                msp.add_line((p0 * MM, (c + off) * MM), (p1 * MM, (c + off) * MM), dxfattribs={"layer": "A-WALL"})
            else:
                msp.add_line(((c + off) * MM, p0 * MM), ((c + off) * MM, p1 * MM), dxfattribs={"layer": "A-WALL"})
    for g0, g1, kind in gaps:
        if kind == "door":
            w = g1 - g0
            if horiz:
                hinge = (g0 * MM, (c + t / 2) * MM)
                msp.add_line(hinge, (g0 * MM, (c + t / 2 + w) * MM), dxfattribs={"layer": "A-DOOR"})
                msp.add_arc(hinge, w * MM, 0, 90, dxfattribs={"layer": "A-DOOR"})
            else:
                hinge = ((c + t / 2) * MM, g0 * MM)
                msp.add_line(hinge, ((c + t / 2 + w) * MM, g0 * MM), dxfattribs={"layer": "A-DOOR"})
                msp.add_arc(hinge, w * MM, 0, 90, dxfattribs={"layer": "A-DOOR"})
        elif kind == "window":
            for off in (-t / 6, 0, t / 6):
                if horiz:
                    msp.add_line((g0 * MM, (c + off) * MM), (g1 * MM, (c + off) * MM), dxfattribs={"layer": "A-GLAZ"})
                else:
                    msp.add_line(((c + off) * MM, g0 * MM), ((c + off) * MM, g1 * MM), dxfattribs={"layer": "A-GLAZ"})


def _rect(msp, layer, r):
    x0, y0, x1, y1 = (v * MM for v in r)
    msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs={"layer": layer})


def write_sheet(path: Path, walls, rooms, rects):
    doc = ezdxf.new("R2018", setup=True)
    doc.units = ezdxf.units.MM
    _layers(doc)
    msp = doc.modelspace()
    for w in walls:
        _draw_wall(msp, w)
    for text, x, y in rooms:
        msp.add_text(text, height=200, dxfattribs={"layer": "A-ANNO-ROOM"}).set_placement(
            (x * MM, y * MM), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
    for layer, rs in rects.items():
        for r in rs:
            _rect(msp, layer, r)
    _rect(msp, "A-PLOT", (-1.5, -3.0, 17.5, 13.0))
    doc.saveas(path)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    write_sheet(OUT / "stilt.dxf", STILT_WALLS, STILT_ROOMS, STILT_RECTS)
    write_sheet(OUT / "typical.dxf", TYPICAL_WALLS, TYPICAL_ROOMS, TYPICAL_RECTS)
    write_sheet(OUT / "terrace.dxf", TERRACE_WALLS, TERRACE_ROOMS, TERRACE_RECTS)
    project = {
        "name": "Sample G+4 residential, two 2BHK flats per floor",
        "sheets": {"stilt": "stilt.dxf", "typical": "typical.dxf", "terrace": "terrace.dxf"},
        "levels": [
            {"name": "Plinth", "z": 0.0, "kind": "plinth", "sheet_above": "stilt"},
            {"name": "First", "z": 3.0, "kind": "floor", "sheet_above": "typical"},
            {"name": "Second", "z": 6.0, "kind": "floor", "sheet_above": "typical"},
            {"name": "Third", "z": 9.0, "kind": "floor", "sheet_above": "typical"},
            {"name": "Fourth", "z": 12.0, "kind": "floor", "sheet_above": "typical"},
            {"name": "Terrace", "z": 15.0, "kind": "roof", "sheet_above": "terrace"},
        ],
        "structure_sheet": "typical",
        "parapet_height": 1.0,
        "tank": {"rect": [6.5, 0.0, 9.5, 4.5], "load": 7.5, "level": "Terrace",
                 "note": "two 5,000 L tanks on raised plinths over the lobby"},
        "basis": {"zone": "III", "soil": 2, "importance": 1.0, "basic_wind_speed": 39.0,
                  "terrain": 2, "sbc": 200.0, "fck_column": 25.0, "fck_beam": 25.0,
                  "fck_slab": 25.0, "fck_footing": 25.0, "fy": 500.0},
    }
    (OUT / "project.json").write_text(json.dumps(project, indent=2))
    print("wrote", OUT)


if __name__ == "__main__":
    main()
