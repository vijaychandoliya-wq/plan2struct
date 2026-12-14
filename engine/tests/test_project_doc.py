"""The project document (project@2): DXF round trips, v1 and v2 inputs giving the same project, and
the errors a bad document reports."""
import copy
import json
import os

import pytest
from pydantic import ValidationError

from conftest import ROOT, SAMPLE
from p2s.doc import PlanGraph, ProjectDoc, doc_from_v1, graph_from_plan, plan_from_graph, project_from_doc, schema
from p2s.ingest.dxf_plan import open_dxf, read_plan
from p2s.project import load, load_project, read_doc

SAMPLES = sorted(d for d in os.listdir(os.path.join(ROOT, "samples")) if os.path.isdir(os.path.join(ROOT, "samples", d)))
FIXTURE_DXF = os.path.join(os.path.dirname(__file__), "fixtures", "giraffe360_demo_residential.dxf")


def _sheets():
    for s in SAMPLES:
        cfg = json.load(open(os.path.join(ROOT, "samples", s, "project.json")))
        for name, fn in cfg["sheets"].items():
            yield os.path.join(ROOT, "samples", s, fn), name, cfg.get("units")
    yield FIXTURE_DXF, None, None


@pytest.mark.parametrize("path,name,units", list(_sheets()), ids=lambda v: os.path.basename(str(v)))
def test_dxf_graph_round_trip_is_exact(path, name, units):
    plan = read_plan(path, name, units=units)
    g = graph_from_plan(plan)
    assert plan_from_graph(g, plan.name) == plan
    again = PlanGraph.model_validate_json(g.model_dump_json())
    assert again == g
    assert len(g.walls) == len(plan.walls)
    assert sum(len(w.openings) for w in plan.walls) == len(g.openings)


def test_graph_shares_nodes_at_junctions():
    plan = load_project(SAMPLE).plans["typical"]
    g = graph_from_plan(plan)
    assert len(g.nodes) < 2 * len(g.walls)          # walls meet: ends are shared, not duplicated


@pytest.mark.parametrize("sample", SAMPLES)
def test_v1_folder_and_v2_document_give_the_same_project(sample, tmp_path):
    folder = os.path.join(ROOT, "samples", sample)
    doc, proj = load(folder)
    f = tmp_path / "building.p2s.json"
    f.write_text(json.dumps(doc.to_json()))
    doc2, proj2 = load(f)
    assert doc2 == doc and proj2 == proj
    (tmp_path / "project.json").write_text(json.dumps(doc.to_json()))      # a v2 folder needs no DXF
    assert load_project(tmp_path) == proj


def test_v2_document_runs_without_drawings(job, tmp_path):
    from p2s.outputs import results_json
    from p2s.pipeline import run
    from test_golden import diff

    (tmp_path / "project.json").write_text(json.dumps(job.doc.to_json()))
    alt = run(str(tmp_path), log=lambda *a: None)
    want, got = (json.loads(json.dumps(results_json.build(j))) for j in (job, alt))
    assert diff(want, got) == []


def _doc() -> dict:
    return copy.deepcopy(_doc.cache)


_doc.cache = read_doc(SAMPLE).to_json()


def _bad(mutate, match):
    d = _doc()
    mutate(d)
    with pytest.raises(ValidationError, match=match):
        ProjectDoc.model_validate(d)


def _first(d, key, sheet="typical"):
    return next(iter(d["sheets"][sheet][key].values()))


