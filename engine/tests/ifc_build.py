"""A small architect's IFC for the reader tests: walls, doors and windows in openings, loose doors, rooms, stairs, lifts and
columns, on one or more storeys, in metres or millimetres, turned and moved. Built with IfcOpenShell's own API, so the file
is what the library writes for any other program (a wall is an extruded rectangle placed by a matrix; a door cuts an
IfcOpeningElement that it fills)."""
from __future__ import annotations

import math

import numpy as np

import ifcopenshell
import ifcopenshell.api.aggregate
import ifcopenshell.api.context
import ifcopenshell.api.feature
import ifcopenshell.api.geometry
import ifcopenshell.api.project
import ifcopenshell.api.root
import ifcopenshell.api.spatial
import ifcopenshell.api.unit
import ifcopenshell.util.unit


def _matrix(a: float, x: float, y: float, z: float):
    c, s = math.cos(a), math.sin(a)
    m = np.eye(4)
    m[0, 0], m[0, 1], m[1, 0], m[1, 1] = c, -s, s, c
    m[:3, 3] = (x, y, z)
    return m


class Architect:
    def __init__(self, schema: str = "IFC4", unit: str = "m", angle: float = 0.0, origin=(0.0, 0.0), ground: bool = True):
        self.f = ifcopenshell.api.project.create_file(version=schema)
        if schema == "IFC2X3":                   # IFC2X3 wants an owner history, which wants a user and an application
            import ifcopenshell.api.owner.settings as owner
            org = self.f.createIfcOrganization(Name="Test")
            pao = self.f.createIfcPersonAndOrganization(self.f.createIfcPerson(Id="t"), org)
            app = self.f.createIfcApplication(org, "1", "Test", "T")
            self._owner = (owner, owner.get_user, owner.get_application)        # put back by save(): these are module globals
            owner.get_user, owner.get_application = (lambda ifc: pao), (lambda ifc: app)
        self.angle, self.origin = angle, origin
        project = ifcopenshell.api.root.create_entity(self.f, ifc_class="IfcProject", name="Architect's model")
        if unit == "mm":
            ifcopenshell.api.unit.assign_unit(self.f, length={"is_metric": True, "raw": "MILLIMETERS"})
        else:
            ifcopenshell.api.unit.assign_unit(self.f)
        self.scale = ifcopenshell.util.unit.calculate_unit_scale(self.f)
        ctx = ifcopenshell.api.context.add_context(self.f, context_type="Model")
        self.body = ifcopenshell.api.context.add_context(self.f, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW", parent=ctx)
        site = ifcopenshell.api.root.create_entity(self.f, ifc_class="IfcSite", name="Site")
        self.building = ifcopenshell.api.root.create_entity(self.f, ifc_class="IfcBuilding", name="Building")
        ifcopenshell.api.aggregate.assign_object(self.f, products=[site], relating_object=project)
        ifcopenshell.api.aggregate.assign_object(self.f, products=[self.building], relating_object=site)
        self.st = self.building                  # without a storey, elements are contained in the building itself
        self.z = 0.0
        if ground:
            self.storey("Ground", 0.0)

    # ---- placement
    def _put(self, el, x: float, y: float, z: float, a: float = 0.0):
        """Place an element at (x, y, z) in the building's own frame, turned by a, then turn and move the whole building."""
        m = _matrix(self.angle, 0, 0, 0) @ _matrix(a, x, y, self.z + z)
        m[0, 3] += self.origin[0]
        m[1, 3] += self.origin[1]
        ifcopenshell.api.geometry.edit_object_placement(self.f, product=el, matrix=m)

    def _new(self, cls: str, name: str):
        return ifcopenshell.api.root.create_entity(self.f, ifc_class=cls, name=name)

    def _contain(self, el):
        ifcopenshell.api.spatial.assign_container(self.f, products=[el], relating_structure=self.st)

    def storey(self, name: str, elevation: float):
        self.st = self._new("IfcBuildingStorey", name)
        self.st.Elevation = elevation / self.scale
        self.z = elevation
        ifcopenshell.api.aggregate.assign_object(self.f, products=[self.st], relating_object=self.building)
        return self.st

    # ---- elements
    def wall(self, x1, y1, x2, y2, t=0.23, h=3.0, name="Wall", cls="IfcWall"):
        """A wall on its axis from (x1, y1) to (x2, y2); returns (element, direction angle)."""
        length, a = math.hypot(x2 - x1, y2 - y1), math.atan2(y2 - y1, x2 - x1)
        w = self._new(cls, name)
        ifcopenshell.api.geometry.assign_representation(self.f, product=w, representation=ifcopenshell.api.geometry.add_wall_representation(
            self.f, context=self.body, length=length, height=h, thickness=t))
        self._put(w, x1 + math.sin(a) * t / 2, y1 - math.cos(a) * t / 2, 0.0, a)
        self._contain(w)
        return w, a

    def _box(self, cls: str, name: str, x, y, z, a, length, thickness, height):
        e = self._new(cls, name)
        ifcopenshell.api.geometry.assign_representation(self.f, product=e, representation=ifcopenshell.api.geometry.add_wall_representation(
            self.f, context=self.body, length=length, height=height, thickness=thickness))
        self._put(e, x, y, z, a)
        return e

    def hole(self, wall, a, x, y, width, sill, height, cls="IfcDoor", name="Door", t=0.23, filler=True):
        """A box cut through a wall, centred on (x, y) on its axis, filled by a door or window (or left open)."""
        cx, cy = x - math.cos(a) * width / 2 + math.sin(a) * t / 2, y - math.sin(a) * width / 2 - math.cos(a) * t / 2
        op = self._box("IfcOpeningElement", f"{name} opening", cx, cy, sill, a, width, t + 0.1, height)
        ifcopenshell.api.feature.add_feature(self.f, feature=op, element=wall)
        if not filler:
            return op
        el = self._box(cls, name, cx, cy, sill, a, width, t * 0.5, height)
        self._contain(el)
        ifcopenshell.api.feature.add_filling(self.f, opening=op, element=el)
        return el

    def loose(self, x, y, width, sill, height, a=0.0, cls="IfcDoor", name="Loose door", t=0.1):
        """A door or window that fills no opening: only its place says which wall it stands in."""
        el = self._box(cls, name, x - math.cos(a) * width / 2 + math.sin(a) * t / 2, y - math.sin(a) * width / 2 - math.cos(a) * t / 2, sill, a, width, t, height)
        self._contain(el)
        return el

    def space(self, poly, name, long=None, cls="IfcSpace", h=2.8):
        sp = self._new(cls, name)
        if long:
            sp.LongName = long
        ifcopenshell.api.geometry.assign_representation(self.f, product=sp, representation=ifcopenshell.api.geometry.add_slab_representation(
            self.f, context=self.body, depth=h, polyline=list(poly)))
        self._put(sp, 0, 0, 0)
        ifcopenshell.api.aggregate.assign_object(self.f, products=[sp], relating_object=self.st)
        return sp

    def block(self, cls, x0, y0, x1, y1, name, h=2.8, **attrs):
        """A rectangular solid standing on the plan (a stair, a lift car, a column)."""
        e = self._box(cls, name, x0, y0, 0.0, 0.0, x1 - x0, y1 - y0, h)
        for k, v in attrs.items():
            setattr(e, k, v)
        self._contain(e)
        return e

    def room(self, x0, y0, x1, y1, t=0.23, door=True, window=True, name=None):
        """Four walls round a rectangle, a door in the south wall and a window in the north one, and its space."""
        s, a = self.wall(x0, y0, x1, y0, t, name="S")
        e, _ = self.wall(x1, y0, x1, y1, t, name="E")
        n, an = self.wall(x1, y1, x0, y1, t, name="N")
        self.wall(x0, y1, x0, y0, t, name="W")
        if door:
            self.hole(s, a, x0 + 1.5, y0, 1.0, 0.0, 2.1, "IfcDoor", "D", t)
        if window:
            self.hole(n, an, (x0 + x1) / 2, y1, 1.8, 0.9, 1.2, "IfcWindow", "Win", t)
        if name:
            self.space([(x0 + t / 2, y0 + t / 2), (x1 - t / 2, y0 + t / 2), (x1 - t / 2, y1 - t / 2), (x0 + t / 2, y1 - t / 2)], name)
        return s, e, n

    def save(self, path) -> str:
        self.f.write(str(path))
        if getattr(self, "_owner", None):
            owner, user, app = self._owner
            owner.get_user, owner.get_application = user, app
            self._owner = None
        return str(path)
