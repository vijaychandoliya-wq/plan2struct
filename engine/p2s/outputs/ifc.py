"""IFC export (phase H1): the structural model as an IFC4 (or IFC4X3) building, written with IfcOpenShell.

The input is a results document (`plan2struct/results@2`, what `outputs.results_json.build` makes or `results.json` holds), so
a finished design can be exported without running it again. Everything the viewer draws from `geometry3d` is written as a
swept solid, in metres, under the usual spatial tree; the design (status, utilisation, bars, checks) rides along as
properties. See docs/plan-member-types-and-plan-editor.md section 9.4 for the mapping.

    IfcProject > IfcSite > IfcBuilding > IfcBuildingStorey (the foundation level at its negative elevation)
    IfcGrid                         the structural grid lines
    IfcColumn, one per column per storey (rectangle or circle profile, with an IfcColumnType and a material profile set)
    IfcBeam                         BEAM, SPANDREL or USERDEFINED PLINTH_BEAM, one per beam per level
    IfcSlab                         FLOOR or ROOF; ribs, solid heads and drop panels are part of the body; BASESLAB for a raft
    IfcFooting, IfcPile             PAD_FOOTING, STRIP_FOOTING, FOOTING_BEAM (a strap), PILE_CAP; IfcPile BORED

GlobalIds are derived from the member marks, so exporting the same design twice gives the same ids and a changed design
updates the elements it already had. IfcOpenShell is an optional dependency (`pip install ifcopenshell`); the engine runs
without it and `write_all` then leaves the IFC file out.

Not exported yet: reinforcement (the bar schedule is a table, not bar geometry), the structural analysis model, lintels,
walls and openings."""
from __future__ import annotations

import hashlib
import math
import os
import uuid

try:                                                           # optional: the rest of the engine does not need it
    import ifcopenshell
    import ifcopenshell.api.aggregate
    import ifcopenshell.api.context
    import ifcopenshell.api.grid
    import ifcopenshell.api.material
    import ifcopenshell.api.project
    import ifcopenshell.api.pset
    import ifcopenshell.api.root
    import ifcopenshell.api.spatial
    import ifcopenshell.api.type
    import ifcopenshell.api.unit
    import ifcopenshell.guid
    AVAILABLE = True
except ImportError:                                            # pragma: no cover - exercised only where it is not installed
    AVAILABLE = False

SCHEMAS = ("IFC4", "IFC4X3")
NAMESPACE = uuid.UUID("5ed2a7a0-3c2e-4a8e-9a55-0b1f5a1a7c11")  # fixed, so the same mark gives the same GlobalId every time
APP = "Stambh3D"


def require():
    if not AVAILABLE:
        raise RuntimeError("IFC export needs IfcOpenShell: pip install ifcopenshell")


# ------------------------------------------------------------------------------------------------ small helpers
def _guid(key: str) -> str:
    return ifcopenshell.guid.compress(uuid.uuid5(NAMESPACE, key).hex)


def _centroid(poly) -> tuple[float, float]:
    return (sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly))


def _bbox(poly):
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def _unit(x: float, y: float) -> tuple[float, float]:
    n = math.hypot(x, y) or 1.0
    return x / n, y / n


