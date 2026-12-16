"""IFC export (outputs/ifc.py), phase H1.

The export reads a results document, so most tests run on the bundled sample's results.json (no design run needed). The
geometry is compared with `geometry3d` through IfcOpenShell's own geometry kernel (world-coordinate bounding boxes), the file
is checked with `ifcopenshell.validate` including the EXPRESS WHERE rules, and the ribbed, waffle and pile cases come from
the same synthetic buildings the slab and pile tests use."""
import copy
import json
import math
from pathlib import Path

import pytest

ifcopenshell = pytest.importorskip("ifcopenshell")
import ifcopenshell.geom  # noqa: E402
import numpy as np  # noqa: E402

from p2s.outputs import ifc  # noqa: E402
from tests.test_pilecap import piled  # noqa: E402,F401  (a module fixture: the sample with four pile caps)

SAMPLE_RESULTS = Path(__file__).resolve().parents[2] / "viewer" / "public" / "sample" / "results.json"
SETTINGS = ifcopenshell.geom.settings()
SETTINGS.set("use-world-coords", True)


@pytest.fixture(scope="module")
def res():
    return json.loads(SAMPLE_RESULTS.read_text())


@pytest.fixture(scope="module")
def model(res):
    return ifc.build(res)


def box(e):
    """World-coordinate bounding box of an element: (min xyz, max xyz) rounded to the millimetre."""
    v = np.array(ifcopenshell.geom.create_shape(SETTINGS, e).geometry.verts).reshape(-1, 3)
    return v.min(0).round(3).tolist(), v.max(0).round(3).tolist()


def storey(e):
    return e.ContainedInStructure[0].RelatingStructure.Name


def pick(model, cls, name, level=None):
    return next(e for e in model.by_type(cls) if e.Name == name and (level is None or storey(e) == level))


# ------------------------------------------------------------------------------------------------ the file
def test_the_sample_exports_a_file_the_schema_accepts(model):
    assert ifc.validate(model) == []


def test_ifc4x3_is_written_and_accepted_too(res):
    f = ifc.build(res, "IFC4X3")
    assert f.schema_identifier == "IFC4X3_ADD2" and ifc.validate(f) == []
    assert len(f.by_type("IfcColumn")) == len(ifc.build(res).by_type("IfcColumn"))


def test_an_unknown_schema_is_refused(res):
    with pytest.raises(ValueError, match="IFC4"):
        ifc.build(res, "IFC2X3")


def test_the_validator_does_see_a_broken_file(res):
    f = ifc.build(res)
    f.createIfcCartesianPoint((1.0,))                                  # a point needs two or three coordinates
    assert any("hiindex" in b for b in ifc.validate(f))


def test_one_element_per_member_piece(model, res):
    assert len(model.by_type("IfcColumn")) == sum(len(c["geometry3d"]["storeys"]) for c in res["columns"])
    assert len(model.by_type("IfcBeam")) == sum(len(b["geometry3d"]["levels"]) for b in res["beams"])
    assert len(model.by_type("IfcSlab")) == len(res["slabs"])
    assert len(model.by_type("IfcFooting")) >= len(res["footings"])


def test_the_spatial_tree_and_the_storey_elevations(model, res):
    (project,) = model.by_type("IfcProject")
    assert project.Name == res["project"]["name"]
    (site,) = model.by_type("IfcSite")
    (building,) = model.by_type("IfcBuilding")
    assert site.Decomposes[0].RelatingObject == project and building.Decomposes[0].RelatingObject == site
    got = {s.Name: s.Elevation for s in model.by_type("IfcBuildingStorey")}
    assert got == {lv["name"]: lv["z"] for lv in res["project"]["levels"]}
    assert got["Foundation"] < 0                                       # the foundation storey sits below the plinth
    assert all(s.Decomposes[0].RelatingObject == building for s in model.by_type("IfcBuildingStorey"))


def test_the_units_are_metres(model):
    (u,) = [u for u in model.by_type("IfcSIUnit") if u.UnitType == "LENGTHUNIT"]
    assert u.Name == "METRE" and u.Prefix is None


