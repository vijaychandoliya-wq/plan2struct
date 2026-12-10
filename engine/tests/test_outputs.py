import csv
import json
import os

import ezdxf
import pytest

from p2s.outputs import write_all


@pytest.fixture(scope="module")
def out(job, tmp_path_factory):
    d = tmp_path_factory.mktemp("out")
    write_all(job, str(d))
    return d


def test_files(out):
    man = json.loads((out / "manifest.json").read_text())
    for f in man["files"]:
        assert (out / f).is_file(), f
    assert sum(f.endswith(".dxf") for f in man["files"]) >= 7


def test_project_document_is_written(out, job):
    from p2s.project import load
    man = json.loads((out / "manifest.json").read_text())
    assert "project.p2s.json" in man["files"]
    doc, proj = load(out / "project.p2s.json")
    assert doc == job.doc and proj == job.project


def test_results_json(out):
    doc = json.loads((out / "results.json").read_text())
    assert doc["schema"] == "plan2struct/results@2"
    for k in ("project", "columns", "beams", "slabs", "footings", "analysis", "model3d", "notes", "limitations",
              "schedules", "quantities"):
        assert k in doc
    m3 = doc["model3d"]
    assert all(len(md["disp"]) == len(m3["nodes"]) for md in m3["modes"])


def test_bbs_and_boq_consistent(out):
    rows = list(csv.DictReader(open(out / "bbs.csv")))
    total = sum(float(r["kg"]) for r in rows)
    for r in rows[:200]:
        assert float(r["kg"]) == pytest.approx(float(r["total_m"]) * int(r["dia"]) ** 2 / 162, rel=0.01, abs=0.02)
    doc = json.loads((out / "results.json").read_text())
    q = doc["quantities"]
    assert q["steel_kg"] == pytest.approx(total, rel=1e-3)
    assert 60 < q["kg_per_m3"] < 160              # plausible for an RC frame building


def test_dxf_audit(out):
    for p in sorted((out / "drawings").glob("*.dxf")):
        doc = ezdxf.readfile(p)
        assert not doc.audit().errors, p.name
        dims = doc.modelspace().query("DIMENSION")
        assert all(1000 <= d.get_measurement() <= 40000 for d in dims)
