"""Member types: every footing, column, beam and slab type the product knows, designed or not.

A type is data. The viewer builds its pickers and forms from `catalog()` (served at /api/catalog);
the pipeline finds each family's design function here; schedules, drawings and the report will read
the same entries as the types arrive. Status says how far a type has got:

    designed  the engine sizes it and checks it against the code
    checked   the engine checks a size the user gives, but does not size it
    flagged   selectable and drawn, its loads are carried, and it is reported "not designed"
    planned   the engine cannot design it yet (see `phase`)

`phase` names the phase of docs/plan-member-types-and-plan-editor.md in which a type moves to its
target status. Any type can be given to a member in the structure editor and is drawn; a design run
carries a member whose type is not designed as the designed type of its family, and reports it as
not designed. Project defaults take designed types only.

`rules` name compatibility rules (RULES), checked by the editor as the user picks and again by the
engine (p2s.frame.check).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from importlib import import_module

FAMILIES = ("footing", "column", "beam", "slab")
STATUSES = ("designed", "checked", "flagged", "planned")
CATALOG_SCHEMA = "plan2struct/catalog@1"


@dataclass(frozen=True)
class Param:
    name: str
    label: str
    unit: str
    default: float | str | None = "auto"     # "auto": the engine sizes it
    min: float | None = None
    max: float | None = None
    choices: tuple = ()
    help: str = ""
    clause: str = ""
    status: str = "designed"                 # a param of a designed type may itself still be planned
    phase: str = ""


@dataclass(frozen=True)
class MemberType:
    key: str
    family: str
    label: str
    group: str
    status: str = "planned"
    target: str = "designed"                 # status this type is planned to reach
    phase: str = ""
    params: tuple[Param, ...] = ()
    shapes: tuple[str, ...] = ()
    codes: tuple[str, ...] = ()
    analysis: str = "frame"                  # frame | releases | springs | plate | none
    designer: str = ""                       # "module:function", designs every member of the family
    summary: str = ""
    rules: tuple[str, ...] = ()              # keys of RULES

    def designer_fn(self):
        if not self.designer:
            raise ValueError(f"{self.key} has no designer yet (status {self.status})")
        mod, fn = self.designer.split(":")
        return getattr(import_module(mod), fn)

    def to_json(self) -> dict:
        d = asdict(self)
        d.pop("designer")
        return d


@dataclass(frozen=True)
class Shape:
    key: str
    label: str
    families: tuple[str, ...]
    status: str = "planned"
    phase: str = ""


RULES = {
    "one_column": {"text": "An isolated footing stands under one column", "clause": ""},
    "two_or_more_columns": {"text": "A combined footing needs two or more columns", "clause": ""},
    "two_columns": {"text": "A strap footing joins exactly two columns", "clause": ""},
    "all_columns": {"text": "A raft takes every column of the building", "clause": ""},
    "pile_data": {"text": "Piles need the soil profile (basis pile_layers) or a tested capacity per pile (basis pile_capacity)", "clause": "IS 2911"},
    "circle": {"text": "Helical ties need a circular column", "clause": "IS 456 cl 39.4"},
    "no_beams_inside": {"text": "A flat slab rests on columns: no beams on its edges inside the building", "clause": "IS 456 cl 31"},
}

# slab types that only make sense where the structure has no interior beams: set per panel, never as the project default
NOT_A_DEFAULT = {"slab.flat_plate": "a flat slab needs a structure without interior beams, so give it to the slab panels in the "
                                    "structure editor; every panel of the project cannot be one",
                 "slab.flat_slab": "a flat slab needs a structure without interior beams, so give it to the slab panels in the "
                                   "structure editor; every panel of the project cannot be one",
                 "slab.waffle_flat": "a waffle flat slab needs a structure without interior beams, so give it to the slab panels in "
                                     "the structure editor; every panel of the project cannot be one"}


MULTI_COLUMN_RULES = ("two_or_more_columns", "two_columns", "all_columns")   # a type with one of these needs a group


def _p(name, label, unit, **kw) -> Param:
    return Param(name, label, unit, **kw)


_PAD = (
    _p("Bx", "Width along X", "m", min=0.6, max=3.0, help="plan size from the safe bearing capacity", clause="IS 456 cl 34.1"),
    _p("By", "Width along Y", "m", min=0.6, max=3.0),
    _p("D", "Depth", "mm", min=300, help="from one-way shear, punching and bending", clause="IS 456 cl 34.2"),
)
_COMBINED = (
    _p("Bx", "Length along X", "m", min=0.6, max=15.0, help="length of the footing along X; sized from the load resultant when auto", clause="IS 456 cl 34.1"),
    _p("By", "Width along Y", "m", min=0.6, max=4.0, help="width of the footing along Y"),
    _p("D", "Depth", "mm", min=300, help="from one-way shear, punching and bending", clause="IS 456 cl 34.2"),
)
_TRAP = (
    _p("D", "Depth", "mm", min=300, help="from one-way shear, punching and bending", clause="IS 456 cl 34.2"),
)
_STRAP = (
    _p("D", "Depth of the pads", "mm", min=300, help="from one-way shear, punching and bending", clause="IS 456 cl 34.2"),
    _p("strap_b", "Strap width", "m", min=0.3, max=1.5, help="width of the strap beam; at least the column width"),
    _p("strap_D", "Strap depth", "mm", min=300, max=2000, help="about span / 10; the strap is a beam and does not bear on the soil", clause="IS 456 cl 22-26"),
)
_STRIP = (
    _p("B", "Width", "m", min=0.6, max=4.0, help="width of the strip across the column line; grown from the load until the soil pressure of the beam on springs is within the SBC",
       clause="IS 456 cl 34.1, IS 2950 cl 5"),
    _p("D", "Depth", "mm", min=300, max=2000, help="from the beam's shear, flexure and punching, with the forces of the beam on springs (they change with the depth)",
       clause="IS 456 cl 34.2, 40"),
    _p("proj", "Projection beyond the end columns", "m", min=0.15, max=3.0, help="how far the strip runs past the faces of its outer columns", clause="IS 456 cl 34.1.2"),
)
_PILE = (
    _p("pile", "Pile type", "-", default="bored", choices=("bored",), help="bored cast in-situ (IS 2911 Part 1 Sec 2); driven and under-reamed piles are planned"),
    _p("Dp", "Pile diameter", "mm", min=300, max=1200, help="auto: the cheapest of 400 to 1200 mm that carries the load", clause="IS 2911 6.6"),
    _p("L", "Pile length", "m", min=3.0, max=45.0, help="below the cap; auto: from the soil profile, 6 to 40 m. Needed when the capacity is a load-test value",
       clause="IS 2911 Annex B"),
    _p("n", "Number of piles", "-", min=2, max=6, help="auto: 2 to 6, the fewest that pass", clause="IS 2911 6.7"),
    _p("D", "Cap depth", "mm", min=375, help="from shear, punching and bending; at least 300 mm above the pile tops", clause="IS 456 cl 34.1.2, 34.2"),
)
_RAFT = (
    _p("D", "Thickness", "mm", min=300, max=2000, help="from punching, one-way shear and bending; the engine grows it in 50 mm steps up to 1.5 m",
       clause="IS 456 cl 31.6, 40, 34.2"),
    _p("method", "Method", "-", default="auto", choices=("auto", "rigid", "flexible"),
       help="rigid (conventional strips) or flexible (plate on Winkler springs, Wood-Armer); auto takes the plate when the column spacing "
            "is over 1.75 / lambda", clause="IS 2950 cl 5.1, 5.2, App. C"),
    _p("proj", "Projection beyond the columns", "m", min=0.15, max=3.0,
       help="how far the raft edge stands out from the outer column faces on the side nearer the load resultant (the other side is "
            "extended so the raft is centred on the resultant); grown from 0.3 m until the soil bears, within the plot",
       clause="IS 2950 cl 5.1"),
)
_SLAB_T = (_p("t", "Thickness", "mm", min=100, max=300, help="one thickness per floor level", clause="IS 456 cl 23.2.1"),)
_FLAT_T = (_p("t", "Thickness", "mm", min=125, max=450,
              help="one thickness per floor level, from span/depth (the longer span, times 0.9 without drops) and from punching shear; "
                   "125 mm at least", clause="IS 456 cl 31.2.1, 31.6"),)
_FLAT_SLAB = _FLAT_T + (
    _p("drop", "Drop panel", "mm", min=0, max=300,
       help="how far the drop panel stands below the slab's soffit; its plan is a third of the span each way, centred on the column "
            "(half that outward at an edge). auto = none until punching or the span/depth check needs one; 0 = none",
       clause="IS 456 cl 31.2.2, 31.7.2"),
    _p("head", "Column head", "mm", min=0, max=2500,
       help="side of the square column head at the soffit, flared at 45 degrees; only the part inside a 90 degree cone counts "
            "(cl 31.2.3). auto or 0 = none; a size under the column's own is ignored",
       clause="IS 456 cl 31.2.3"),
)
_RIB = (
    _p("t", "Overall depth", "mm", min=150, max=600,
       help="one depth per floor level, topping included; the engine grows it in 25 mm steps until span/depth, bending and shear pass "
            "and the rib stays within 4 x its width (cl 30.5)", clause="IS 456 cl 30.4, 30.5"),
    _p("bw", "Rib width", "mm", min=65, max=400, help="at least 65 mm. auto = 150 mm", clause="IS 456 cl 30.5"),
    _p("s", "Rib spacing", "mm", min=300, max=1500, help="centre to centre, at most 1.5 m. auto = 600 mm (one-way) or 900 mm (waffle, both ways)",
       clause="IS 456 cl 30.5"),
    _p("Df", "Topping", "mm", min=50, max=150, help="thickness of the slab over the ribs: at least 50 mm and a tenth of the clear rib spacing. "
       "auto = 60 mm (one-way) or 75 mm (waffle)", clause="IS 456 cl 26.5.2.1, 30.5"),
)
_RIBBED = _RIB + (
    _p("block", "Filler blocks", "kN/m3", min=0, max=25,
       help="unit weight of permanent hollow blocks between the ribs (clay about 8, concrete about 12); 0 or auto = removable forms, "
            "no blocks. Blocks must crush at 14 N/mm2 or more on the net section (cl 30.6)", clause="IS 456 cl 30.6"),
)
_WAFFLE_FLAT = _RIB + (
    _p("head", "Solid head", "mm", min=0, max=4000,
       help="side of the square solid (no pockets) head round each column. auto = the smallest that passes punching shear at the "
            "head's edge, where only the ribs carry the shear", clause="IS 456 cl 31.6, 30.1"),
)
_SLAB_PANEL = _SLAB_T + (
    _p("sunk", "Sunk depth", "mm", min=0, max=600,
       help="how far the slab is dropped below the floor (a toilet, a shower tray); the drop is filled up to floor level, "
            "so the fill is dead load. auto = no drop, except toilets, which carry the basis's sunk fill load as before; "
            "0 = flush. A drop breaks the continuity of the slab and of its flange at the beams around it, and the beams "
            "must be deep enough to hold the slab's soffit above their own",
       clause="IS 456 cl 26.2, 22.2"),)

TYPES: tuple[MemberType, ...] = (
    # ------------------------------------------------------------------ footings
    MemberType("fdn.isolated.pad", "footing", "Isolated pad", "Isolated", status="designed", params=_PAD,
               codes=("IS 456:2000 cl 34",), designer="p2s.design.footings:design_footings",
               summary="One flat pad under one column; fixed base at the top of the footing", rules=("one_column",)),
    MemberType("fdn.isolated.sloped", "footing", "Isolated, sloped", "Isolated", phase="D",
               codes=("IS 456:2000 cl 34.1.1, 34.1.2",), summary="Pad with sloped top; edge at least 150 mm", rules=("one_column",)),
    MemberType("fdn.isolated.stepped", "footing", "Isolated, stepped", "Isolated", phase="D",
               codes=("IS 456:2000 cl 34.1.1",), summary="Pad in two or three steps", rules=("one_column",)),
    MemberType("fdn.combined.rect", "footing", "Combined, rectangular", "Combined", status="designed", phase="D",
               params=_COMBINED, codes=("IS 456:2000 cl 34, 31.6, 40", "IS 2950 (Part 1):1981 Annex C"), designer="p2s.design.footings:design_footings",
               summary="One rigid footing under two or more columns in a line, centred on the load resultant so the soil pressure is uniform",
               rules=("two_or_more_columns",)),
    MemberType("fdn.combined.trapezoidal", "footing", "Combined, trapezoidal", "Combined", status="designed", phase="D",
               params=_TRAP, codes=("IS 456:2000 cl 34, 31.6, 40", "IS 2950 (Part 1):1981 Annex C"), designer="p2s.design.footings:design_footings",
               summary="Combined footing narrower at the lighter column, so its centroid is on the load resultant when a rectangle would cross the plot line",
               rules=("two_or_more_columns",)),
    MemberType("fdn.strap", "footing", "Strap (cantilever)", "Combined", status="designed", phase="D",
               params=_STRAP, codes=("IS 456:2000 cl 34, cl 22-26, cl 40",), designer="p2s.design.footings:design_footings",
               summary="Two pads joined by a strap beam, for a column on the plot line: the strap carries the eccentricity to the interior column",
               rules=("two_columns",)),
    MemberType("fdn.strip.wall", "footing", "Strip under a wall", "Strip", phase="D",
               codes=("IS 456:2000 cl 34.2.3.2", "IS 1904:1986 cl 7.2"), summary="Continuous strip under a load-bearing wall"),
    MemberType("fdn.strip.column", "footing", "Strip under a column line", "Strip", status="designed", phase="G", analysis="springs",
               params=_STRIP, codes=("IS 456:2000 cl 34, 31.6, 40", "IS 2950 (Part 1):1981 App. B, C", "IS 1904:1986 Table 1"),
               designer="p2s.design.footings:design_footings",
               summary="Continuous footing under a line of columns, analysed as a beam on Winkler springs (soil pressure peaks under the columns, "
                       "no tension in the soil); settlement against IS 1904. The engine picks it for three or more overlapping footings in a line",
               rules=("two_or_more_columns",)),
    MemberType("fdn.raft.flat", "footing", "Raft, flat plate", "Raft", status="designed", phase="G", analysis="springs",
               params=_RAFT, codes=("IS 2950 (Part 1):1981 cl 5.1.1, App. B, C", "IS 1904:1986 Table 1", "IS 456:2000 cl 31.6, 34, 40"),
               designer="p2s.design.footings:design_footings",
               summary="Slab under the columns by the rigid (conventional) method: linear soil pressure, strips between the column lines, "
                       "settlement against IS 1904. A flexible raft (plate on springs) is not designed yet", rules=("all_columns",)),
    MemberType("fdn.raft.beam_slab", "footing", "Raft, beam and slab", "Raft", phase="G", analysis="springs",
               codes=("IS 2950 (Part 1):1981",), summary="Raft stiffened with beams on the column lines", rules=("all_columns",)),
    MemberType("fdn.pile.cap", "footing", "Piles and pile cap", "Deep", status="designed", phase="G", analysis="springs",
               params=_PILE, codes=("IS 2911 (Part 1/Sec 2):2010 Annex B, C, 6.5 to 6.12", "IS 456:2000 cl 34, 31.6"),
               designer="p2s.design.footings:design_footings",
               summary="Two to six bored cast in-situ piles under one column with a rigid cap: capacity from the soil profile by the static formula "
                       "(or a load test), lateral load by Annex C, pile steel, and the cap by IS 456 cl 34 with a truss-model tie check. "
                       "Never chosen by the engine; needs the pile data of the design basis",
               rules=("pile_data", "one_column")),
    # ------------------------------------------------------------------ columns
    MemberType("col.rc.tied", "column", "RC, tied", "Reinforced concrete", status="designed", shapes=("rect", "circle"),
               params=(_p("b", "Size along X (diameter of a circle)", "m", min=0.23, max=0.90,
                          help="a rectangle grows to 0.75 m, a circle to 0.90 m, when the design needs it"),
                       _p("d", "Size along Y (rectangle only)", "m", min=0.23, max=0.75)),
               codes=("IS 456:2000 cl 25, 26.5.3, 39", "IS 13920:2016 cl 7"), designer="p2s.design.columns:design_columns",
               summary="RC column with lateral ties, rectangular or circular (circular hoops); biaxial check, slenderness, confinement"),
    MemberType("col.rc.helical", "column", "RC, helical (spiral)", "Reinforced concrete", status="designed", shapes=("circle",),
               params=(_p("b", "Diameter", "m", min=0.23, max=0.90,
                          help="the design grows it in 25 mm steps up to 0.90 m when the strength needs it"),),
               codes=("IS 456:2000 cl 39.4, 26.5.3.2(d)", "IS 13920:2016 cl 7.6"), designer="p2s.design.columns:design_columns",
               summary="Circular column with a helix of constant pitch; 1.05 x strength when the helix is heavy enough (cl 39.4)",
               rules=("circle",)),
    MemberType("col.steel", "column", "Steel", "Steel and composite", target="checked", phase="I",
               codes=("IS 800:2007 cl 7, 9.3",), summary="IS 808 rolled section"),
    MemberType("col.composite", "column", "Composite", "Steel and composite", phase="I",
               codes=("IS 11384:2022",), summary="Encased section or concrete-filled tube"),
    MemberType("col.precast", "column", "Precast RC", "Precast and prestressed", target="flagged", phase="I", analysis="releases",
               codes=("IS 15916:2010",), summary="Pinned ends by default; handling and erection cases"),
    MemberType("col.prestressed", "column", "Prestressed", "Precast and prestressed", target="flagged",
               codes=("IS 1343:2012",), summary="Rare in buildings; specialist design"),
    MemberType("col.masonry", "column", "Masonry", "Masonry and timber", phase="I", analysis="releases",
               codes=("IS 1905",), summary="Brick or block pier, gravity only"),
    MemberType("col.timber", "column", "Timber", "Masonry and timber", phase="I", analysis="releases",
               codes=("IS 883",), summary="Pin-ended timber post"),
    # ------------------------------------------------------------------ beams
    MemberType("beam.rc", "beam", "RC", "Reinforced concrete", status="designed", shapes=("rect",),
               params=(_p("b", "Width", "m", min=0.2, max=0.40), _p("D", "Depth", "m", min=0.3, max=0.75),
                       _p("end_a", "Start end", "-", default="auto", choices=("auto", "pinned", "free"),
                          help="auto = rigid frame joint; pinned = no moment into the support (simply supported "
                               "end); free = cantilever tip", clause="IS 456 cl 22.2, 23.2.1"),
                       _p("end_b", "Far end", "-", default="auto", choices=("auto", "pinned", "free"),
                          help="auto = rigid frame joint; pinned = no moment into the support (simply supported "
                               "end); free = cantilever tip", clause="IS 456 cl 22.2, 23.2.1"),
                       _p("flange", "Flange action", "-", default="auto", choices=("auto", "none", "T", "L"),
                          help="auto = T where slab is on both sides, L on one side, none where there is no slab; "
                               "the flange acts in sagging only", clause="IS 456 cl 23.1.2, Annex G-2.2"),
                       _p("role", "Role", "-", default="auto", choices=("auto", "floor", "plinth", "tie", "spandrel"),
                          help="auto = plinth on the plinth level, spandrel where the beam edges the floor plate "
                               "or carries a balcony, floor otherwise; tie = no slab flange; lintels over openings "
                               "are designed from the walls, not drawn", clause="IS 456 cl 41, 23.1.2")),
               codes=("IS 456:2000 cl 22-26, 40, 41", "IS 13920:2016 cl 6"), designer="p2s.design.beams:design_beams",
               summary="Rectangular RC frame beam; flexure, shear, torsion, capacity-design shear"),
    MemberType("beam.steel", "beam", "Steel", "Steel and composite", target="checked", phase="I", analysis="releases",
               codes=("IS 800:2007 cl 8, 9.2",), summary="I/H, channel or box section"),
    MemberType("beam.psc", "beam", "Post-tensioned", "Precast and prestressed", phase="I",
               codes=("IS 1343:2012",), summary="Tendon profile, staged analysis"),
    MemberType("beam.composite", "beam", "Composite", "Steel and composite", phase="I",
               codes=("IS 11384:2022",), summary="Steel beam acting with the slab"),
    MemberType("beam.timber", "beam", "Timber", "Masonry and timber", phase="I", analysis="releases",
               codes=("IS 883",), summary="Simply supported timber beam"),
    # ------------------------------------------------------------------ slabs
    MemberType("slab.auto", "slab", "RC, one- or two-way", "Beam-supported", status="designed", params=_SLAB_PANEL,
               codes=("IS 456:2000 cl 24, Annex D",), designer="p2s.design.slabs:design_slabs",
               summary="Two-way by Annex D when ly/lx <= 2, otherwise one-way; one-way panels side by side are designed as a "
                       "continuous strip with live-load patterns"),
    MemberType("slab.cantilever", "slab", "RC cantilever", "Beam-supported", status="designed", params=_SLAB_T,
               codes=("IS 456:2000 cl 23.2.1",), designer="p2s.design.slabs:design_slabs",
               summary="Balcony or projection, balanced by the back-span"),
    MemberType("slab.one_way", "slab", "RC, one-way (forced)", "Beam-supported", status="designed", params=_SLAB_PANEL,
               codes=("IS 456:2000 cl 22.4, 24.2",), designer="p2s.design.slabs:design_slabs",
               summary="Spans across its short side whatever the ratio (a corridor, a slab on two beams); panels side by side "
                       "are continuous, with live-load patterns"),
    MemberType("slab.two_way", "slab", "RC, two-way (forced)", "Beam-supported", phase="F",
               codes=("IS 456:2000 Annex D",), summary="Annex D with edge conditions set by the user"),
    MemberType("slab.flat_plate", "slab", "Flat plate", "Column-supported", status="designed", params=_FLAT_T,
               codes=("IS 456:2000 cl 31",), designer="p2s.design.slabs:design_slabs",
               summary="Uniform slab on columns, no beams inside: direct design method with column and middle strips, punching "
                       "shear with moment transfer; shear reinforcement up to 1.5 times the concrete's strength",
               rules=("no_beams_inside",)),
    MemberType("slab.flat_slab", "slab", "Flat slab (drops, column heads)", "Column-supported", status="designed", params=_FLAT_SLAB,
               codes=("IS 456:2000 cl 31",), designer="p2s.design.slabs:design_slabs",
               summary="As a flat plate, with drop panels and column heads that thicken the slab and widen the punching section "
                       "at the columns (the equivalent frame method is not built: outside the direct design limits it is flagged)",
               rules=("no_beams_inside",)),
    MemberType("slab.ribbed", "slab", "Ribbed (one-way joist)", "Ribbed", status="designed", params=_RIBBED,
               codes=("IS 456:2000 cl 30",), designer="p2s.design.slabs:design_slabs",
               summary="T-ribs under a topping, spanning the short side between beams or walls; the slab is analysed as the solid slab "
                       "it replaces and each rib takes its spacing's share; solid band over a support where the ribs alone cannot "
                       "carry the hogging moment"),
    MemberType("slab.waffle", "slab", "Waffle (grid on beams)", "Ribbed", status="designed", params=_RIB,
               codes=("IS 456:2000 cl 30, Annex D",), designer="p2s.design.slabs:design_slabs",
               summary="Ribs both ways on a square grid, beams on every edge; moments from Annex D as for the solid panel, each rib "
                       "taking its spacing's share"),
    MemberType("slab.waffle_flat", "slab", "Waffle flat slab (solid heads)", "Column-supported", status="designed", params=_WAFFLE_FLAT,
               codes=("IS 456:2000 cl 31.1, 31.4, 31.6, 30",), designer="p2s.design.slabs:design_slabs",
               summary="Ribs both ways on columns, no beams inside, solid heads round the columns: direct design method for the "
                       "moments, ribs for the steel, punching shear at the solid head's edge where only the ribs carry the shear",
               rules=("no_beams_inside",)),
    MemberType("slab.voided", "slab", "Voided (bubble deck)", "Lightweight and precast", target="checked", phase="I",
               codes=("IS 456:2000 cl 30.1",), summary="Needs the void former's vendor data"),
    MemberType("slab.hollow_core", "slab", "Hollow-core planks", "Lightweight and precast", target="checked", phase="I",
               codes=("IS 15916:2010",), summary="From vendor capacity tables"),
    MemberType("slab.precast", "slab", "Precast", "Lightweight and precast", target="checked", phase="I",
               codes=("IS 15916:2010",), summary="Precast units with topping"),
    MemberType("slab.composite_deck", "slab", "Composite deck", "Lightweight and precast", phase="I",
               codes=("IS 11384:2022",), summary="Steel deck with concrete topping"),
    MemberType("slab.pt", "slab", "Post-tensioned", "Lightweight and precast", phase="I",
               codes=("IS 1343:2012",), summary="Load balancing with tendons"),
)

SHAPES: tuple[Shape, ...] = (
    Shape("rect", "Rectangle", ("column", "beam"), status="designed"),
    Shape("circle", "Circle", ("column",), phase="E"),
    Shape("L", "L-shape", ("column",), phase="E"),
    Shape("T", "T-shape", ("column",), phase="E"),
    Shape("flanged", "T or L flanged beam", ("beam",), phase="F"),
    Shape("steel", "Rolled steel section", ("column", "beam"), phase="I"),
)

REGISTRY: dict[str, MemberType] = {t.key: t for t in TYPES}

# what a project gets when it says nothing: "auto" lets the engine choose, with a reason
DEFAULTS = {"footing": "auto", "column": "col.rc.tied", "beam": "beam.rc", "slab": "auto"}


def catalog() -> dict:
    return {"schema": CATALOG_SCHEMA, "families": list(FAMILIES), "statuses": list(STATUSES),
            "defaults": dict(DEFAULTS), "rules": RULES,
            "types": [t.to_json() for t in TYPES],
            "shapes": [asdict(s) for s in SHAPES]}


def check_defaults(defaults: dict) -> dict:
    """Project defaults: family -> type key or "auto". Unknown families or types, a type from another
    family, or a type that is not designed yet, are errors."""
    out = dict(DEFAULTS)
    for family, key in defaults.items():
        if family not in FAMILIES:
            raise ValueError(f"defaults: unknown member family {family!r}; expected one of {', '.join(FAMILIES)}")
        if key != "auto":
            t = REGISTRY.get(key)
            if t is None:
                raise ValueError(f"defaults.{family}: unknown type {key!r}")
            if t.family != family:
                raise ValueError(f"defaults.{family}: {key} is a {t.family} type")
            if t.status != "designed":
                when = f" (phase {t.phase})" if t.phase else ""
                raise ValueError(f"defaults.{family}: {key} is {t.status}, not designed yet{when}; "
                                 "only designed types can be used")
            if key in NOT_A_DEFAULT:
                raise ValueError(f"defaults.{family}: {key}: {NOT_A_DEFAULT[key]}")
            multi = [RULES[r]["text"] for r in t.rules if r in MULTI_COLUMN_RULES]
            if multi:
                raise ValueError(f"defaults.{family}: {key} stands under two or more columns ({multi[0].lower()}), so it cannot be "
                                 "a default for every member; leave the default on auto or the isolated pad and give "
                                 "those columns this type in the structure editor")
        out[family] = key
    return out
