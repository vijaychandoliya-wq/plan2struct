"""The Information Delivery Specification (IDS 1.0) of Stambh3D's IFC export, and a check of an export against it (phase H4).

`ifcopenshell.validate` says whether a file is valid IFC. An IDS says whether it carries what a receiver of this model
needs: every concrete member names its concrete and steel grade, says whether it passed its checks, sits in a storey and has a
material; slabs say what kind they are; storeys have an elevation; the project carries its design basis. The IDS is a
plain XML file, `stambh3d.ids` next to this module, so a BIM coordinator can run it in any IDS-aware tool (Solibri, BIMcollab,
the Bonsai add-on) without Stambh3D. `build()` makes it from code and a test keeps the file and the code in step.

Needs ifctester (pip install ifctester), which comes from the IfcOpenShell project; optional like ifcopenshell itself.
"""
from __future__ import annotations

from pathlib import Path

try:
    from ifctester import ids
    AVAILABLE = True
except ImportError:                                            # pragma: no cover - only where ifctester is not installed
    AVAILABLE = False

IDS_PATH = Path(__file__).with_name("stambh3d.ids")
APP = "Stambh3D"
VERSIONS = ["IFC4", "IFC4X3_ADD2"]
CONCRETE = ("IFCCOLUMN", "IFCBEAM", "IFCSLAB", "IFCFOOTING", "IFCPILE")


def require():
    if not AVAILABLE:
        raise RuntimeError("the IDS check needs ifctester: pip install ifctester")


def _one_of(*values):
    return ids.Restriction(options={"enumeration": list(values)})


def _pattern(regex: str):
    return ids.Restriction(options={"pattern": regex})


def _spec(doc, name, description, applicability, requirements, instructions=None):
    s = ids.Specification(name=name, ifcVersion=VERSIONS, minOccurs=0, description=description, instructions=instructions)
    s.applicability.extend(applicability)
    s.requirements.extend(requirements)
    doc.specifications.append(s)
    return s


