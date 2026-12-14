"""Phase G1: the building on soil springs. The footing sizes set the springs (design/soil.base_springs), the frame is analysed
again with them, and the passes repeat until the springs stop moving."""
import copy
import json
import os
from pathlib import Path

import numpy as np
import pytest

from p2s.design import soil
from p2s.doc import ProjectDoc
from p2s.frame import frame
from p2s.model import DesignBasis

SAMPLE = Path(__file__).resolve().parents[2] / "viewer" / "public" / "sample" / "project.json"


def _rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


# ----------------------------------------------------------------------------------------------------- the springs
def test_a_centred_pad_gives_k_a_and_k_i_about_the_column():
    b = DesignBasis(ks=20000.0)
    rec = {"id": "F1", "columns": ["C1"], "column": "C1", "outlines": [_rect(-1.0, -0.75, 1.0, 0.75)]}
    (k,) = soil.base_springs(b, [rec], {"C1": (0.0, 0.0)}).values()
    want = soil.pad_springs(b, 2.0, 1.5)
    assert k[2] == pytest.approx(want[2], rel=1e-9)
    assert k[3] == pytest.approx(want[3], rel=1e-2) and k[4] == pytest.approx(want[4], rel=1e-2)       # midpoint rule on 0.1 m cells
    assert k[0] == k[1] == k[5] == 0.0


def test_a_column_off_the_centre_of_its_pad_adds_the_parallel_axis_term():
    b = DesignBasis(ks=20000.0)
    rec = {"id": "F1", "columns": ["C1"], "column": "C1", "outlines": [_rect(0.0, 0.0, 2.0, 2.0)]}
    on = soil.base_springs(b, [rec], {"C1": (1.0, 1.0)})["C1"]
    off = soil.base_springs(b, [rec], {"C1": (0.4, 1.0)})["C1"]
    A, kk = 4.0, soil.ks_for(b, 2.0)
    assert off[2] == pytest.approx(on[2], rel=1e-9)
    assert off[4] - on[4] == pytest.approx(kk * A * 0.6 ** 2, rel=1e-2)                            # rotation about Y moves with the x offset
    assert off[3] == pytest.approx(on[3], rel=1e-9)


