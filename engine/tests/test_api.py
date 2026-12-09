import shutil

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from p2s import api  # noqa: E402

client = TestClient(api.app)


def test_health_and_samples():
    assert client.get("/api/health").json()["ok"]
    assert "g4-residential" in client.get("/api/samples").json()["samples"]


def test_rejects_bad_uploads():
    r = client.post("/api/run", files=[("files", ("evil.sh", b"rm -rf /", "text/plain"))])
    assert r.status_code == 400
    r = client.post("/api/run", files=[("files", ("plan.dxf", b"0\nEOF\n", "application/dxf"))])
    assert r.status_code == 400 and "project.json" in r.json()["detail"]


def test_unknown_job_and_traversal():
    assert client.get("/api/jobs/zzz/files/results.json").status_code == 404
    assert client.get("/api/jobs/0123456789ab/files/..%2F..%2Fpyproject.toml").status_code == 404


def test_run_sample_end_to_end():
    r = client.post("/api/run-sample/g4-residential")
    assert r.status_code == 200, r.text
    j = r.json()
    try:
        assert j["summary"]["all_pass"]
        assert client.get(j["results"]).status_code == 200
        assert client.get(f"/api/jobs/{j['job']}/files/../input/project.json").status_code == 404
    finally:
        shutil.rmtree(api.JOBS / j["job"], ignore_errors=True)