def build():
    """The IDS as an `ifctester.ids.Ids`."""
    require()
    doc = ids.Ids(title="Stambh3D structural model", version="1.0", purpose="Handover of an IS 456 structural design to BIM",
                  description="What a Stambh3D IFC export carries: grades, design status, storeys, materials and the design basis. "
                              "A draft for review by a registered structural engineer; not for construction.")
    members = lambda: [ids.Entity(name=_one_of(*CONCRETE))]                       # noqa: E731 (a fresh facet each time)

    _spec(doc, "Concrete members state their concrete and steel grade",
          "Every column, beam, slab, footing and pile has Pset_ConcreteElementGeneral with a strength class such as M25 and a "
          "reinforcement class such as Fe500.", members(), [
              ids.Property(propertySet="Pset_ConcreteElementGeneral", baseName="StrengthClass", dataType="IFCLABEL", value=_pattern(r"M[0-9]+(\.[0-9]+)?")),
              ids.Property(propertySet="Pset_ConcreteElementGeneral", baseName="ReinforcementStrengthClass", dataType="IFCLABEL", value=_pattern(r"Fe[0-9]+(\.[0-9]+)?")),
          ])
    _spec(doc, "Concrete members carry their design record",
          f"Every member has a {APP}_Design set with its mark and the status of its checks.", members(), [
              ids.Property(propertySet=f"{APP}_Design", baseName="Mark", dataType="IFCLABEL"),
              ids.Property(propertySet=f"{APP}_Design", baseName="Status", dataType="IFCLABEL"),
          ])
    _spec(doc, "Concrete members have a name and a material", "A name to find the member by (its mark) and a material.", members(), [
        ids.Attribute(name="Name"), ids.Material()])
    _spec(doc, "Concrete members sit in a storey", "Contained in a building storey (the foundation level included).", members(), [
        ids.PartOf(name="IFCBUILDINGSTOREY", relation="IFCRELCONTAINEDINSPATIALSTRUCTURE")])
    _spec(doc, "Columns, beams and slabs have their common property set", "Pset_ColumnCommon, Pset_BeamCommon and Pset_SlabCommon with a reference and load bearing.",
          [ids.Entity(name="IFCCOLUMN")], [ids.Property(propertySet="Pset_ColumnCommon", baseName="Reference", dataType="IFCIDENTIFIER"),
                                           ids.Property(propertySet="Pset_ColumnCommon", baseName="LoadBearing", dataType="IFCBOOLEAN", value="TRUE")])
    _spec(doc, "Beams have a span", "Pset_BeamCommon with a reference, load bearing and the span.", [ids.Entity(name="IFCBEAM")], [
        ids.Property(propertySet="Pset_BeamCommon", baseName="Reference", dataType="IFCIDENTIFIER"),
        ids.Property(propertySet="Pset_BeamCommon", baseName="LoadBearing", dataType="IFCBOOLEAN", value="TRUE"),
        ids.Property(propertySet="Pset_BeamCommon", baseName="Span", dataType="IFCLENGTHMEASURE")])
    _spec(doc, "Slabs say what kind they are", "A floor, roof or base slab, with Pset_SlabCommon.", [ids.Entity(name="IFCSLAB")], [
        ids.Attribute(name="PredefinedType", value=_one_of("FLOOR", "ROOF", "BASESLAB")),
        ids.Property(propertySet="Pset_SlabCommon", baseName="Reference", dataType="IFCIDENTIFIER")])
    _spec(doc, "Columns and beams have a utilisation", "The governing utilisation ratio of the member's checks.",
          [ids.Entity(name=_one_of("IFCCOLUMN", "IFCBEAM"))], [ids.Property(propertySet=f"{APP}_Design", baseName="Utilisation", dataType="IFCREAL")])
    _spec(doc, "Storeys have a name and an elevation", "Building storeys with an elevation, to place the members.", [ids.Entity(name="IFCBUILDINGSTOREY")], [
        ids.Attribute(name="Name"), ids.Attribute(name="Elevation")])
    _spec(doc, "The project carries its design basis", f"{APP}_DesignBasis on the project: seismic zone, grades and the status of the design.", [ids.Entity(name="IFCPROJECT")], [
        ids.Property(propertySet=f"{APP}_DesignBasis", baseName="SeismicZone", dataType="IFCLABEL"),
        ids.Property(propertySet=f"{APP}_DesignBasis", baseName="Status", dataType="IFCLABEL"),
        ids.Property(propertySet=f"{APP}_DesignBasis", baseName="Codes", dataType="IFCLABEL")])
    return doc


def write(path: str | Path = IDS_PATH) -> str:
    """Write the IDS as XML; returns the path."""
    doc = build()
    doc.to_xml(str(path))
    return str(path)


def _run(ifc_file, ids_path):
    """The IDS read and run against the file: the `ifctester` object with its results filled in."""
    require()
    import ifcopenshell
    f = ifcopenshell.open(str(ifc_file)) if isinstance(ifc_file, (str, Path)) else ifc_file
    spec = ids.open(str(ids_path or IDS_PATH))
    spec.validate(f)
    return spec


def _lines(spec) -> list[str]:
    out: list[str] = []
    for s in spec.specifications:
        for r in s.requirements:
            for fail in r.failures[:3]:
                el = fail["element"]
                label = (getattr(el, "Name", None) or el.id()) if el is not None else "?"
                out.append(f"{s.name}: {el.is_a() if el is not None else ''} {label}: {fail["reason"]}")
            if len(r.failures) > 3:
                out.append(f"{s.name}: ... and {len(r.failures) - 3} more")
    return out


def check(ifc_file, ids_path: str | Path | None = None) -> list[str]:
    """Check an IFC (a path or an ifcopenshell.file) against the IDS; returns one line per failed requirement, [] when it all
    passes. `ids_path` uses another IDS file (for example one a client sent) in place of ours."""
    return _lines(_run(ifc_file, ids_path))


def summary(ifc_file, ids_path: str | Path | None = None) -> dict:
    """{specifications, passed, failed, checked: how many elements were tested, failures: [lines]} for display."""
    spec = _run(ifc_file, ids_path)
    failed = [s for s in spec.specifications if not s.status]
    return {"specifications": len(spec.specifications), "passed": len(spec.specifications) - len(failed), "failed": len(failed),
            "checked": sum(len(s.applicable_entities) for s in spec.specifications), "failures": _lines(spec)}
