"""Project setup without a project.json: sheet detection, the form-to-config mapping and the web endpoints."""
import json
import os
import shutil

import pytest

from conftest import SAMPLE
from p2s.project import load_project
from p2s.setup_project import build_config, inspect_sheets

SAMPLE_JSON = json.load(open(os.path.join(SAMPLE, "project.json")))
DXFS = sorted(f for f in os.listdir(SAMPLE) if f.endswith(".dxf"))


def answers(**over):
    a = {"name": "Sample", "plinth_sheet": "stilt", "floor_sheet": "typical", "roof_sheet": "terrace",
         "floors": 4, "storey": 3.0, "parapet": 1.0, "zone": "III", "soil": 2, "sbc": 200.0,
         "tank": {"rect": [6.5, 0.0, 9.5, 4.5], "load": 7.5}}
    a.update(over)
    return a


@pytest.fixture
def folder(tmp_path):
    for f in DXFS:
        shutil.copy(os.path.join(SAMPLE, f), tmp_path / f)
    return str(tmp_path)


def test_inspect_guesses_each_sheet_level():
    info = inspect_sheets(SAMPLE)
    assert {s["name"]: s["role"] for s in info["sheets"]} == {"stilt": "plinth", "typical": "typical", "terrace": "roof"}
    assert info["suggested"] == {"plinth_sheet": "stilt", "floor_sheet": "typical", "roof_sheet": "terrace"}
    assert info["warnings"] == []
    assert info["limits"]["floors"] == [0, 10]


def test_form_reproduces_the_sample_settings(folder):
    cfg = build_config(answers(), folder)
    assert cfg["levels"] == SAMPLE_JSON["levels"]
    assert cfg["sheets"] == SAMPLE_JSON["sheets"]
    assert cfg["structure_sheet"] == SAMPLE_JSON["structure_sheet"]
    assert cfg["parapet_height"] == SAMPLE_JSON["parapet_height"]
    assert cfg["tank"]["rect"] == SAMPLE_JSON["tank"]["rect"]
    assert cfg["tank"]["load"] == SAMPLE_JSON["tank"]["load"]
    for k in ("zone", "soil", "sbc", "fy", "fck_column", "fck_beam", "fck_slab", "fck_footing"):
        assert cfg["basis"][k] == SAMPLE_JSON["basis"][k], k


def test_written_config_loads_in_the_engine(folder):
    cfg = build_config(answers(), folder)
    with open(os.path.join(folder, "project.json"), "w") as fh:
        json.dump(cfg, fh)
    p = load_project(folder)
    assert [lv.name for lv in p.levels] == ["Foundation"] + [lv["name"] for lv in SAMPLE_JSON["levels"]]
    assert p.basis.sbc == 200.0
    assert p.tank is not None and p.plot is not None


def test_no_tank_when_not_given(folder):
    assert "tank" not in build_config(answers(tank=None), folder)


def test_single_plan_can_serve_every_level(folder):
    cfg = build_config(answers(plinth_sheet="typical", roof_sheet="typical"), folder)
    assert {lv["sheet_above"] for lv in cfg["levels"]} == {"typical"}


@pytest.mark.parametrize("over, msg", [
    ({"floors": -1}, "number of typical floors"),
    ({"floors": 11}, "number of typical floors"),
    ({"storey": 9}, "storey height"),
    ({"sbc": 5}, "safe bearing capacity"),
    ({"sbc": float("nan")}, "safe bearing capacity"),
    ({"zone": "VI"}, "seismic zone"),
    ({"soil": 4}, "soil type"),
    ({"floor_sheet": "nope"}, "typical floor plan"),
    ({"tank": {"rect": [6, 0, 5, 4], "load": 7.5}}, "x1 > x0"),
    ({"tank": {"rect": [6, 0, 9, 4], "load": 500}}, "tank load"),
])
def test_bad_answers_are_refused(folder, over, msg):
    with pytest.raises(ValueError, match=msg):
        build_config(answers(**over), folder)


def test_unreadable_upload_is_refused(tmp_path):
    (tmp_path / "broken.dxf").write_bytes(b"not a drawing")
    with pytest.raises(ValueError, match="broken.dxf"):
        inspect_sheets(str(tmp_path))


def test_api_setup_flow_reproduces_the_sample(job):
    sample = job
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from p2s import api

    client = TestClient(api.app)
    files = [("files", (f, open(os.path.join(SAMPLE, f), "rb").read(), "application/dxf")) for f in DXFS]
    r = client.post("/api/setup/sheets", files=files)
    assert r.status_code == 200, r.text
    info = r.json()
    job = info["job"]
    try:
        assert {s["name"]: s["role"] for s in info["sheets"]}["stilt"] == "plinth"
        bad = client.post("/api/setup/run", json={"job": job, "answers": answers(floors=-1)})
        assert bad.status_code == 400
        r = client.post("/api/setup/run", json={"job": job, "answers": answers()})
        assert r.status_code == 200, r.text
        summary = r.json()["summary"]
        assert summary["all_pass"]
        assert summary["iterations"] == len(sample.history)        # the same loop as the sample run from its folder
    finally:
        shutil.rmtree(api.JOBS / job, ignore_errors=True)


def test_api_setup_refuses_non_dxf():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from p2s import api

    client = TestClient(api.app)
    r = client.post("/api/setup/sheets", files=[("files", ("notes.txt", b"hello", "text/plain"))])
    assert r.status_code == 400


def test_api_run_without_project_json_points_to_the_form():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from p2s import api

    client = TestClient(api.app)
    files = [("files", (f, open(os.path.join(SAMPLE, f), "rb").read(), "application/dxf")) for f in DXFS]
    r = client.post("/api/run", files=files)
    assert r.status_code == 400
    assert "setup form" in r.json()["detail"]
