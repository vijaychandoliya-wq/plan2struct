import os

import pytest

from conftest import SAMPLE
from p2s.ingest.dxf_plan import read_plan
from p2s.project import load_project


def test_typical_sheet_walls_and_labels():
    plan = read_plan(os.path.join(SAMPLE, "typical.dxf"), "typical")
    # face lines are paired into centre-line runs and collinear pieces joined across openings
    assert len(plan.walls) == 14
    assert sum(w.length for w in plan.walls) == pytest.approx(133.0, abs=0.01)
    assert {w.t for w in plan.walls} == {0.115, 0.23}
    front = next(w for w in plan.walls if w.horizontal and w.y1 == 0.0)
    assert (front.x1, front.x2) == (0.0, 16.0) and len(front.openings) == 5
    assert all(0.09 <= w.t <= 0.40 for w in plan.walls)
    assert all(w.horizontal or abs(w.x1 - w.x2) < 1e-6 for w in plan.walls)        # orthogonal walls
    assert sum(len(w.openings) for w in plan.walls) > 10
    texts = " ".join(l.text.upper() for l in plan.labels)
    assert "BEDROOM" in texts and "KITCHEN" in texts
    assert not plan.warnings


def test_project_levels():
    p = load_project(SAMPLE)
    names = [lv.name for lv in p.levels]
    assert names[0] == "Foundation" and names[-1] == "Terrace"
    assert p.level("Foundation").z == -p.basis.foundation_depth
    assert p.basis.sbc == 200.0