def test_the_grid_lines_carry_the_tags_and_positions(model, res):
    (grid,) = model.by_type("IfcGrid")
    assert [a.AxisTag for a in grid.UAxes] == [t for t, _ in res["grids"]["x"]]
    assert [a.AxisTag for a in grid.VAxes] == [t for t, _ in res["grids"]["y"]]
    ax = grid.UAxes[1].AxisCurve.Points                                # a line of constant x: both points at that x
    assert ax[0].Coordinates[0] == ax[1].Coordinates[0] == pytest.approx(res["grids"]["x"][1][1])
    assert ax[0].Coordinates[1] != ax[1].Coordinates[1]


def test_the_same_design_gives_the_same_global_ids_and_they_are_unique(res):
    a = sorted(e.GlobalId for e in ifc.build(res).by_type("IfcElement"))
    b = sorted(e.GlobalId for e in ifc.build(res).by_type("IfcElement"))
    assert a == b and len(set(a)) == len(a)


# ------------------------------------------------------------------------------------------------ geometry against geometry3d
def test_a_column_is_its_storeys_profile_between_its_levels(model, res):
    c = next(c for c in res["columns"] if c["id"] == "C1")
    s = next(s for s in c["geometry3d"]["storeys"] if s["level"] == "Plinth")
    xs, ys = [p[0] for p in s["profile"]], [p[1] for p in s["profile"]]
    lo, hi = box(pick(model, "IfcColumn", "C1", "Plinth"))
    assert lo == pytest.approx([min(xs), min(ys), s["z0"]]) and hi == pytest.approx([max(xs), max(ys), s["z1"]])


def test_a_column_that_changes_size_up_the_building_is_a_new_piece_each_storey():
    doc = tiny({"id": "F1", "columns": ["C1"], "status": "ok", "shape": {"kind": "pad"},
                "geometry3d": {"kind": "box", "z_top": -1.2, "depth": 0.5, "profile": rect(-1, -1, 1, 1)}})
    doc["project"]["levels"].append({"name": "First", "z": 3.0, "kind": "floor"})
    doc["columns"] = [{"id": "C1", "shape": {"kind": "rect", "b": 0.4, "d": 0.5}, "storeys": [{"level": "Plinth"}, {"level": "First"}],
                       "geometry3d": {"kind": "prism", "storeys": [
                           {"level": "Plinth", "z0": 0.0, "z1": 3.0, "profile": rect(-0.25, -0.3, 0.25, 0.3)},
                           {"level": "First", "z0": 3.0, "z1": 6.0, "profile": rect(-0.2, -0.25, 0.2, 0.25)}]}}]
    m = ifc.build(doc)
    got = {storey(e): tuple(round(v * 1000) for v in (box(e)[1][0] - box(e)[0][0], box(e)[1][1] - box(e)[0][1])) for e in m.by_type("IfcColumn")}
    assert got == {"Plinth": (500, 600), "First": (400, 500)}
    assert len(m.by_type("IfcColumnType")) == 2 and ifc.validate(m) == []


@pytest.mark.parametrize("axis", ["x", "y"])
def test_a_beam_is_its_path_with_its_width_and_its_depth_below_the_level(model, res, axis):
    def along(b):
        (x1, y1), (x2, y2) = b["geometry3d"]["path"][0], b["geometry3d"]["path"][-1]
        return "x" if abs(y2 - y1) < 1e-9 else "y"
    b = next(b for b in res["beams"] if along(b) == axis and b["group"] == "floor")
    lv = b["geometry3d"]["levels"][0]
    (x1, y1), (x2, y2) = b["geometry3d"]["path"][0], b["geometry3d"]["path"][-1]
    lo, hi = box(pick(model, "IfcBeam", b["id"], lv["level"]))
    half = lv["b"] / 2
    want_lo = [min(x1, x2) - (half if axis == "y" else 0), min(y1, y2) - (half if axis == "x" else 0), lv["z_top"] - lv["D"]]
    want_hi = [max(x1, x2) + (half if axis == "y" else 0), max(y1, y2) + (half if axis == "x" else 0), lv["z_top"]]
    assert lo == pytest.approx(want_lo, abs=1e-3) and hi == pytest.approx(want_hi, abs=1e-3)