class _Model:
    """The IFC file being written: contexts, the spatial tree and the helpers that make placements and solids."""

    def __init__(self, res: dict, schema: str):
        if schema not in SCHEMAS:
            raise ValueError(f"schema must be one of {', '.join(SCHEMAS)}")
        require()
        self.res, self.schema = res, schema
        self.f = ifcopenshell.api.project.create_file(version=schema)
        self.created = 0
        self.storeys: dict[str, object] = {}
        self.elevation: dict[str, float] = {}
        self.types: dict[tuple, object] = {}
        self.materials: dict[str, object] = {}
        self.profile_sets: dict[tuple, object] = {}

        proj = res["project"]
        self.project = self.new("IfcProject", "project", name=proj.get("name") or "Project")
        self.project.Description = res.get("status") or None
        ifcopenshell.api.unit.assign_unit(self.f, length={"is_metric": True, "raw": "METERS"})
        self.model_ctx = ifcopenshell.api.context.add_context(self.f, context_type="Model")
        self.body = ifcopenshell.api.context.add_context(
            self.f, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW", parent=self.model_ctx)
        self.axis = ifcopenshell.api.context.add_context(
            self.f, context_type="Model", context_identifier="Axis", target_view="GRAPH_VIEW", parent=self.model_ctx)

        self.origin = self.placement(None, (0.0, 0.0, 0.0))
        self.site = self.new("IfcSite", "site", name="Site")
        self.site.ObjectPlacement = self.origin
        self.building = self.new("IfcBuilding", "building", name=proj.get("name") or "Building")
        self.building.ObjectPlacement = self.placement(self.origin, (0.0, 0.0, 0.0))
        ifcopenshell.api.aggregate.assign_object(self.f, products=[self.site], relating_object=self.project)
        ifcopenshell.api.aggregate.assign_object(self.f, products=[self.building], relating_object=self.site)
        levels = proj.get("levels", [])
        for lv in levels:
            st = self.new("IfcBuildingStorey", f"storey:{lv['name']}", name=lv["name"])
            st.Elevation = float(lv["z"])
            st.ObjectPlacement = self.placement(self.building.ObjectPlacement, (0.0, 0.0, float(lv["z"])))
            ifcopenshell.api.aggregate.assign_object(self.f, products=[st], relating_object=self.building)
            self.storeys[lv["name"]] = st
            self.elevation[lv["name"]] = float(lv["z"])
        self.foundation = next((lv["name"] for lv in levels if lv.get("kind") == "foundation"), None) or (
            levels[0]["name"] if levels else None)
        self.basis_psets()

    # ------------------------------------------------------------------ entities and properties
    def new(self, ifc_class: str, key: str, predefined: str | None = None, name: str | None = None):
        e = ifcopenshell.api.root.create_entity(self.f, ifc_class=ifc_class, predefined_type=predefined, name=name)
        if hasattr(e, "GlobalId"):
            e.GlobalId = _guid(key)
        self.created += 1
        return e

    def props(self, element, pset: str, values: dict):
        values = {k: v for k, v in values.items() if v is not None and v != ""}
        if not values:
            return
        ps = ifcopenshell.api.pset.add_pset(self.f, product=element, name=pset)
        ifcopenshell.api.pset.edit_pset(self.f, pset=ps, properties=values)

    def ident(self, s):
        return self.f.createIfcIdentifier(str(s))

    def length(self, v: float):
        return self.f.createIfcLengthMeasure(float(v))

    def basis_psets(self):
        b = self.res["project"].get("basis") or {}
        self.props(self.project, f"{APP}_DesignBasis", {
            "SeismicZone": str(b.get("zone")) if b.get("zone") is not None else None,
            "SoilType": b.get("soil"), "ImportanceFactor": b.get("importance"),
            "ResponseReduction": b.get("response_reduction"), "FrameType": b.get("frame_type"),
            "SafeBearingCapacity_kNpm2": b.get("sbc"), "fck_beam": b.get("fck_beam"), "fck_column": b.get("fck_column"),
            "fck_slab": b.get("fck_slab"), "fck_footing": b.get("fck_footing"), "fy": b.get("fy"),
            "Exposure": b.get("exposure"),
            "Codes": "IS 456:2000, IS 13920:2016, IS 1893 (Part 1):2016, IS 875, IS 2950, IS 2911",
            "Status": self.res.get("status"),
        })

    def material(self, fck: float | None, fy: float | None = None):
        grade = f"M{fck:g}" if fck else "M25"
        if grade not in self.materials:
            m = ifcopenshell.api.material.add_material(self.f, name=f"Concrete {grade}", category="concrete")
            self.props(m, "Pset_MaterialConcrete", {"CompressiveStrength": self.f.createIfcPressureMeasure(float(fck or 25) * 1e6)})
            self.materials[grade] = m
        return self.materials[grade]

    def concrete_psets(self, element, fck: float | None, cover_mm: float | None = None):
        basis = self.res["project"].get("basis") or {}
        self.props(element, "Pset_ConcreteElementGeneral", {
            "StrengthClass": self.f.createIfcLabel(f"M{(fck or basis.get('fck_beam') or 25):g}"),
            "ReinforcementStrengthClass": self.f.createIfcLabel(f"Fe{basis.get('fy', 500):g}"),
            "ConcreteCover": self.length(cover_mm / 1000.0) if cover_mm else None,
        })

    # ------------------------------------------------------------------ geometry
    def pt(self, *c):
        return self.f.createIfcCartesianPoint([float(v) for v in c])

    def dr(self, *c):
        return self.f.createIfcDirection([float(v) for v in c])

    def placement(self, rel, loc, axis=None, ref=None):
        a2p = self.f.createIfcAxis2Placement3D(self.pt(*loc), self.dr(*axis) if axis else None, self.dr(*ref) if ref else None)
        return self.f.createIfcLocalPlacement(rel, a2p)

    def storey_placement(self, level: str, x: float, y: float, z: float, axis=None, ref=None):
        """A placement under a storey; x and y are plan coordinates, z is absolute."""
        return self.placement(self.storeys[level].ObjectPlacement, (x, y, z - self.elevation[level]), axis, ref)

    def profile(self, kind: str, name: str | None = None, **d):
        o = self.f.createIfcAxis2Placement2D(self.pt(0.0, 0.0))
        if kind == "rect":
            return self.f.createIfcRectangleProfileDef("AREA", name, o, float(d["x"]), float(d["y"]))
        if kind == "circle":
            return self.f.createIfcCircleProfileDef("AREA", name, o, float(d["r"]))
        pts = [self.pt(x, y) for x, y in d["pts"]]
        return self.f.createIfcArbitraryClosedProfileDef("AREA", name, self.f.createIfcPolyline(pts + [pts[0]]))

    def solid(self, profile, depth: float, at=(0.0, 0.0, 0.0)):
        pos = self.f.createIfcAxis2Placement3D(self.pt(*at), None, None)
        return self.f.createIfcExtrudedAreaSolid(profile, pos, self.dr(0.0, 0.0, 1.0), float(depth))

    def shape(self, solids):
        rep = self.f.createIfcShapeRepresentation(self.body, "Body", "SweptSolid", solids)
        return self.f.createIfcProductDefinitionShape(None, None, [rep])

    def with_axis(self, shape, length: float):
        """Add the Axis representation (a line along the member's local Z) to a body shape."""
        line = self.f.createIfcPolyline([self.pt(0.0, 0.0, 0.0), self.pt(0.0, 0.0, length)])
        shape.Representations = list(shape.Representations) + [
            self.f.createIfcShapeRepresentation(self.axis, "Axis", "Curve3D", [line])]
        return shape

    def put(self, element, level: str, placement, shape, material=None):
        element.ObjectPlacement = placement
        element.Representation = shape
        ifcopenshell.api.spatial.assign_container(self.f, products=[element], relating_structure=self.storeys[level])
        if material is not None:
            ifcopenshell.api.material.assign_material(self.f, products=[element], type="IfcMaterial", material=material)

    def typed(self, key: tuple, ifc_class: str, predefined: str, name: str, profile_kind: str | None, material, object_type=None, **prof):
        """One IfcColumnType or IfcBeamType per distinct section, carrying its material profile set."""
        if key not in self.types:
            t = self.new(ifc_class, "type:" + "|".join(map(str, key)), predefined, name)
            if object_type:
                t.ElementType = object_type
            if profile_kind:
                ps = ifcopenshell.api.material.add_material_set(self.f, name=name, set_type="IfcMaterialProfileSet")
                ifcopenshell.api.material.add_profile(self.f, profile_set=ps, material=material,
                                                      profile=self.profile(profile_kind, name, **prof))
                ifcopenshell.api.material.assign_material(self.f, products=[t], type="IfcMaterialProfileSet", material=ps)
            self.types[key] = t
        return self.types[key]

    def assign_type(self, element, t):
        ifcopenshell.api.type.assign_type(self.f, related_objects=[element], relating_type=t, should_map_representations=False)


# ------------------------------------------------------------------------------------------------ the design as properties
def _design(r: dict, **extra) -> dict:
    """The status and the reinforcement of a result record, as plain strings and numbers for the property set."""
    out = {"Status": r.get("status"), "Utilisation": r.get("util"), "TypeKey": r.get("type"), "TypeLabel": r.get("type_label"),
           "TypeChosenBy": r.get("type_source")}
    out.update(extra)
    return {k: v for k, v in out.items() if v is not None}


def _failing(r: dict) -> str | None:
    bad = [c.get("text", "") for c in (r.get("checks") or []) if isinstance(c, dict) and not c.get("ok", True) and not c.get("warn")]
    return "; ".join(bad[:6]) if bad else None


# ------------------------------------------------------------------------------------------------ members
def _grid(m: _Model):
    g = m.res.get("grids") or {}
    xs, ys = g.get("x") or [], g.get("y") or []
    if not xs or not ys:
        return
    x0, x1 = min(v for _, v in xs) - 1.0, max(v for _, v in xs) + 1.0
    y0, y1 = min(v for _, v in ys) - 1.0, max(v for _, v in ys) + 1.0
    grid = m.new("IfcGrid", "grid", name="Structural grid")
    grid.ObjectPlacement = m.placement(m.building.ObjectPlacement, (0.0, 0.0, 0.0))
    for tag, x in xs:                                           # lines of constant x run along Y
        ax = ifcopenshell.api.grid.create_grid_axis(m.f, grid=grid, axis_tag=str(tag), uvw_axes="UAxes")
        ifcopenshell.api.grid.create_axis_curve(m.f, p1=(float(x), y0, 0.0), p2=(float(x), y1, 0.0), grid_axis=ax)
    for tag, y in ys:
        ax = ifcopenshell.api.grid.create_grid_axis(m.f, grid=grid, axis_tag=str(tag), uvw_axes="VAxes")
        ifcopenshell.api.grid.create_axis_curve(m.f, p1=(x0, float(y), 0.0), p2=(x1, float(y), 0.0), grid_axis=ax)
    ifcopenshell.api.spatial.assign_container(m.f, products=[grid], relating_structure=m.building)


def _columns(m: _Model):
    basis = m.res["project"].get("basis") or {}
    for c in m.res.get("columns", []):
        circle = (c.get("shape") or {}).get("kind") == "circle"
        for st in (c.get("geometry3d") or {}).get("storeys", []):
            level = st["level"]
            if level not in m.storeys:
                continue
            poly = st["profile"]
            cx, cy = _centroid(poly)
            h = st["z1"] - st["z0"]
            x0, y0, x1, y1 = _bbox(poly)
            mat = m.material(basis.get("fck_column"))
            if circle:
                kind, dims = "circle", {"r": (x1 - x0) / 2.0}
                tkey = ("column", "circle", round(x1 - x0, 4))
                tname = f"Column {round((x1 - x0) * 1000):d} dia"
            elif len(poly) == 4:
                kind, dims = "rect", {"x": x1 - x0, "y": y1 - y0}
                tkey = ("column", "rect", round(x1 - x0, 4), round(y1 - y0, 4))
                tname = f"Column {round((x1 - x0) * 1000):d}x{round((y1 - y0) * 1000):d}"
            else:
                kind, dims = "poly", {"pts": [(x - cx, y - cy) for x, y in poly]}
                tkey = ("column", "poly", c["id"], level)
                tname = f"Column {c['id']} section"
            e = m.new("IfcColumn", f"column:{c['id']}:{level}", "COLUMN", c["id"])
            e.Tag = c["id"]
            e.Description = f"{level} to the level above"
            shape = m.with_axis(m.shape([m.solid(m.profile(kind, tname, **dims), h)]), h)
            m.put(e, level, m.storey_placement(level, cx, cy, st["z0"]), shape, None)
            m.assign_type(e, m.typed(tkey, "IfcColumnType", "COLUMN", tname, kind, mat, **dims))
            ifcopenshell.api.material.assign_material(m.f, products=[e], type="IfcMaterialProfileSetUsage",
                                                      material=m.types[tkey].HasAssociations[0].RelatingMaterial)
            row = next((s for s in c.get("storeys", []) if s.get("level") == level), {})
            m.props(e, "Pset_ColumnCommon", {"Reference": m.ident(c["id"]), "LoadBearing": True})
            m.concrete_psets(e, basis.get("fck_column"), basis.get("cover_column"))
            m.props(e, f"{APP}_Design", _design(
                {**c, **row}, Mark=c["id"], Section_mm=f"{row.get('b', '')} x {row.get('d', '')}".strip(" x"),
                MainBars=row.get("main"), Ties=row.get("ties"), Governing=str(row.get("governing") or "") or None,
                FailingChecks=_failing(row)))


def _beams(m: _Model):
    basis = m.res["project"].get("basis") or {}
    for b in m.res.get("beams", []):
        g = b.get("geometry3d") or {}
        (x1, y1), (x2, y2) = g["path"][0], g["path"][-1]
        L = math.hypot(x2 - x1, y2 - y1)
        if L < 1e-6:
            continue
        ux, uy = (x2 - x1) / L, (y2 - y1) / L
        cl = b.get("classification") or {}
        role = cl.get("role") or b.get("group")
        pre, otype = ("SPANDREL", None) if role == "spandrel" else ("USERDEFINED", "PLINTH_BEAM") if role == "plinth" else ("BEAM", None)
        for lv in g.get("levels", []):
            level = lv["level"]
            if level not in m.storeys:
                continue
            width, depth = lv["b"], lv["D"]
            mat = m.material(basis.get("fck_beam"))
            tname = f"Beam {round(width * 1000):d}x{round(depth * 1000):d}"
            e = m.new("IfcBeam", f"beam:{b['id']}:{level}", pre, b["id"])
            if otype:
                e.ObjectType = otype
            e.Tag = b["id"]
            prof = m.profile("rect", tname, x=width, y=depth)
            shape = m.with_axis(m.shape([m.solid(prof, L)]), L)
            place = m.storey_placement(level, x1, y1, lv["z_top"] - depth / 2.0, axis=(ux, uy, 0.0), ref=(-uy, ux, 0.0))
            m.put(e, level, place, shape, None)
            tkey = ("beam", pre, otype, round(width, 4), round(depth, 4))
            m.assign_type(e, m.typed(tkey, "IfcBeamType", pre, tname, "rect", mat, otype, x=width, y=depth))
            ifcopenshell.api.material.assign_material(m.f, products=[e], type="IfcMaterialProfileSetUsage",
                                                      material=m.types[tkey].HasAssociations[0].RelatingMaterial)
            row = {**b, **next((r for r in b.get("levels", []) if r.get("level") == level), {})}
            m.props(e, "Pset_BeamCommon", {"Reference": m.ident(b["id"]), "LoadBearing": True, "Span": m.length(L)})
            m.concrete_psets(e, basis.get("fck_beam"), basis.get("cover_beam"))
            m.props(e, f"{APP}_Design", _design(
                row, Mark=b["id"], Role=role, Continuity=cl.get("continuity"), Section_mm=f"{width * 1000:g} x {depth * 1000:g}",
                SectionUtilisation=row.get("section_util"), BottomBars=row.get("bottom"), TopBarsContinuous=row.get("top_cont"),
                TopBarsLeft=row.get("top_L"), TopBarsRight=row.get("top_R"), StirrupsEnd=row.get("stir_end"),
                StirrupsMid=row.get("stir_mid"), FailingChecks=_failing(row)))


def _slab_body(m: _Model, s: dict, drops: list) -> tuple[list, float, float, float]:
    """The solids of a slab panel and its local origin: topping and ribs, or one plate, plus solid heads and drop panels."""
    g = s["geometry3d"]
    poly, t = g["poly"], g["t"]
    x0, y0, x1, y1 = _bbox(poly)
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    rel = [(x - cx, y - cy) for x, y in poly]
    rib = g.get("rib")
    solids = []
    if not rib:
        solids.append(m.solid(m.profile("poly", f"{s['id']} plate", pts=rel), t))
    else:
        df, bw, sp = rib["df"], rib["bw"], rib["s"]
        w, h = x1 - x0, y1 - y0
        depth = t - df
        solids.append(m.solid(m.profile("poly", f"{s['id']} topping", pts=rel), df, at=(0.0, 0.0, depth)))
        for a in (a for a in ("X", "Y") if rib["along"] in (a, "both")):
            across = h if a == "X" else w                       # ribs along X are spaced across Y, and the other way
            n = max(1, round(across / sp))
            for i in range(n + 1):
                off = -across / 2.0 + bw / 2.0 + (across - bw) * i / n      # the edge ribs sit inside the panel edge
                if a == "X":
                    solids.append(m.solid(m.profile("rect", "rib", x=w, y=bw), depth, at=(0.0, off, 0.0)))
                else:
                    solids.append(m.solid(m.profile("rect", "rib", x=bw, y=h), depth, at=(off, 0.0, 0.0)))
        if rib.get("head"):                                     # the quarter heads at the corners of a waffle on columns
            q = rib["head"] / 2.0
            for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                solids.append(m.solid(m.profile("rect", "head", x=q, y=q), depth,
                                      at=(sx * (w / 2.0 - q / 2.0), sy * (h / 2.0 - q / 2.0), 0.0)))
    for d in drops:
        dx0, dy0, dx1, dy1 = d["drop_rect"]
        solids.append(m.solid(m.profile("rect", "drop", x=dx1 - dx0, y=dy1 - dy0), d["drop"] / 1000.0,
                              at=((dx0 + dx1) / 2.0 - cx, (dy0 + dy1) / 2.0 - cy, -d["drop"] / 1000.0)))
    return solids, cx, cy, t


def _slabs(m: _Model):
    basis = m.res["project"].get("basis") or {}
    roof = {lv["name"] for lv in m.res["project"].get("levels", []) if lv.get("kind") == "roof"}
    claimed = set()
    for s in m.res.get("slabs", []):
        level = s["level"]
        if level not in m.storeys or "geometry3d" not in s:
            continue
        g = s["geometry3d"]
        pre = "ROOF" if level in roof else "FLOOR"
        drops = []
        for pn in m.res.get("punching") or []:                  # each column's drop panel belongs to the first panel that lists it
            if pn.get("level") == level and pn.get("drop") and pn.get("drop_rect") and pn["id"] not in claimed \
                    and pn["id"] in ((s.get("flat") or {}).get("punch") or []):
                claimed.add(pn["id"])
                drops.append(pn)
        solids, cx, cy, t = _slab_body(m, s, drops)
        e = m.new("IfcSlab", f"slab:{s['id']}:{level}", pre, s["id"])
        e.Tag = s["id"]
        if s.get("label"):
            e.Description = s["label"]
        mat = m.material(basis.get("fck_slab"))
        m.put(e, level, m.storey_placement(level, cx, cy, g["z_top"] - t), m.shape(solids), mat)
        rib = g.get("rib")
        m.props(e, "Pset_SlabCommon", {"Reference": m.ident(s["id"]), "LoadBearing": True})
        m.concrete_psets(e, basis.get("fck_slab"), basis.get("cover_slab"))
        steel = {f"Steel_{k}": str(v) for k, v in (s.get("steel") or {}).items() if v}
        m.props(e, f"{APP}_Design", _design(
            s, Mark=s["id"], Panel=s.get("label"), Case=s.get("case"), Thickness_mm=s.get("D"), FactoredLoad_kNpm2=s.get("wu"),
            Kind="cantilever" if s.get("kind") == "cantilever" else "panel",
            Construction=(f"{rib['kind']} ribs {rib['bw'] * 1000:g} @ {rib['s'] * 1000:g}, topping {rib['df'] * 1000:g} mm" if rib else
                          ("flat slab" if s.get("flat") else None)),
            FailingChecks=_failing(s), **steel))


def _footing_class(f: dict) -> tuple[str, str | None, str]:
    """(IFC class, predefined type, ObjectType note) of a footing record."""
    kind = (f.get("shape") or {}).get("kind")
    if kind == "raft":
        return "IfcSlab", "BASESLAB", "RAFT"
    if kind == "pilecap":
        return "IfcFooting", "PILE_CAP", "PILE_CAP"
    if kind == "strip" or (kind == "combined" and len(f.get("columns") or []) >= 3):
        return "IfcFooting", "STRIP_FOOTING", kind.upper()
    return "IfcFooting", "PAD_FOOTING", (kind or "pad").upper()


def _footings(m: _Model):
    basis = m.res["project"].get("basis") or {}
    level = m.foundation
    if level is None:
        return
    mat = m.material(basis.get("fck_footing"))

    def box(prof_pts, z_top, depth, key, cls, pre, name, note=None):
        cx, cy = _centroid(prof_pts)
        e = m.new(cls, key, pre, name)
        if note:
            e.ObjectType = note
        solid = m.solid(m.profile("poly", name, pts=[(x - cx, y - cy) for x, y in prof_pts]), depth)
        m.put(e, level, m.storey_placement(level, cx, cy, z_top - depth), m.shape([solid]), mat)
        return e

    for f in m.res.get("footings", []):
        g = f.get("geometry3d") or {}
        if g.get("kind") != "box":
            continue
        cls, pre, note = _footing_class(f)
        main = box(g["profile"], g["z_top"], g["depth"], f"footing:{f['id']}", cls, pre, f["id"], note if pre != "PAD_FOOTING" else None)
        main.Tag = f["id"]
        m.concrete_psets(main, basis.get("fck_footing"), basis.get("cover_footing"))
        m.props(main, "Pset_FootingCommon", {"Reference": m.ident(f["id"])})
        m.props(main, f"{APP}_Design", _design(
            f, Mark=f["id"], Columns=", ".join(f.get("columns") or []) or None, Depth_mm=f.get("D"),
            BarsX=f.get("bars_x"), BarsY=f.get("bars_y"), ServiceLoad_kN=f.get("P_service"), FactoredLoad_kN=f.get("Pu"),
            FactoredPressure_kNpm2=f.get("qu"), FailingChecks=_failing(f)))
        for i, part in enumerate(g.get("parts") or [], 1):
            role = part.get("role")
            if role == "pile":
                pts = part["profile"]
                cx, cy = _centroid(pts)
                r = math.hypot(pts[0][0] - cx, pts[0][1] - cy)
                e = m.new("IfcPile", f"footing:{f['id']}:pile{i}", "BORED", f"{f['id']}-P{i}")
                if m.schema == "IFC4":
                    e.ConstructionType = "CAST_IN_PLACE"
                solid = m.solid(m.profile("circle", f"{f['id']} pile", r=r), part["depth"])
                m.put(e, level, m.storey_placement(level, cx, cy, part["z_top"] - part["depth"]), m.shape([solid]), mat)
                m.concrete_psets(e, basis.get("fck_footing"))
                m.props(e, f"{APP}_Design", {"Mark": f"{f['id']}-P{i}", "Footing": f["id"], "Status": f.get("status")})
            elif role == "strap":
                e = box(part["profile"], part["z_top"], part["depth"], f"footing:{f['id']}:strap", "IfcFooting", "FOOTING_BEAM", f"{f['id']}-S")
                m.concrete_psets(e, basis.get("fck_footing"), basis.get("cover_footing"))
                m.props(e, f"{APP}_Design", {"Mark": f"{f['id']}-S", "Footing": f["id"], "Status": f.get("status")})
            else:                                               # the second pad of a strap footing
                e = box(part["profile"], part["z_top"], part["depth"], f"footing:{f['id']}:pad{i}", "IfcFooting", "PAD_FOOTING", f"{f['id']}-{i + 1}")
                m.concrete_psets(e, basis.get("fck_footing"), basis.get("cover_footing"))
                m.props(e, f"{APP}_Design", {"Mark": f"{f['id']}-{i + 1}", "Footing": f["id"], "Status": f.get("status")})


# ------------------------------------------------------------------------------------------------ entry points
def build(res: dict, schema: str = "IFC4"):
    """The IFC file (an ifcopenshell.file) for a results document."""
    m = _Model(res, schema)
    _grid(m)
    _columns(m)
    _beams(m)
    _slabs(m)
    _footings(m)
    return m.f


def _header(f, res: dict, path: str):
    """The STEP header: the file's name, the originating system and the draft status (no personal details)."""
    h = f.header.file_name
    h.name = os.path.basename(path)
    h.author = ("",)
    h.organization = ("",)
    h.originating_system = f"{APP} {res.get('engine_version', '')}".strip()
    h.authorization = (res.get("status") or "DRAFT")[:60]


def write(res: dict, path: str, schema: str = "IFC4") -> dict:
    """Write the IFC file; returns {path, schema, entities, sha256} for the manifest."""
    f = build(res, schema)
    _header(f, res, path)
    f.write(path)
    with open(path, "rb") as fh:
        digest = hashlib.sha256(fh.read()).hexdigest()
    counts: dict[str, int] = {}
    for cls in ("IfcColumn", "IfcBeam", "IfcSlab", "IfcFooting", "IfcPile", "IfcBuildingStorey", "IfcGrid"):
        counts[cls] = len(f.by_type(cls))
    return {"path": path, "schema": schema, "entities": counts, "sha256": digest}


def validate(f) -> list[str]:
    """Problems ifcopenshell.validate finds in a file, WHERE rules included (empty when it is clean)."""
    import ifcopenshell.validate

    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(f, log, express_rules=True)
    return [f"{st.get('level', 'error')}: {st.get('message', '')}" for st in log.statements
            if str(st.get("level", "")).upper() in ("ERROR", "CRITICAL")]
