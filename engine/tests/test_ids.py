"""The IDS of the IFC export (outputs/ids.py), phase H4: what a receiver of the model needs in it.

`ifcopenshell.validate` (tests/test_ifc.py) says the file is valid IFC; the IDS says it carries the grades, the design status,
the storeys, the materials and the design basis. The sample export must pass it, and each kind of omission must fail it, by
name, so a file that quietly loses a property set is caught."""
import json
from pathlib import Path

import pytest

ifcopenshell = pytest.importorskip("ifcopenshell")
pytest.importorskip("ifctester")
import ifcopenshell.api.material  # noqa: E402
import ifcopenshell.api.pset  # noqa: E402
import ifcopenshell.api.spatial  # noqa: E402
import ifcopenshell.util.element as E  # noqa: E402

from p2s.outputs import ids, ifc  # noqa: E402

SAMPLE_RESULTS = Path(__file__).resolve().parents[2] / "viewer" / "public" / "sample" / "results.json"


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    path = tmp_path_factory.mktemp("ids") / "model.ifc"
    ifc.write(json.loads(SAMPLE_RESULTS.read_text()), str(path))
    return str(path)


@pytest.fixture
def model(sample):
    return ifcopenshell.open(sample)


def pset(f, el, name):
    return f.by_id(E.get_psets(el)[name]["id"])


# ------------------------------------------------------------------------------------------------ the file
def test_the_shipped_ids_file_is_what_the_code_builds(tmp_path):
    """stambh3d.ids is meant to be handed to other tools, so it must not drift from the specification in code."""
    fresh = tmp_path / "fresh.ids"
    ids.write(fresh)
    assert fresh.read_text() == ids.IDS_PATH.read_text()


def test_the_ids_has_the_expected_specifications():
    names = [s.name for s in ids.build().specifications]
    assert len(names) == 10 and "Concrete members state their concrete and steel grade" in names and "The project carries its design basis" in names


def test_the_ids_file_is_valid_ids_xml():
    from ifctester import ids as tester
    spec = tester.open(str(ids.IDS_PATH))                       # open() checks the XML against the IDS schema
    assert spec.info["title"] == "Stambh3D structural model" and len(spec.specifications) == 10


# ------------------------------------------------------------------------------------------------ the sample passes
def test_the_sample_export_passes_every_specification(sample):
    s = ids.summary(sample)
    assert s["specifications"] == 10 and s["passed"] == 10 and s["failed"] == 0 and s["failures"] == []
    assert s["checked"] > 2000                                    # the specifications really found the members


def test_the_ifc4x3_export_passes_too():
    f = ifc.build(json.loads(SAMPLE_RESULTS.read_text()), "IFC4X3")
    assert ids.check(f) == []


# ------------------------------------------------------------------------------------------------ what each omission looks like
def first(f, cls, name=None):
    return next(e for e in f.by_type(cls) if name is None or e.Name == name)


def test_a_missing_strength_class_is_named(model):
    col = first(model, "IfcColumn", "C1")
    ifcopenshell.api.pset.edit_pset(model, pset=pset(model, col, "Pset_ConcreteElementGeneral"), properties={"StrengthClass": None})
    bad = ids.check(model)
    assert any("state their concrete and steel grade" in b and "IfcColumn" in b and "C1" in b for b in bad), bad


def test_a_grade_in_the_wrong_form_fails(model):
    beam = first(model, "IfcBeam", "B1")
    ifcopenshell.api.pset.edit_pset(model, pset=pset(model, beam, "Pset_ConcreteElementGeneral"), properties={"StrengthClass": "C30"})
    assert any("concrete and steel grade" in b and "B1" in b for b in ids.check(model))


def test_a_missing_status_fails_the_design_record(model):
    slab = first(model, "IfcSlab")
    ifcopenshell.api.pset.edit_pset(model, pset=pset(model, slab, "Stambh3D_Design"), properties={"Status": None})
    assert any("carry their design record" in b for b in ids.check(model))


def test_a_footing_part_without_its_concrete_grade_fails(model):
    """The gap this check found in the first export: the pad of a strap footing, the strap and the piles had no grade."""
    part = first(model, "IfcFooting", "F3-S")
    ifcopenshell.api.pset.remove_pset(model, product=part, pset=pset(model, part, "Pset_ConcreteElementGeneral"))
    assert any("concrete and steel grade" in b and "F3-S" in b for b in ids.check(model))


def test_a_member_outside_every_storey_fails(model):
    col = first(model, "IfcColumn", "C2")
    ifcopenshell.api.spatial.unassign_container(model, products=[col])
    assert any("sit in a storey" in b and "C2" in b for b in ids.check(model))


def test_a_member_without_a_material_fails(model):
    slab = first(model, "IfcSlab")
    ifcopenshell.api.material.unassign_material(model, products=[slab])
    assert any("name and a material" in b for b in ids.check(model))


def test_a_slab_with_no_kind_fails(model):
    first(model, "IfcSlab").PredefinedType = "NOTDEFINED"
    assert any("what kind they are" in b for b in ids.check(model))


def test_a_project_without_its_design_basis_fails(model):
    project = model.by_type("IfcProject")[0]
    ifcopenshell.api.pset.remove_pset(model, product=project, pset=pset(model, project, "Stambh3D_DesignBasis"))
    assert any("design basis" in b for b in ids.check(model))


def test_a_storey_without_an_elevation_fails(model):
    model.by_type("IfcBuildingStorey")[0].Elevation = None
    assert any("Storeys have a name and an elevation" in b for b in ids.check(model))


def test_many_failures_are_summarised_not_listed(model):
    for col in model.by_type("IfcColumn")[:10]:
        ifcopenshell.api.pset.edit_pset(model, pset=pset(model, col, "Stambh3D_Design"), properties={"Status": None})
    lines = [b for b in ids.check(model) if "carry their design record" in b]
    assert len(lines) == 4 and lines[-1].endswith("and 7 more")  # three named, then a count of the rest


# ------------------------------------------------------------------------------------------------ another IDS, the command line
def test_another_ids_can_be_checked_in_place_of_ours(sample, tmp_path):
    from ifctester import ids as tester
    other = tester.Ids(title="A client's rule")
    s = tester.Specification(name="Columns say who made them", ifcVersion=["IFC4"], minOccurs=0)
    s.applicability.append(tester.Entity(name="IFCCOLUMN"))
    s.requirements.append(tester.Property(propertySet="Pset_ManufacturerOccurrence", baseName="Manufacturer", dataType="IFCLABEL"))
    other.specifications.append(s)
    path = tmp_path / "client.ids"
    other.to_xml(str(path))
    bad = ids.check(sample, path)
    assert bad and all("Columns say who made them" in b for b in bad)
    assert ids.summary(sample, path)["failed"] == 1


def test_the_command_line_reports_the_ids_and_fails_on_a_broken_export(tmp_path, capsys, monkeypatch):
    from p2s.__main__ import main
    out = tmp_path / "x.ifc"
    assert main(["ifc", str(SAMPLE_RESULTS), "--out", str(out), "--check"]) == 0
    assert "IDS: 10 of 10 specifications pass" in capsys.readouterr().out
    monkeypatch.setattr(ids, "summary", lambda f, p=None: {"specifications": 10, "passed": 9, "failed": 1, "checked": 5, "failures": ["Slabs say what kind they are: IfcSlab S1: x"]})
    assert main(["ifc", str(SAMPLE_RESULTS), "--out", str(out), "--check"]) == 1
    cap = capsys.readouterr()
    assert "IDS: 9 of 10" in cap.out and "Slabs say what kind they are" in cap.err