def test_a_slab_is_its_plate_under_the_level(model, res):
    s = next(s for s in res["slabs"] if s["id"] == "S1" and s["level"] == "First")
    g = s["geometry3d"]
    lo, hi = box(pick(model, "IfcSlab", "S1", "First"))
    assert lo == pytest.approx([s["x0"], s["y0"], g["z_top"] - g["t"]], abs=1e-3)
    assert hi == pytest.approx([s["x1"], s["y1"], g["z_top"]], abs=1e-3)


def test_a_pad_footing_is_its_outline_below_the_foundation_level(model, res):
    f = next(f for f in res["footings"] if f["id"] == "F1")
    g = f["geometry3d"]
    xs, ys = [p[0] for p in g["profile"]], [p[1] for p in g["profile"]]
    lo, hi = box(pick(model, "IfcFooting", "F1"))
    assert lo == pytest.approx([min(xs), min(ys), g["z_top"] - g["depth"]], abs=1e-3)
    assert hi == pytest.approx([max(xs), max(ys), g["z_top"]], abs=1e-3)
    assert storey(pick(model, "IfcFooting", "F1")) == "Foundation"


# ------------------------------------------------------------------------------------------------ kinds, types, materials, properties
def test_beam_roles_become_predefined_types(model, res):
    roles = {b["id"]: (b["classification"] or {}).get("role") for b in res["beams"]}
    kinds = {}
    for e in model.by_type("IfcBeam"):
        t = e.IsTypedBy[0].RelatingType
        kinds.setdefault(roles[e.Name], set()).add((t.PredefinedType, t.ElementType))
    assert kinds["spandrel"] == {("SPANDREL", None)}
    assert kinds["floor"] == {("BEAM", None)}
    assert kinds["plinth"] == {("USERDEFINED", "PLINTH_BEAM")}


def test_slabs_are_floor_or_roof_by_the_level(model, res):
    roofs = {lv["name"] for lv in res["project"]["levels"] if lv["kind"] == "roof"}
    for e in model.by_type("IfcSlab"):
        assert e.PredefinedType == ("ROOF" if storey(e) in roofs else "FLOOR")


def test_columns_and_beams_have_a_type_with_a_profile_set_and_a_usage(model):
    for cls in ("IfcColumn", "IfcBeam"):
        e = model.by_type(cls)[0]
        t = e.IsTypedBy[0].RelatingType
        assert t.is_a(cls + "Type")
        ps = t.HasAssociations[0].RelatingMaterial
        assert ps.is_a("IfcMaterialProfileSet") and ps.MaterialProfiles[0].Profile.is_a("IfcRectangleProfileDef")
        assert e.HasAssociations[0].RelatingMaterial.is_a("IfcMaterialProfileSetUsage")
    # one type per distinct section, not one per element
    assert len(model.by_type("IfcColumnType")) < len(model.by_type("IfcColumn"))


def test_the_concrete_grade_and_the_design_ride_along_as_properties(model, res):
    from ifcopenshell.util.element import get_psets
    col = pick(model, "IfcColumn", "C1", "Plinth")
    ps = get_psets(col)
    assert ps["Pset_ConcreteElementGeneral"]["StrengthClass"] == f"M{res['project']['basis']['fck_column']:g}"
    assert ps["Pset_ConcreteElementGeneral"]["ReinforcementStrengthClass"] == "Fe500"
    assert ps["Pset_ConcreteElementGeneral"]["ConcreteCover"] == pytest.approx(res["project"]["basis"]["cover_column"] / 1000)
    row = next(s for s in next(c for c in res["columns"] if c["id"] == "C1")["storeys"] if s["level"] == "Plinth")
    d = ps["Stambh3D_Design"]
    assert d["Status"] == row["status"] and d["MainBars"] == row["main"] and d["Utilisation"] == pytest.approx(row["util"], abs=1e-3)
    assert ps["Pset_ColumnCommon"]["LoadBearing"] is True and ps["Pset_ColumnCommon"]["Reference"] == "C1"


