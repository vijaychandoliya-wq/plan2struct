"""The project document, schema plan2struct/project@2.

One JSON document holds a whole project: the design basis, the levels, and one wall graph
(`PlanGraph`) per architectural sheet. The DXF reader and the plan editor both produce it, and the
engine reads only it. Lengths are metres. Ids are stable strings, so edits, undo and diffs can name
what they touch.

A field is added here only in the phase whose engine code uses it, so nothing in the document is
silently ignored. The plan editor (phase B) adds wall justification, door swing and room occupancy;
the structure editor (phase C) fills in `structure`.
"""
from __future__ import annotations

import math
from dataclasses import fields
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..model import DesignBasis
from ..types import DEFAULTS, check_defaults

SCHEMA = "plan2struct/project@2"
Point = tuple[float, float]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PlanNode(_Model):
    """A wall end or junction."""
    x: float
    y: float


class WallSpec(_Model):
    """A wall between two nodes, on its centre-line. A wall may end on the middle of another wall
    (a tee); it is not split there."""
    a: str = Field(description="node id at the start")
    b: str = Field(description="node id at the end")
    t: float = Field(gt=0, le=1.0, description="thickness, m")


class OpeningSpec(_Model):
    """A door, window or plain opening in a wall, measured from the wall's node a."""
    wall: str
    kind: Literal["door", "window", "opening"]
    start: float = Field(ge=0, description="distance from node a to the near jamb, m")
    end: float = Field(description="distance from node a to the far jamb, m")
    sill: float = Field(0.0, ge=0, description="m above floor")
    head: float = Field(2.1, gt=0, description="m above floor")

    @model_validator(mode="after")
    def _order(self):
        if self.end <= self.start:
            raise ValueError(f"opening ends ({self.end:g} m) before it starts ({self.start:g} m)")
        if self.head <= self.sill:
            raise ValueError(f"opening head ({self.head:g} m) is not above its sill ({self.sill:g} m)")
        return self


class RoomSpec(_Model):
    """A room name. The engine picks the imposed load from it (bedroom, kitchen, toilet, ...). The room's
    outline is the closed area around `seed`."""
    seed: Point
    name: str = Field(min_length=1)


ZoneKind = Literal["balcony", "stair", "lift", "parking", "drive", "plot"]


class ZoneSpec(_Model):
    """An area with a structural meaning. The engine reads it as its bounding rectangle for now."""
    kind: ZoneKind
    poly: list[Point] = Field(min_length=3)


class PlanGraph(_Model):
    """One architectural sheet as a wall graph."""
    nodes: dict[str, PlanNode] = Field(default_factory=dict)
    walls: dict[str, WallSpec] = Field(default_factory=dict)
    openings: dict[str, OpeningSpec] = Field(default_factory=dict)
    rooms: dict[str, RoomSpec] = Field(default_factory=dict)
    zones: dict[str, ZoneSpec] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list, description="reader warnings, e.g. from a DXF import")

    def wall_length(self, wid: str) -> float:
        w = self.walls[wid]
        a, b = self.nodes[w.a], self.nodes[w.b]
        return math.hypot(b.x - a.x, b.y - a.y)

    @model_validator(mode="after")
    def _refs(self):
        for wid, w in self.walls.items():
            for end in (w.a, w.b):
                if end not in self.nodes:
                    raise ValueError(f"wall {wid}: unknown node {end!r}")
            if self.wall_length(wid) < 1e-6:
                raise ValueError(f"wall {wid} has zero length")
        for oid, o in self.openings.items():
            if o.wall not in self.walls:
                raise ValueError(f"opening {oid}: unknown wall {o.wall!r}")
        return self

    def problems(self) -> list[str]:
        """Things to fix that do not stop a design run. Drawings read from DXF can have them, and the
        engine copes as it always has; the editor shows them as badges."""
        out = []
        for oid, o in self.openings.items():
            length = self.wall_length(o.wall)
            if o.end > length + 1e-3:
                out.append(f"opening {oid} ends {o.end:g} m along wall {o.wall}, which is {length:.3f} m long")
        return out


class LevelSpec(_Model):
    """A structural level. The foundation level below the plinth is added by the engine
    (basis.foundation_depth)."""
    name: str = Field(min_length=1)
    z: float = Field(description="m; the plinth is usually 0")
    kind: Literal["plinth", "floor", "roof"]
    sheet: str | None = Field(None, description="the sheet whose walls stand on this level")


class TankSpec(_Model):
    rect: tuple[float, float, float, float] = Field(description="x0, y0, x1, y1, m")
    load: float = Field(ge=0, description="kN/m2")
    level: str
    note: str = ""


class SiteSpec(_Model):
    plot: list[Point] | None = Field(None, min_length=3, description="plot boundary; default: a sheet's plot zone")


def make_basis(overrides: dict) -> DesignBasis:
    """DesignBasis with the project's overrides, each converted to the field's type."""
    basis = DesignBasis()
    for k, v in overrides.items():
        if not hasattr(basis, k):
            raise ValueError(f"unknown design basis field: {k}")
        cur = getattr(basis, k)
        setattr(basis, k, tuple(v) if isinstance(cur, tuple) else type(cur)(v))
    return basis


BASIS_FIELDS = tuple(f.name for f in fields(DesignBasis))


class ProjectDoc(_Model):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_: Literal["plan2struct/project@2"] = Field(SCHEMA, alias="schema")
    id: str | None = None
    name: str = Field(min_length=1)
    revision: int = Field(0, ge=0)
    units: Literal["m"] = "m"
    basis: dict[str, Any] = Field(default_factory=dict, description=f"overrides of the design basis: {', '.join(BASIS_FIELDS)}")
    defaults: dict[str, str] = Field(default_factory=lambda: dict(DEFAULTS),
                                     description="member type per family, or 'auto'; see /api/catalog")
    site: SiteSpec = Field(default_factory=SiteSpec)
    levels: list[LevelSpec] = Field(min_length=2)
    sheets: dict[str, PlanGraph] = Field(min_length=1)
    structure_sheet: str | None = Field(None, description="sheet whose walls set out the columns; default: the first")
    parapet_height: float = Field(1.0, ge=0)
    tank: TankSpec | None = None
    structure: None = Field(None, description="the edited structural scheme; null = generate it (editing arrives in phase C)")

    @model_validator(mode="after")
    def _consistent(self):
        make_basis(self.basis)
        self.defaults = check_defaults(self.defaults)
        names = [lv.name for lv in self.levels]
        if len(set(names)) != len(names):
            raise ValueError("level names must be unique")
        if "Foundation" in names:
            raise ValueError("'Foundation' is added by the engine below the plinth; do not list it")
        zs = [lv.z for lv in self.levels]
        if len(set(zs)) != len(zs):
            raise ValueError("two levels have the same z")
        if not any(lv.kind == "plinth" for lv in self.levels):
            raise ValueError("the levels need a plinth level")
        for lv in self.levels:
            if lv.sheet is not None and lv.sheet not in self.sheets:
                raise ValueError(f"level {lv.name}: unknown sheet {lv.sheet!r}")
        if self.structure_sheet is not None and self.structure_sheet not in self.sheets:
            raise ValueError(f"structure_sheet: unknown sheet {self.structure_sheet!r}")
        if self.tank is not None and self.tank.level not in names:
            raise ValueError(f"tank: unknown level {self.tank.level!r}")
        return self

    def to_json(self) -> dict:
        return self.model_dump(mode="json", by_alias=True)
