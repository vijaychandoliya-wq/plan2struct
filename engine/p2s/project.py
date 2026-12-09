"""Load a project folder: project.json plus one DXF per architectural sheet."""
from __future__ import annotations

import json
from pathlib import Path

from .ingest.dxf_plan import read_plan
from .model import DesignBasis, Level, Project, Rect


def load_project(folder: str | Path) -> Project:
    folder = Path(folder)
    cfg = json.loads((folder / "project.json").read_text())
    basis = DesignBasis()
    for k, v in cfg.get("basis", {}).items():
        if not hasattr(basis, k):
            raise ValueError(f"unknown design basis field: {k}")
        setattr(basis, k, type(getattr(basis, k))(v) if not isinstance(getattr(basis, k), tuple) else tuple(v))

    plans = {name: read_plan(folder / fn, name, units=cfg.get("units")) for name, fn in cfg["sheets"].items()}
    levels = [Level("Foundation", -basis.foundation_depth, "foundation")]
    for lv in sorted(cfg["levels"], key=lambda d: d["z"]):
        levels.append(Level(lv["name"], float(lv["z"]), lv["kind"], lv.get("sheet_above")))
    for lo, hi in zip(levels, levels[1:]):
        lo.storey_height_above = round(hi.z - lo.z, 4)
    roof = levels[-1]
    roof.storey_height_above = float(cfg.get("parapet_height", 1.0))

    plot = None
    for p in plans.values():
        if "A-PLOT" in p.rects:
            plot = p.rects["A-PLOT"][0]
            break
    tank = None
    if cfg.get("tank"):
        t = cfg["tank"]
        tank = {"rect": Rect(*t["rect"]), "load": float(t["load"]), "level": t["level"], "note": t.get("note", "")}
    proj = Project(cfg.get("name", folder.name), basis, levels, plans, plot, tank)
    proj.structure_sheet = cfg.get("structure_sheet") or next(iter(plans))
    return proj