def test_a_slab_carries_its_steel_and_case(model, res):
    from ifcopenshell.util.element import get_psets
    s = next(s for s in res["slabs"] if s["id"] == "S1" and s["level"] == "First")
    d = get_psets(pick(model, "IfcSlab", "S1", "First"))["Stambh3D_Design"]
    assert d["Case"] == s["case"] and d["Thickness_mm"] == s["D"]
    assert any(k.startswith("Steel_") for k in d)


def test_the_design_basis_is_on_the_project(model, res):
    from ifcopenshell.util.element import get_psets
    d = get_psets(model.by_type("IfcProject")[0])["Stambh3D_DesignBasis"]
    assert d["fy"] == res["project"]["basis"]["fy"] and "IS 456" in d["Codes"] and d["SeismicZone"] == "III"


def test_every_element_is_in_a_storey_and_has_a_material(model):
    for e in model.by_type("IfcElement"):
        assert e.ContainedInStructure, e.Name
    for e in model.by_type("IfcSlab") + model.by_type("IfcFooting"):
        assert e.HasAssociations and e.HasAssociations[0].RelatingMaterial.is_a("IfcMaterial")


# ------------------------------------------------------------------------------------------------ other footing kinds (hand-made records)
def tiny(footing):
    """A one-level results document holding a single footing record."""
    return {"schema": "plan2struct/results@2", "status": "DRAFT",
            "project": {"name": "T", "basis": {"fck_footing": 25.0, "fy": 500.0, "cover_footing": 50.0},
                        "levels": [{"name": "Foundation", "z": -1.2, "kind": "foundation"}, {"name": "Plinth", "z": 0.0, "kind": "plinth"}]},
            "columns": [], "beams": [], "slabs": [], "footings": [footing], "grids": {}}


def rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def test_a_raft_is_a_base_slab():
    f = {"id": "R1", "columns": ["C1", "C2", "C3"], "status": "ok", "shape": {"kind": "raft"},
         "geometry3d": {"kind": "box", "z_top": -1.2, "depth": 0.6, "profile": rect(0, 0, 10, 8)}}
    m = ifc.build(tiny(f))
    (e,) = m.by_type("IfcSlab")
    assert e.PredefinedType == "BASESLAB" and e.Name == "R1" and ifc.validate(m) == []
    assert box(e) == ([0.0, 0.0, -1.8], [10.0, 8.0, -1.2])


def test_a_combined_footing_of_three_columns_is_a_strip_and_of_two_a_pad():
    base = {"status": "ok", "geometry3d": {"kind": "box", "z_top": -1.2, "depth": 0.5, "profile": rect(0, 0, 9, 1.5)}}
    strip = ifc.build(tiny({**base, "id": "F1", "columns": ["C1", "C2", "C3"], "shape": {"kind": "combined"}}))
    assert strip.by_type("IfcFooting")[0].PredefinedType == "STRIP_FOOTING"
    pair = ifc.build(tiny({**base, "id": "F2", "columns": ["C1", "C2"], "shape": {"kind": "combined"}}))
    assert pair.by_type("IfcFooting")[0].PredefinedType == "PAD_FOOTING"
    col = ifc.build(tiny({**base, "id": "F3", "columns": ["C1", "C2", "C3", "C4"], "shape": {"kind": "strip"}}))
    assert col.by_type("IfcFooting")[0].PredefinedType == "STRIP_FOOTING"


