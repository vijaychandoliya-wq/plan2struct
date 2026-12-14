"""A third-party demo drawing (tests/fixtures): unitless, drawn in inches, walls as closed outlines on layer 'Walls'.

The reader must use the drawing's units and accept walls that wobble a little; the setup form must detect the
units; and a drawing the engine cannot frame must stop with a message rather than a server error."""
import json
import os
import shutil

import pytest

from p2s.ingest.dxf_plan import read_plan
from p2s.setup_project import build_config, inspect_sheets

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")
DEMO_FILE = "giraffe360_demo_residential.dxf"
DEMO = os.path.join(FIXTURES, DEMO_FILE)
SHEET = "giraffe360_demo_residential"


def answers(**over):
    a = {"name": "Demo", "plinth_sheet": SHEET, "floor_sheet": SHEET, "roof_sheet": SHEET,
         "floors": 0, "storey": 3.0, "parapet": 1.0, "zone": "III", "soil": 2, "sbc": 150.0, "units": "in"}
    a.update(over)
    return a


@pytest.fixture
def demo_folder(tmp_path):
    shutil.copy(DEMO, tmp_path / DEMO_FILE)
    return str(tmp_path)


def test_reader_uses_the_units_it_is_given():
    inches = read_plan(DEMO, "demo", units="in")
    assert inches.warnings == []
    assert len(inches.walls) >= 9
    assert sum(w.length for w in inches.walls) > 40
    # the file's header says no units, so millimetres reads the whole plan about 1000 times too small
    assert sum(w.length for w in read_plan(DEMO, "demo", units="mm").walls) < 5


def test_reader_refuses_unknown_units():
    with pytest.raises(ValueError, match="drawing units"):
        read_plan(DEMO, "demo", units="furlongs")


def test_setup_detects_feet_and_inch_drawing(demo_folder):
    info = inspect_sheets(demo_folder)
    assert info["units"]["value"] == "in"
    assert "feet and inches" in info["units"]["reason"]
    assert info["sheets"][0]["walls"] >= 9
    assert info["warnings"] == []


def test_setup_writes_the_chosen_units_and_refuses_others(demo_folder):
    assert build_config(answers(), demo_folder)["units"] == "in"
    assert "units" not in build_config(answers(units=None), demo_folder)
    with pytest.raises(ValueError, match="drawing units"):
        build_config(answers(units="furlongs"), demo_folder)


def test_wrong_units_stop_with_a_message(demo_folder):
    from p2s import pipeline

    with open(os.path.join(demo_folder, "project.json"), "w") as fh:
        json.dump(build_config(answers(units="mm"), demo_folder), fh)
    with pytest.raises(ValueError, match="too little to frame a building"):
        pipeline.run(demo_folder, log=lambda *a: None)


def test_single_storey_has_plinth_and_terrace_only(demo_folder):
    cfg = build_config(answers(), demo_folder)
    assert [lv["name"] for lv in cfg["levels"]] == ["Plinth", "Terrace"]


def test_demo_single_storey_designs_and_flags_what_it_does_not_design(demo_folder):
    """The single-storey demo frames and designs. Short wall stubs are flagged, not hidden; a footing is never
    grown past MAX_PAD to chase an uplift it cannot hold (the engine combines such columns, or flags them); and any
    uplift or unsized footing is marked for a combined footing."""
    from p2s import pipeline
    from p2s.design.footings import MAX_PAD

    with open(os.path.join(demo_folder, "project.json"), "w") as fh:
        json.dump(build_config(answers(), demo_folder), fh)
    job = pipeline.run(demo_folder, log=lambda *a: None)
    codes = {n["code"] for n in job.notes}
    assert "SCH-SHORT" in codes
    assert "ITER" not in codes
    assert max(max(f["Bx"], f["By"]) for f in job.footings if f["type"] == "fdn.isolated.pad") <= MAX_PAD + 1e-9
    assert all(f["status"] == "combine" for f in job.footings if f["uplift"] or f["unsized"])


def test_api_reports_the_demo_as_inches_and_designs_it():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from p2s import api

    client = TestClient(api.app)
    with open(DEMO, "rb") as fh:
        r = client.post("/api/setup/sheets", files=[("files", (DEMO_FILE, fh.read(), "application/dxf"))])
    assert r.status_code == 200, r.text
    info = r.json()
    assert info["units"]["value"] == "in"
    try:
        r = client.post("/api/setup/run", json={"job": info["job"], "answers": answers()})
        assert r.status_code == 200, r.text
        summary = r.json()["summary"]
        assert summary["counts"]["columns"] > 0
        assert summary["converged"] is True
    finally:
        shutil.rmtree(api.JOBS / info["job"], ignore_errors=True)
