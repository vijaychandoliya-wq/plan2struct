"""Beam-column joint shear, IS 13920 cl 9 (phase F2).

The pure formulae are checked against hand arithmetic; the whole run against a recomputation from the beam
records, and against the loop that grows a failing column.
"""
import copy
import json
import math
from pathlib import Path

import pytest

from p2s.codes import is13920
from p2s.design import joints
from p2s.doc import ProjectDoc
from p2s.frame import frame

SAMPLE_DOC = Path(__file__).resolve().parents[2] / "viewer" / "public" / "sample" / "project.json"
FCK, FY = 25.0, 500.0


def beam(b=230.0, top=942.0, bot=603.0, cap_hog=80.0, cap_sag=55.0):
    """A beam record with what the joint check reads: width, steel at the supports and the moment capacities."""
    return {"b": b, "prov": {"top_L": top, "top_R": top, "bot": bot},
            "cap": {"L": [cap_hog, cap_sag], "R": [cap_hog, cap_sag]}, "ends": ["rigid", "rigid"]}


# ------------------------------------------------------------------------------------------ the code's numbers
def test_the_strength_coefficient_follows_the_confined_faces():
    assert is13920.joint_shear_coefficient(4) == 1.5
    assert is13920.joint_shear_coefficient(3) == 1.2
    assert is13920.joint_shear_coefficient(2, opposite=True) == 1.2
    assert is13920.joint_shear_coefficient(2) == 1.0
    assert is13920.joint_shear_coefficient(1) == 1.0
    assert is13920.joint_shear_coefficient(0) == 1.0


def test_effective_width_and_strength():
    assert is13920.joint_effective_width(450, 230, 450) == 450          # the column's breadth is the limit
    assert is13920.joint_effective_width(600, 230, 300) == 530          # beam plus column depth is
    vc = is13920.joint_shear_strength(FCK, 450, 450, 0)
    assert vc == pytest.approx(1.0 * math.sqrt(25) * 450 * 450)
    assert is13920.joint_shear_strength(FCK, 450, 450, 4) == pytest.approx(1.5 * vc)


def test_a_beam_confines_a_face_it_covers_three_quarters_of():
    assert joints.confined(beam(b=300), 400)            # exactly 3/4
    assert not joints.confined(beam(b=299), 400)
    assert not joints.confined(None, 400)


# ------------------------------------------------------------------------------------------ one joint by hand
def test_an_interior_joint_by_hand():
    left, right = beam(top=942, bot=603, cap_hog=80, cap_sag=55), beam(top=603, bot=402, cap_hog=60, cap_sag=40)
    h, wj, bc = 3000.0, 450.0, 450.0
    r = joints.joint_shear(FCK, FY, left, right, wj, bc, h, faces=2, opposite=True)
    # sway one way: the left beam hogs (its right-end top bars pull), the right beam sags (its bottom bars pull)
    one = 1.25 * FY * (left["prov"]["top_R"] + right["prov"]["bot"])
    # the other way: left sags, right hogs
    other = 1.25 * FY * (left["prov"]["bot"] + right["prov"]["top_L"])
    assert one > other and r["sway"] == "hog left, sag right"
    v_col = 1.4 * (80 + 40) * 1e6 / h
    assert r["Vj"] == pytest.approx((one - v_col) / 1e3, rel=1e-12)
    assert r["Vcol"] == pytest.approx(v_col / 1e3, rel=1e-12)
    bj = min(bc, 230 + wj)
    assert r["bj"] == bj and r["Aej"] == bj * wj
    assert r["Vc"] == pytest.approx(1.2 * math.sqrt(FCK) * bj * wj / 1e3, rel=1e-12)
    assert r["ratio"] == pytest.approx(r["Vj"] / r["Vc"]) and r["ok"] == (r["ratio"] <= 1.0)


def test_an_exterior_joint_takes_the_more_heavily_reinforced_face():
    # one beam only: either its top or its bottom bars pull, whichever is more
    r = joints.joint_shear(FCK, FY, beam(top=942, bot=603, cap_hog=80, cap_sag=55), None, 450, 450, 3000, faces=1)
    assert r["T"] == pytest.approx(1.25 * FY * 942 / 1e3)
    assert r["Vcol"] == pytest.approx(1.4 * 80 * 1e6 / 3000 / 1e3)
    r2 = joints.joint_shear(FCK, FY, beam(top=402, bot=603), None, 450, 450, 3000, faces=1)
    assert r2["T"] == pytest.approx(1.25 * FY * 603 / 1e3)