def test_a_strap_footing_is_two_pads_and_a_footing_beam():
    f = {"id": "S1", "columns": ["C1", "C2"], "status": "ok", "shape": {"kind": "strap"},
         "geometry3d": {"kind": "box", "z_top": -1.2, "depth": 0.5, "profile": rect(0, 0, 1.6, 1.6),
                        "parts": [{"kind": "box", "z_top": -1.2, "depth": 0.5, "profile": rect(6, 0, 7.6, 1.6)},
                                  {"kind": "box", "z_top": -1.2, "depth": 0.45, "profile": rect(1.6, 0.6, 6, 1.0), "role": "strap"}]}}
    m = ifc.build(tiny(f))
    kinds = sorted(e.PredefinedType for e in m.by_type("IfcFooting"))
    assert kinds == ["FOOTING_BEAM", "PAD_FOOTING", "PAD_FOOTING"] and ifc.validate(m) == []


def test_a_circular_column_has_a_circle_profile():
    r = 0.25
    poly = [[r * math.cos(2 * math.pi * i / 24), r * math.sin(2 * math.pi * i / 24)] for i in range(24)]
    doc = tiny({"id": "F1", "columns": ["C1"], "status": "ok", "shape": {"kind": "pad"},
                "geometry3d": {"kind": "box", "z_top": -1.2, "depth": 0.5, "profile": rect(-1, -1, 1, 1)}})
    doc["columns"] = [{"id": "C1", "shape": {"kind": "circle", "D": 0.5}, "storeys": [{"level": "Plinth", "status": "ok"}],
                       "geometry3d": {"kind": "prism", "storeys": [{"level": "Plinth", "z0": 0.0, "z1": 3.0, "profile": poly}]}}]
    m = ifc.build(doc)
    (c,) = m.by_type("IfcColumn")
    prof = c.Representation.Representations[0].Items[0].SweptArea
    assert prof.is_a("IfcCircleProfileDef") and prof.Radius == pytest.approx(r) and ifc.validate(m) == []
    lo, hi = box(c)
    assert hi[0] - lo[0] == pytest.approx(2 * r, abs=2e-3) and hi[2] - lo[2] == pytest.approx(3.0)


# ------------------------------------------------------------------------------------------------ piles, ribs, waffles (designed buildings)
def test_pile_caps_and_bored_piles(piled):                                        # noqa: F811
    _, res, _, ids = piled
    m = ifc.build(res)
    assert ifc.validate(m) == []
    caps = [e for e in m.by_type("IfcFooting") if e.PredefinedType == "PILE_CAP"]
    assert {e.Name for e in caps} >= {i for i in ids if next(f for f in res["footings"] if f["id"] == i)["shape"]["kind"] == "pilecap"}
    piles = m.by_type("IfcPile")
    want = sum(len(f["shape"]["piles"]) for f in res["footings"] if f["shape"]["kind"] == "pilecap")
    assert len(piles) == want > 0
    assert all(p.PredefinedType == "BORED" and p.ConstructionType == "CAST_IN_PLACE" for p in piles)
    assert all(p.Representation.Representations[0].Items[0].SweptArea.is_a("IfcCircleProfileDef") for p in piles)
    f = next(f for f in res["footings"] if f["shape"]["kind"] == "pilecap")
    p0, depth = f["shape"]["piles"][0], f["geometry3d"]["parts"][0]["depth"]
    lo, hi = box(next(e for e in piles if e.Name == f"{f['id']}-P1"))
    assert [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2] == pytest.approx([p0["x"], p0["y"]], abs=1e-3)
    assert hi[2] - lo[2] == pytest.approx(depth, abs=1e-3)
    assert ifc.build(res, "IFC4X3").by_type("IfcPile")[0].PredefinedType == "BORED"


@pytest.fixture(scope="module")
def ribbed_res(tmp_path_factory):
    from tests.test_ribs import _design, grid
    _, out = _design(tmp_path_factory.mktemp("ifc_ribbed"), grid(by=5.0))
    return out


@pytest.fixture(scope="module")
def waffle_flat_res(tmp_path_factory):
    from tests.test_flatslab import project
    from tests.test_ribs import _design
    _, out = _design(tmp_path_factory.mktemp("ifc_wf"), project(typ="slab.waffle_flat", bay=7.5))
    return out


