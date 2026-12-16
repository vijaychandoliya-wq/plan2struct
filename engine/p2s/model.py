"""Canonical building model shared by every stage. Geometry in metres, loads in kN."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Optional


@dataclass
class DesignBasis:
    zone: str = "III"
    soil: int = 2
    importance: float = 1.0
    response_reduction: float = 5.0        # RC special moment frame, IS 1893 Table 9
    frame_type: str = "infilled"           # for the empirical period, IS 1893 cl 7.6.2
    basic_wind_speed: float = 39.0         # m/s, IS 875-3 Annex A
    terrain: int = 2
    force_coefficient: float = 1.2         # IS 875-3 Fig 4, engineer to confirm
    sbc: float = 150.0                     # net safe bearing capacity, kN/m2
    sbc_seismic_increase: float = 0.25     # IS 1893 Table 1, engineer to confirm
    ks: float = 0.0                        # subgrade modulus of a 300 mm plate, kN/m3 (IS 2950 App. B); 0 = derived from the SBC and marked assumed
    soil_kind: str = "granular"            # granular | cohesive: how ks scales with the width of the foundation, and the IS 1904 settlement limits
    soil_springs: bool = False             # analyse the building on springs under the columns (from the footing sizes) instead of fixed bases
    pile_layers: list = field(default_factory=list)   # soil profile for bored piles, top down from the pile cut-off level: {t m, kind granular|cohesive, c kPa, phi deg, gamma kN/m3, N, K, nh, k1}; see design/pile.py
    pile_capacity: float = 0.0             # safe load of a tested pile, kN (IS 2911 Part 4); 0 = the static formula on pile_layers
    fck_beam: float = 25.0
    fck_column: float = 25.0
    fck_slab: float = 25.0
    fck_footing: float = 25.0
    fy: float = 500.0
    exposure: str = "moderate"
    cover_slab: float = 30.0               # mm, IS 456 Table 16 moderate exposure (Table 16A for fire)
    cover_beam: float = 30.0
    cover_column: float = 40.0
    cover_footing: float = 50.0
    floor_finish: float = 1.0              # kN/m2
    terrace_finish: float = 2.0
    sunk_fill: float = 2.5                 # extra dead load in toilets whose drop the user has not set
    sunk_density: float = 19.0             # kN/m3, fill (brick bats, lime concrete) over a slab dropped by a set depth; engineer to confirm
    stair_dead: float = 7.0                # waist slab, steps and finish on plan area
    wall_material: str = "brick"
    open_storey_factor: float = 2.5        # IS 1893 open-storey provision, engineer to confirm
    max_span: float = 5.0                  # column spacing limit along a wall run
    foundation_depth: float = 1.2          # top of footing below plinth, m
    footing_thickness_min: float = 0.30
    min_column: tuple = (0.30, 0.45)
    joint_shear: bool = True               # IS 13920 cl 9 check, and column growth to pass it; False leaves joints unchecked

    def to_dict(self):
        return asdict(self)


@dataclass
class Opening:
    kind: str           # door | window | opening
    start: float        # distance along the wall from its first point, m
    end: float
    sill: float = 0.0
    head: float = 2.1


@dataclass
class Wall:
    x1: float
    y1: float
    x2: float
    y2: float
    t: float
    openings: list[Opening] = field(default_factory=list)

    @property
    def horizontal(self) -> bool:
        return abs(self.y1 - self.y2) < 1e-6

    @property
    def length(self) -> float:
        return abs(self.x2 - self.x1) + abs(self.y2 - self.y1)


@dataclass
class Rect:
    x0: float
    y0: float
    x1: float
    y1: float

    def contains(self, x: float, y: float, tol: float = 0.0) -> bool:
        return self.x0 - tol <= x <= self.x1 + tol and self.y0 - tol <= y <= self.y1 + tol


@dataclass
class Label:
    text: str
    x: float
    y: float


@dataclass
class Plan:
    name: str
    walls: list[Wall] = field(default_factory=list)
    labels: list[Label] = field(default_factory=list)
    rects: dict[str, list[Rect]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


@dataclass
class Level:
    name: str
    z: float
    kind: str                 # foundation | plinth | floor | roof
    sheet_above: Optional[str] = None   # plan whose walls stand on this level
    storey_height_above: float = 0.0


@dataclass
class Column:
    id: str
    x: float
    y: float
    b: float                  # size along global X, m (a circle's diameter)
    d: float                  # size along global Y, m
    reason: str = ""
    shape: str = "rect"       # rect | circle
    fixed: tuple = ()         # sizes the user fixed ("b", "d"): design never changes them
    type: str = ""            # member type key (col.rc.tied | col.rc.helical); "" until the pipeline resolves the default


@dataclass
class Beam:
    id: str
    x1: float
    y1: float
    x2: float
    y2: float
    b: float
    D: float
    group: str                # plinth | floor
    on_wall: bool = True
    note: str = ""
    line: str = ""            # continuous beam line this span belongs to
    overrides: dict = field(default_factory=dict)   # level name -> (b, D) where a level differs
    fixed: tuple = ()         # sizes the user fixed ("b", "D"): design never changes them
    ends: tuple = ("auto", "auto")   # end conditions at (x1, y1) and (x2, y2): auto (rigid joint) | pinned | free
    flange: str = "auto"      # slab acting as a flange in sagging: auto (from the slabs around it) | none | T | L
    role: str = "auto"        # auto (from where it stands) | floor | plinth | tie | spandrel

    def size(self, level: str | None = None) -> tuple[float, float]:
        return self.overrides.get(level, (self.b, self.D))

    @property
    def horizontal(self) -> bool:
        return abs(self.y1 - self.y2) < 1e-6

    @property
    def length(self) -> float:
        return ((self.x2 - self.x1) ** 2 + (self.y2 - self.y1) ** 2) ** 0.5


@dataclass
class Panel:
    id: str
    x0: float
    y0: float
    x1: float
    y1: float
    kind: str                 # slab | stair | lift | cantilever
    occupancy: dict[str, str] = field(default_factory=dict)   # level name -> occupancy tag
    label: str = ""
    support_beam: Optional[str] = None                         # cantilevers only
    edge: Optional[str] = None                                 # cantilever free-edge side
    t: Optional[float] = None                                  # thickness the user fixed, m; else the level's
    sunk: Optional[float] = None                               # m the slab is dropped below the floor; None = not set (toilets: fill load only)
    spanning: str = "auto"                                     # "one_way": spans across its short side whatever the ratio
    flat: str = ""                                             # "plate" | "slab": rests on columns, no beams inside (IS 456 cl 31); set from the type
    drop: Optional[float] = None                               # flat slab: drop panel projection under the soffit, m; None = auto (none unless asked for)
    head: float = 0.0                                          # flat slab: column head size at the soffit, m (0 = none)
    rib: Optional[dict] = None                                 # ribbed or waffle slab (IS 456 cl 30): kind, bw, s, df, block, head in mm; see design/ribs.py

    @property
    def lx(self) -> float:
        return min(self.x1 - self.x0, self.y1 - self.y0)

    @property
    def ly(self) -> float:
        return max(self.x1 - self.x0, self.y1 - self.y0)


@dataclass
class Scheme:
    columns: list[Column]
    beams: list[Beam]
    panels: list[Panel]
    grids_x: list[tuple[str, float]]
    grids_y: list[tuple[str, float]]
    notes: list[dict] = field(default_factory=list)   # {"severity","code","message","where"}
    footings: dict = field(default_factory=dict)      # column id -> {"id": mark, "spec": mark, "type": type key or "default",
    #                                                    "columns": the spec's columns, "group": one footing under all of them,
    #                                                    "fixed": {Bx, By (m), D (mm), strap_b (m), strap_D (mm)}}
    footing_auto: bool = True                          # the engine may combine or strap footings whose type is "default" (family default "auto")


@dataclass
class Project:
    name: str
    basis: DesignBasis
    levels: list[Level]
    plans: dict[str, Plan]
    plot: Optional[Rect] = None
    tank: Optional[dict] = None      # {"rect": Rect, "load": kN/m2, "level": name}
    structure_sheet: str = ""        # sheet whose walls set out the column and beam grid

    def level(self, name: str) -> Level:
        return next(lv for lv in self.levels if lv.name == name)