def test_a_pinned_beam_pulls_nothing_and_no_beam_means_no_check():
    pinned = joints.joint_shear(FCK, FY, beam(), beam(), 450, 450, 3000, 2, at_left="pinned", at_right="pinned")
    assert pinned is None
    one = joints.joint_shear(FCK, FY, beam(), beam(), 450, 450, 3000, 2, at_left="pinned", at_right="rigid", opposite=False)
    both = joints.joint_shear(FCK, FY, beam(), beam(), 450, 450, 3000, 2, opposite=False)
    assert one["T"] < both["T"]
    assert joints.joint_shear(FCK, FY, None, None, 450, 450, 3000, 0) is None


def test_the_column_shear_reduces_the_joint_shear():
    tall = joints.joint_shear(FCK, FY, beam(), beam(), 450, 450, 6000, 2)
    short = joints.joint_shear(FCK, FY, beam(), beam(), 450, 450, 2500, 2)
    assert tall["Vj"] > short["Vj"] > 0
    assert tall["T"] == pytest.approx(short["T"])


# ------------------------------------------------------------------------------------------ growing the column
def _pair(b):
    return {"X": (beam(b=b, top=1257, bot=942), beam(b=b, top=1257, bot=942)), "Y": (None, None)}


def test_the_grown_size_passes_and_is_the_smallest_step_that_does():
    at = _pair(230)
    r0 = joints.joint_shear(FCK, FY, *at["X"], 300, 450, 3000, 0)
    assert not r0["ok"]
    nb, nd = joints.grow_for_joint(FCK, FY, at, 300, 450, 3000)
    assert (nb, nd) != (300, 450) and nb >= 300 and nd >= 450
    assert joints.joint_shear(FCK, FY, *at["X"], nb, nd, 3000, 0)["ok"]
    # the smaller dimension grows first, a step at a time, so the last step is what made it pass
    assert (nb - 300) % 50 == 0 and (nd - 450) % 50 == 0 and nb <= nd + 50
    prev = (nb - 50, nd) if nb - 300 > nd - 450 - 150 and nb > 300 and nb - 50 <= nd else (nb, nd - 50)
    assert not joints.joint_shear(FCK, FY, *at["X"], *prev, 3000, 0)["ok"]


def test_a_larger_column_can_lose_a_confined_face_and_the_search_allows_for_it():
    # 300 mm beams on a 400 mm column cover exactly 3/4 of the face: confined, coefficient 1.2 (opposite faces).
    # A 450 mm column is no longer confined by them (needs 337.5), so the coefficient falls to 1.0.
    at = {"X": (beam(b=300, top=1257, bot=942), beam(b=300, top=1257, bot=942)), "Y": (None, None)}
    small = joints.joint_shear(FCK, FY, *at["X"], 400, 400, 3000, 2, opposite=True)
    assert small["coef"] == 1.2
    nb, nd = joints.grow_for_joint(FCK, FY, at, 400, 400, 3000)
    conf = [joints.confined(bd, nd) for bd in at["X"]]
    r = joints.joint_shear(FCK, FY, *at["X"], nb, nd, 3000, sum(conf), opposite=all(conf))
    assert r["ok"]
    if not all(conf):
        assert r["coef"] == 1.0


def test_fixed_dimensions_do_not_grow_and_an_impossible_joint_returns_none():
    at = _pair(230)
    nb, nd = joints.grow_for_joint(FCK, FY, at, 500, 450, 3000, fixed=("b",))
    assert nb == 500 and nd > 450
    assert joints.grow_for_joint(FCK, FY, at, 300, 450, 3000, fixed=("b", "d")) is None
    huge = {"X": (beam(top=60000, bot=60000), beam(top=60000, bot=60000)), "Y": (None, None)}
    assert joints.grow_for_joint(FCK, FY, huge, 300, 450, 3000) is None


# ------------------------------------------------------------------------------------------ the whole run
def _run_sample(edit=None, tmp=None):
    import os
    import tempfile
    from p2s.pipeline import run
    doc = ProjectDoc.model_validate(json.loads(SAMPLE_DOC.read_text()))
    st, _ = frame(doc)
    d = doc.model_copy(update={"structure": st}).to_json()
    if edit:
        edit(d["structure"])
    folder = Path(tmp or tempfile.mkdtemp())
    f = folder / "doc.json"
    f.write_text(json.dumps(d))
    return run(str(f), log=lambda *a: None)


@pytest.fixture(scope="module")
def job():
    return _run_sample()


def test_every_joint_of_the_sample_is_checked_and_passes(job):
    rows = [r for cd in job.columns.values() for r in cd.get("joint_shear", ())]
    assert len(rows) > 100
    assert all(r["ok"] and r["ratio"] <= 1.0 for r in rows)
    assert all(cd["status"] == "ok" for cd in job.columns.values())
    assert job.history[-1]["changes"] == []
    # every check line is on the storey below the joint, and says so
    for cd in job.columns.values():
        lines = [c["text"] for c in cd["checks"] if "beam-column joint" in c["text"]]
        assert len(lines) == len(cd.get("joint_shear", ()))
        assert all("IS 13920 cl 9" in t for t in lines)