def test_document_errors():
    _bad(lambda d: _first(d, "walls").update(a="nowhere"), "unknown node 'nowhere'")
    _bad(lambda d: _first(d, "openings").update(wall="w999"), "unknown wall 'w999'")
    _bad(lambda d: _first(d, "openings").update(end=0.0, start=0.5), "ends .* before it starts")
    _bad(lambda d: _first(d, "openings").update(sill=2.5), "head .* is not above its sill")
    _bad(lambda d: _first(d, "walls").update(t=0), "greater than 0")
    _bad(lambda d: d["levels"].append(dict(d["levels"][-1])), "level names must be unique")
    _bad(lambda d: d["levels"].append({"name": "Foundation", "z": -2, "kind": "floor"}), "added by the engine")
    _bad(lambda d: [lv.update(kind="floor") for lv in d["levels"] if lv["kind"] == "plinth"], "need a plinth")
    _bad(lambda d: d["levels"][1].update(sheet="mezzanine"), "unknown sheet 'mezzanine'")
    _bad(lambda d: d.update(structure_sheet="mezzanine"), "unknown sheet 'mezzanine'")
    _bad(lambda d: d["basis"].update(zone_factor=0.36), "unknown design basis field: zone_factor")
    _bad(lambda d: d.update(colour="red"), "Extra inputs are not permitted")
    _bad(lambda d: d.update(defaults={"footing": "fdn.isolated.sloped"}), "planned, not designed yet")
    _bad(lambda d: d.update(defaults={"slab": "col.rc.tied"}), "is a column type")
    _bad(lambda d: d.update(defaults={"stair": "auto"}), "unknown member family 'stair'")
    _bad(lambda d: d.update(sheets={}), "at least 1 item")


def test_tank_level_must_exist():
    d = _doc()
    d["tank"] = {"rect": [0, 0, 2, 2], "load": 10, "level": "Attic"}
    with pytest.raises(ValidationError, match="unknown level 'Attic'"):
        ProjectDoc.model_validate(d)


def test_loader_errors(tmp_path):
    (tmp_path / "project.json").write_text(json.dumps({"schema": "plan2struct/project@9", "name": "x"}))
    with pytest.raises(ValueError, match="unknown schema"):
        load(tmp_path)
    (tmp_path / "project.json").write_text("{not json")
    with pytest.raises(ValueError, match="not valid JSON"):
        load(tmp_path)
    with pytest.raises(ValueError, match="pass its folder"):
        load(os.path.join(SAMPLE, "project.json"))


def test_problems_flag_openings_past_the_wall_end():
    g = graph_from_plan(read_plan(FIXTURE_DXF))
    assert any("ends" in p and "long" in p for p in g.problems())
    assert graph_from_plan(load_project(SAMPLE).plans["typical"]).problems() == []


def test_document_defaults_and_site_plot():
    doc = read_doc(SAMPLE)
    assert doc.defaults == {"footing": "auto", "column": "col.rc.tied", "beam": "beam.rc", "slab": "auto"}
    d = doc.to_json()
    d["site"] = {"plot": [[0, 0], [20, 0], [20, 30], [0, 30]]}
    proj = project_from_doc(ProjectDoc.model_validate(d))
    assert (proj.plot.x0, proj.plot.y0, proj.plot.x1, proj.plot.y1) == (0, 0, 20, 30)


def test_v1_conversion_reports_bad_basis_before_reading_drawings(tmp_path):
    (tmp_path / "project.json").write_text(json.dumps({"name": "x", "basis": {"zone_factor": 1}, "sheets": {"a": "missing.dxf"},
                                                       "levels": []}))
    with pytest.raises(ValueError, match="unknown design basis field"):
        doc_from_v1(tmp_path)


def test_unreadable_dxf_is_a_value_error(tmp_path):
    p = tmp_path / "junk.dxf"
    p.write_text("hello, this is not a drawing")
    with pytest.raises(ValueError, match="junk.dxf is not a readable DXF file"):
        open_dxf(p)


def test_generated_schema_files_are_current():
    assert schema.stale() == [], "run: python -m p2s schema"


def test_drawn_walls_are_set_on_the_axes_and_skewed_ones_left_out():
    g = PlanGraph.model_validate({
        "nodes": {"n1": {"x": 0, "y": 0}, "n2": {"x": 6, "y": 0.012}, "n3": {"x": 6.01, "y": 4}, "n4": {"x": 9, "y": 7}},
        "walls": {"w1": {"a": "n1", "b": "n2", "t": 0.23}, "w2": {"a": "n2", "b": "n3", "t": 0.23},
                  "w3": {"a": "n3", "b": "n4", "t": 0.23}}})
    plan = plan_from_graph(g, "drawn")
    assert [w.horizontal for w in plan.walls] == [True, False]
    assert plan.walls[0].y1 == plan.walls[0].y2 == 0.006
    assert plan.walls[1].x1 == plan.walls[1].x2 == 6.005
    assert any("not framed" in n and "w3" in n for n in plan.warnings)
