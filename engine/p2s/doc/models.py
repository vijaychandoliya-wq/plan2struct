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


Params = dict[str, float | str]
PARAMS_HELP = ("parameters the user fixed, by name (see the member type in /api/catalog); a parameter that is "
               "not listed, or is 'auto', is sized by the engine")
TYPE_HELP = "member type key from /api/catalog, or 'default' for the project default of the family"


class ColumnSpec(_Model):
    """A column from the foundation to the top of the building."""
    x: float
    y: float
    b: float = Field(gt=0, le=2.0, description="size along X, m (a circle's diameter); the design starts here "
                                               "and may grow it unless params fixes it")
    d: float = Field(gt=0, le=2.0, description="size along Y, m; equal to b for a circle")
    shape: Literal["rect", "circle"] = "rect"
    type: str = Field("default", description=TYPE_HELP)
    params: Params = Field(default_factory=dict, description=PARAMS_HELP)
    locked: bool = Field(False, description="kept as it is when the structure is regenerated")
    note: str = Field("", description="why it is there")


class BeamSpec(_Model):
    """A beam span between two points, along X or along Y."""
    x1: float
    y1: float
    x2: float
    y2: float
    b: float = Field(gt=0, le=1.0, description="width, m; the design starts here and may grow it unless params fixes it")
    D: float = Field(gt=0, le=2.0, description="overall depth, m")
    group: Literal["floor", "plinth"] = Field("floor", description="floor: repeated at every floor and roof level; "
                                                                   "plinth: at the plinth only")
    type: str = Field("default", description=TYPE_HELP)
    params: Params = Field(default_factory=dict, description=PARAMS_HELP)
    locked: bool = Field(False, description="kept as it is when the structure is regenerated")

    @model_validator(mode="after")
    def _length(self):
        if math.hypot(self.x2 - self.x1, self.y2 - self.y1) < 1e-6:
            raise ValueError("beam has zero length")
        return self


class SlabSpec(_Model):
    """A rectangular slab panel, repeated at every floor and roof level."""
    x0: float
    y0: float
    x1: float
    y1: float
    kind: Literal["slab", "stair", "lift", "cantilever"] = Field(
        "slab", description="stair and lift panels are wells: their loads go on the beams around them")
    edge: Literal["N", "S", "E", "W"] | None = Field(
        None, description="cantilever: the side of the building it projects from")
    label: str = Field("", description="the room it covers, for schedules")
    type: str = Field("default", description=TYPE_HELP)
    params: Params = Field(default_factory=dict, description=PARAMS_HELP)
    locked: bool = Field(False, description="kept as it is when the structure is regenerated")

    @model_validator(mode="after")
    def _rect(self):
        if self.x1 <= self.x0 or self.y1 <= self.y0:
            raise ValueError("slab needs x1 > x0 and y1 > y0")
        if self.kind == "cantilever" and self.edge is None:
            raise ValueError("a cantilever slab needs the edge it projects from")
        return self


class FootingSpec(_Model):
    """The foundation under one or more columns."""
    columns: list[str] = Field(min_length=1, description="column ids")
    type: str = Field("default", description=TYPE_HELP)
    params: Params = Field(default_factory=dict, description=PARAMS_HELP)
    locked: bool = Field(False, description="kept as it is when the structure is regenerated")


class StructureDoc(_Model):
    """The structural scheme: what the engine framed, with the user's edits. Ids are the member marks
    (C4, B12, PB3, S2, F4). A column with no footing listed gets the project's default footing."""
    source: Literal["auto", "auto+edits", "manual"] = Field("auto", description="auto: as framed; auto+edits: "
                                                                                "framed, then edited; manual: drawn by hand")
    arch: str = Field("", description="fingerprint of the architecture it was framed from, set by the editor to "
                                      "tell when walls changed since")
    columns: dict[str, ColumnSpec] = Field(default_factory=dict)
    beams: dict[str, BeamSpec] = Field(default_factory=dict)
    slabs: dict[str, SlabSpec] = Field(default_factory=dict)
    footings: dict[str, FootingSpec] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _refs(self):
        seen = {}
        for fid, f in self.footings.items():
            for c in f.columns:
                if c not in self.columns:
                    raise ValueError(f"footing {fid}: unknown column {c!r}")
                if c in seen:
                    raise ValueError(f"column {c} is under two footings, {seen[c]} and {fid}")
                seen[c] = fid
        for group in (self.columns, self.beams, self.slabs, self.footings):
            for mid, m in group.items():
                for k, v in m.params.items():
                    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
                        raise ValueError(f"{mid}.params.{k}: expected a number, a choice or 'auto'")
        return self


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
    structure: StructureDoc | None = Field(None, description="the structural scheme; null: the engine frames it "
                                                             "from the structure sheet at every design run")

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