def test_a_raft_is_shared_between_its_columns_and_the_springs_add_up_to_k_times_the_area():
    b = DesignBasis(ks=20000.0)
    cols = {f"C{i}": (4.0 * (i % 3), 4.0 * (i // 3)) for i in range(9)}
    rec = {"id": "R", "columns": list(cols), "column": "C0", "outlines": [_rect(-1.0, -1.0, 9.0, 9.0)]}
    out = soil.base_springs(b, [rec], cols)
    assert set(out) == set(cols)
    assert sum(v[2] for v in out.values()) == pytest.approx(soil.ks_for(b, 10.0) * 100.0, rel=1e-9)
    assert out["C4"][2] == pytest.approx(soil.ks_for(b, 10.0) * 16.0, rel=0.03)                   # the middle column: a 4 x 4 patch
    assert out["C0"][2] == pytest.approx(out["C8"][2]) and out["C2"][2] == pytest.approx(out["C6"][2])   # symmetric


def test_a_strap_footing_gives_each_pad_its_own_springs():
    b = DesignBasis(ks=20000.0)
    rec = {"id": "S", "columns": ["C1", "C2"], "column": "C1", "outlines": [_rect(0, 0, 2, 2), _rect(6, 0, 8.5, 2.5)]}
    out = soil.base_springs(b, [rec], {"C1": (1.0, 1.0), "C2": (7.25, 1.25)})
    assert out["C1"][2] == pytest.approx(soil.ks_for(b, 2.0) * 4.0) and out["C2"][2] == pytest.approx(soil.ks_for(b, 2.5) * 6.25)


def test_springs_agree_within_five_percent_of_the_vertical_stiffness():
    a = {"C1": [0, 0, 1000.0, 0, 0, 0]}
    assert soil.springs_agree(a, {"C1": [0, 0, 1049.0, 0, 0, 0]})
    assert not soil.springs_agree(a, {"C1": [0, 0, 1060.0, 0, 0, 0]})
    assert not soil.springs_agree(None, a) and not soil.springs_agree(a, {"C2": [0, 0, 1.0, 0, 0, 0]})


# ----------------------------------------------------------------------------------------------------- the loop
def _run(tmp_path, springs, name="p"):
    from p2s.outputs import results_json
    from p2s.pipeline import run
    base = ProjectDoc.model_validate(json.loads(SAMPLE.read_text()))
    st, _ = frame(base)
    d = base.model_copy(update={"structure": st}).to_json()
    d["basis"]["soil_springs"] = springs
    f = tmp_path / f"{name}.json"
    f.write_text(json.dumps(d))
    job = run(str(f), log=lambda *a: None)
    return job, json.loads(json.dumps(results_json.build(job)))


@pytest.fixture(scope="module")
def both(tmp_path_factory):
    d = tmp_path_factory.mktemp("loop")
    return _run(d, False, "fixed"), _run(d, True, "soil")


def test_fixed_bases_stay_the_default_and_run_one_pass(both):
    (job, r), _ = both
    assert not job.project.basis.soil_springs
    assert all("pass" not in h for h in r["history"])
    assert not any(n["code"] == "SOIL-SPRING" for n in r["notes"])
    assert not job.model.frame.springs and not job.model.frame.restraints


def test_the_loop_makes_more_than_one_pass_and_stops_when_the_springs_agree(both):
    _, (job, r) = both
    passes = [h["pass"] for h in r["history"]]
    assert passes == sorted(passes) and max(passes) >= 2
    assert [h["iteration"] for h in r["history"]] == list(range(1, len(passes) + 1))             # numbered through the passes
    assert r["summary"]["converged"] and r["summary"]["all_pass"]
    note = next(n for n in r["notes"] if n["code"] == "SOIL-SPRING")
    assert note["severity"] == "info" and "agree" in note["message"]
    # and the springs of the last pass are those of the footings it designed
    cols = {c.id: (c.x, c.y) for c in job.scheme.columns}
    again = soil.base_springs(job.project.basis, job.footings, cols)
    assert soil.springs_agree(again, {c: list(job.model.frame.springs[n]) for c, n in _base_nodes(job).items()})


def _base_nodes(job):
    return {c.id: job.model.node_at[(0, round(c.x, 3), round(c.y, 3))] for c in job.scheme.columns}


def test_the_bases_are_springs_that_hold_sliding_and_twist(both):
    _, (job, _) = both
    f = job.model.frame
    for c, n in _base_nodes(job).items():
        assert n not in f.fixed and f.restraints[n] == (True, True, False, False, False, True)
        assert f.springs[n][2] > 0.0 and f.springs[n][3] > 0.0 and f.springs[n][4] > 0.0
        assert f.reacting(n)[2] and f.is_support(n)


def test_the_building_is_softer_on_springs_and_sheds_base_moment(both):
    (fx, rf), (sp, rs) = both
    assert rs["history"][-1]["T1"] > rf["history"][-1]["T1"] * 1.05                               # a settling base lengthens the period
    from p2s.design.footings import _service

    def base_moment(job):
        tot = 0.0
        for n, sl in job.results.layout.react.items():
            g = _service(job.results, sl)[0][1]                                                       # dead + live, the first service case
            tot += abs(g[3]) + abs(g[4])
        return tot
    assert base_moment(sp) < 0.85 * base_moment(fx)                                               # the columns pass less moment to the footings


def test_a_column_without_a_spring_keeps_a_fixed_base(both):
    from p2s.analysis.build import build_model
    _, (job, _) = both
    first = job.scheme.columns[0].id
    springs = {c.id: [0.0, 0.0, 50000.0, 20000.0, 20000.0, 0.0] for c in job.scheme.columns[1:]}   # the first has none
    m = build_model(job.project, job.scheme, None, springs)
    nodes = _base_nodes(job)
    n0 = nodes[first]
    assert n0 in m.frame.fixed and n0 not in m.frame.springs
    assert all(n in m.frame.springs and n not in m.frame.fixed for c, n in nodes.items() if c != first)


def test_both_solvers_design_the_same_building_on_springs(tmp_path, both):
    from p2s.analysis import frame3d
    if not frame3d.rust_available():
        pytest.skip("p2s_core extension not built")
    out = {}
    old = os.environ.get("P2S_SOLVER")
    try:
        for solver in ("python", "rust"):
            os.environ["P2S_SOLVER"] = solver
            _, r = _run(tmp_path, True, solver)
            out[solver] = r
    finally:
        if old is None:
            os.environ.pop("P2S_SOLVER", None)
        else:
            os.environ["P2S_SOLVER"] = old
    a, b = out["python"], out["rust"]
    assert [h["pass"] for h in a["history"]] == [h["pass"] for h in b["history"]]
    assert [(f["id"], f["type"], f["Bx"], f["By"], f["D"]) for f in a["footings"]] == [(f["id"], f["type"], f["Bx"], f["By"], f["D"]) for f in b["footings"]]
    assert [(c["id"], c["steel"]) for c in a["columns"]] == [(c["id"], c["steel"]) for c in b["columns"]] if "steel" in a["columns"][0] else True