def test_the_sample_joint_shear_matches_a_recomputation_from_the_beam_designs(job):
    fy, fck = job.project.basis.fy, job.project.basis.fck_column
    cols = {c.id: c for c in job.scheme.columns}
    names = [lv.name for lv in job.model.levels]
    checked = 0
    for cd in job.columns.values():
        for r in cd.get("joint_shear", ()):
            lname, cid = r["joint"].split(":")
            c = cols[cid]
            horiz = r["dir"] == "X"
            left = right = None
            for key, bd in job.beams.items():
                if not key.startswith(lname + ":") or (abs(bd["y1"] - bd["y2"]) < 1e-6) != horiz:
                    continue
                if abs(bd["x1"] - c.x) < 0.01 and abs(bd["y1"] - c.y) < 0.01:
                    right = bd
                elif abs(bd["x2"] - c.x) < 0.01 and abs(bd["y2"] - c.y) < 0.01:
                    left = bd
            tl = 1.25 * fy * ((left["prov"]["top_R"] if left else 0), )[0]
            bl = 1.25 * fy * (left["prov"]["bot"] if left else 0)
            tr = 1.25 * fy * (right["prov"]["top_L"] if right else 0)
            br = 1.25 * fy * (right["prov"]["bot"] if right else 0)
            want = max(tl + br, bl + tr) / 1e3
            assert r["T"] == pytest.approx(want, rel=1e-9), r["joint"]
            assert r["Vc"] == pytest.approx(r["coef"] * math.sqrt(fck) * r["Aej"] / 1e3, rel=1e-9)
            assert r["Vj"] < r["T"]
            checked += 1
    assert checked > 100


def test_a_fixed_small_column_under_heavy_beams_fails_with_the_joint_named(tmp_path):
    def fix(st):
        # C9 (an interior column) is fixed at the code minimum while the beams stay Auto
        st["columns"]["C9"]["b"], st["columns"]["C9"]["d"] = 0.3, 0.3
        st["columns"]["C9"]["params"] = {"b": 0.3, "d": 0.3}
    job = _run_sample(fix, tmp_path)
    cd = [c for k, c in job.columns.items() if c["id"] == "C9"]
    texts = [c["text"] for s in cd for c in s["checks"] if "beam-column joint" in c["text"] and not c["ok"]]
    assert texts, "a fixed 300 x 300 interior column should not clear every joint"
    assert all(s["status"] == "fail" for s in cd if any("beam-column joint" in c["text"] and not c["ok"] for c in s["checks"]))
    c9 = next(c for c in job.scheme.columns if c.id == "C9")
    assert (c9.b, c9.d) == (0.3, 0.3)                     # a fixed size is never grown


def test_the_results_carry_the_joint_checks(job):
    from p2s.outputs import results_json
    r = json.loads(json.dumps(results_json.build(job)))
    assert len(r["joint_shear"]) == sum(len(cd.get("joint_shear", ())) for cd in job.columns.values())
    assert r["limits"]["joint_shear_ratio"] == 1.0
    col = next(c for c in r["columns"] if any("joint_shear" in s for s in c["storeys"]))
    st = next(s for s in col["storeys"] if "joint_shear" in s)
    assert {"Vj", "Vc", "ratio", "faces", "coef", "bj", "wj", "dir", "level"} <= set(st["joint_shear"][0])


def test_switching_the_check_off_leaves_the_joints_unchecked_and_the_columns_smaller(job, tmp_path):
    from p2s.pipeline import run
    doc = ProjectDoc.model_validate(json.loads(SAMPLE_DOC.read_text()))
    st, _ = frame(doc)
    d = doc.model_copy(update={"structure": st}).to_json()
    d["basis"]["joint_shear"] = False
    f = tmp_path / "off.json"
    f.write_text(json.dumps(d))
    off = run(str(f), log=lambda *a: None)
    assert not any("joint_shear" in cd for cd in off.columns.values())
    assert not any("beam-column joint" in c["text"] for cd in off.columns.values() for c in cd["checks"])
    assert any(n["code"] == "JOINT-OFF" for n in off.notes) and not any(n["code"] == "JOINT-OFF" for n in job.notes)
    on_area = {c.id: c.b * c.d for c in job.scheme.columns}
    off_area = {c.id: c.b * c.d for c in off.scheme.columns}
    assert all(off_area[k] <= on_area[k] + 1e-12 for k in on_area)
    assert sum(on_area.values()) > 1.2 * sum(off_area.values())                   # the check is what makes the columns grow
    assert len(off.history) < len(job.history) and not off.history[-1]["changes"]