def test_a_ribbed_slab_is_a_topping_and_its_ribs(ribbed_res):
    m = ifc.build(ribbed_res)
    assert ifc.validate(m) == []
    s = next(s for s in ribbed_res["slabs"] if s["level"] == "First" and s["id"] == "S1")
    g = s["geometry3d"]
    e = pick(m, "IfcSlab", "S1", "First")
    solids = e.Representation.Representations[0].Items
    h = s["y1"] - s["y0"] if g["rib"]["along"] == "X" else s["x1"] - s["x0"]
    assert len(solids) == 1 + round(h / g["rib"]["s"]) + 1                        # the topping and a rib at every line, edges included
    lo, hi = box(e)
    assert lo == pytest.approx([s["x0"], s["y0"], g["z_top"] - g["t"]], abs=1e-3)
    assert hi == pytest.approx([s["x1"], s["y1"], g["z_top"]], abs=1e-3)
    topping = solids[0].Depth
    assert topping == pytest.approx(g["rib"]["df"]) and solids[1].Depth == pytest.approx(g["t"] - g["rib"]["df"])
    from ifcopenshell.util.element import get_psets
    assert "ribs" in get_psets(e)["Stambh3D_Design"]["Construction"]


def test_a_waffle_flat_slab_has_ribs_both_ways_and_heads(waffle_flat_res):
    m = ifc.build(waffle_flat_res)
    assert ifc.validate(m) == []
    s = next(s for s in waffle_flat_res["slabs"] if s["level"] == "First" and s["id"] == "S5")
    g = s["geometry3d"]
    assert g["rib"]["along"] == "both" and g["rib"]["head"] > 0
    e = pick(m, "IfcSlab", "S5", "First")
    solids = e.Representation.Representations[0].Items
    n = round((s["x1"] - s["x0"]) / g["rib"]["s"]) + 1
    assert len(solids) >= 1 + 2 * n + 4                                              # topping, ribs each way, four quarter heads
    lo, hi = box(e)
    assert lo[:2] == pytest.approx([s["x0"], s["y0"]], abs=1e-3) and hi[:2] == pytest.approx([s["x1"], s["y1"]], abs=1e-3)


# ------------------------------------------------------------------------------------------------ writing the file
def test_the_file_reads_back_with_the_same_elements(res, tmp_path):
    info = ifc.write(res, str(tmp_path / "m.ifc"))
    assert info["schema"] == "IFC4" and info["entities"]["IfcColumn"] == 144 and len(info["sha256"]) == 64
    back = ifcopenshell.open(str(tmp_path / "m.ifc"))
    assert len(back.by_type("IfcBeam")) == info["entities"]["IfcBeam"]
    assert ifc.validate(back) == []


def test_write_all_adds_the_model_to_the_manifest(piled):                          # noqa: F811
    job, res, out, ids = piled
    from p2s.outputs import write_all
    man = write_all(job, str(out) + "-ifc", drawings=False)
    assert "model.ifc" in man["files"] and man["ifc"]["schema"] == "IFC4" and man["ifc"]["entities"]["IfcPile"] > 0
    assert (Path(str(out) + "-ifc") / "model.ifc").is_file()
    from p2s.outputs import ids as ids_mod
    if ids_mod.AVAILABLE:                                                          # the IDS check, with the piles' concrete grade in it
        assert man["ifc"]["ids"]["failed"] == 0 and man["ifc"]["ids"]["checked"] > 100


def test_the_command_line_exports_and_checks(res, tmp_path, capsys):
    from p2s.__main__ import main
    out = tmp_path / "x.ifc"
    assert main(["ifc", str(SAMPLE_RESULTS), "--out", str(out), "--check"]) == 0
    text = capsys.readouterr().out
    assert "IfcColumn 144" in text and "validation: 0 errors" in text and out.is_file()
    from p2s.outputs import ids as ids_mod
    assert ("IDS: 10 of 10 specifications pass" in text) == ids_mod.AVAILABLE
    assert main(["ifc", str(SAMPLE_RESULTS), "--out", str(tmp_path / "y.ifc"), "--schema", "IFC4X3"]) == 0
