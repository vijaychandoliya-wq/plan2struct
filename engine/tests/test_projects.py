import json
import shutil
import threading
from pathlib import Path

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from p2s import api  # noqa: E402
from p2s.projects import Conflict, Invalid, NotFound, ProjectStore  # noqa: E402

FIXTURES = Path(__file__).resolve().parents[2] / "viewer" / "src" / "draft" / "kernel" / "__fixtures__" / "sample-sheets.json"


@pytest.fixture
def doc():
    return json.loads(FIXTURES.read_text())["docs"]["g4-residential"]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "PROJECTS", tmp_path / "projects")
    return TestClient(api.app)


def test_store_revisions_and_conflicts(tmp_path, doc):
    st = ProjectStore(tmp_path)
    made = st.create(doc)
    pid = made["id"]
    assert made["revision"] == 1
    first = st.get(pid)
    assert first["id"] == pid and first["revision"] == 1 and first["sheets"] == doc["sheets"]

    edited = dict(first, name="Renamed")
    assert st.save(pid, edited)["revision"] == 2
    # a second editor still on revision 1 is refused, and nothing is written
    with pytest.raises(Conflict) as err:
        st.save(pid, dict(first, name="Other"))
    assert err.value.latest == 2
    assert [r["revision"] for r in st.revisions(pid)] == [1, 2]
    assert st.get(pid, 1)["name"] == doc["name"] and st.get(pid)["name"] == "Renamed"
    assert st.list()[0]["id"] == pid

    with pytest.raises(NotFound):
        st.get(pid, 3)
    with pytest.raises(NotFound):
        st.get("../../etc")
    with pytest.raises(Invalid):
        st.save(pid, dict(st.get(pid), id="0123456789ab"))
    with pytest.raises(Invalid):
        st.create({"schema": "plan2struct/project@2", "name": "x", "levels": [], "sheets": {}})
    with pytest.raises(Invalid):
        st.create({"schema": "something/else"})


def test_only_one_of_two_racing_saves_wins(tmp_path, doc):
    st = ProjectStore(tmp_path)
    pid = st.create(doc)["id"]
    base = st.get(pid)
    results = []

    def save(name):
        try:
            results.append(st.save(pid, dict(base, name=name))["revision"])
        except Conflict:
            results.append("conflict")

    ts = [threading.Thread(target=save, args=(f"n{i}",)) for i in range(6)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(results, key=str) == [2] + ["conflict"] * 5


def test_projects_api(client, doc):
    r = client.post("/api/projects", json=doc)
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    got = client.get(f"/api/projects/{pid}").json()
    assert got["revision"] == 1

    r = client.put(f"/api/projects/{pid}", json=dict(got, name="Two"))
    assert r.status_code == 200 and r.json()["revision"] == 2
    r = client.put(f"/api/projects/{pid}", json=dict(got, name="Stale"))
    assert r.status_code == 409 and r.json()["detail"]["latest"] == 2

    assert [x["revision"] for x in client.get(f"/api/projects/{pid}/revisions").json()["revisions"]] == [1, 2]
    assert client.get(f"/api/projects/{pid}/revisions/1").json()["name"] == doc["name"]
    assert client.get("/api/projects").json()["projects"][0]["name"] == "Two"

    assert client.get("/api/projects/zzz").status_code == 404
    assert client.get(f"/api/projects/{pid}/revisions/9").status_code == 404
    assert client.post("/api/projects", content=b"{not json").status_code == 400
    assert client.post("/api/projects", json={"schema": "plan2struct/project@2", "name": ""}).status_code == 400


def test_design_a_saved_revision(client, doc):
    pid = client.post("/api/projects", json=doc).json()["id"]
    r = client.post(f"/api/projects/{pid}/run")
    assert r.status_code == 200, r.text
    j = r.json()
    try:
        assert j["project"] == pid and j["revision"] == 1
        assert j["summary"]["all_pass"]
        assert client.get(j["results"]).status_code == 200
    finally:
        shutil.rmtree(api.JOBS / j["job"], ignore_errors=True)


def test_dxf_underlay(client):
    data = (Path(__file__).resolve().parents[2] / "samples" / "g4-residential" / "typical.dxf").read_bytes()
    r = client.post("/api/underlay/dxf", files={"file": ("typical.dxf", data, "application/dxf")})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["units"] == "mm" and j["paths"] and j["texts"]
    (x0, y0), (x1, y1) = j["bounds"]
    assert 10 < x1 - x0 < 40 and 5 < y1 - y0 < 30          # metres, not millimetres
    assert j["graph"] and j["graph_info"]["walls"] > 5
    assert client.post("/api/underlay/dxf", files={"file": ("x.dxf", b"junk", "application/dxf")}).status_code == 400
    assert client.post("/api/underlay/dxf", files={"file": ("x.sh", data, "text/plain")}).status_code == 400
