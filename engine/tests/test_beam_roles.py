"""Beam roles and torsion labels (phase F2): plinth, spandrel, tie, floor; equilibrium and compatibility torsion."""
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from p2s.design import roles
from p2s.doc import ProjectDoc
from p2s.frame import frame

SAMPLE_DOC = Path(__file__).resolve().parents[2] / "viewer" / "public" / "sample" / "project.json"


def _run(edit=None):
    from p2s.pipeline import run
    doc = ProjectDoc.model_validate(json.loads(SAMPLE_DOC.read_text()))
    st, _ = frame(doc)
    d = doc.model_copy(update={"structure": st}).to_json()
    if edit:
        edit(d["structure"])
    f = Path(tempfile.mkdtemp()) / "doc.json"
    f.write_text(json.dumps(d))
    return run(str(f), log=lambda *a: None)


@pytest.fixture(scope="module")
def base():
    return _run()


# ------------------------------------------------------------------------------------------ the rule, on stubs
def _beam(group="floor", role="auto", horizontal=True, bid="B1"):
    # a horizontal beam from (0, 4) to (4, 4), or the vertical one from (4, 0) to (4, 4)
    return SimpleNamespace(id=bid, group=group, role=role, horizontal=horizontal,
                           x1=0.0 if horizontal else 4.0, y1=4.0 if horizontal else 0.0,
                           x2=4.0, y2=4.0)


def _panel(x0, y0, x1, y1, kind="slab", support=None):
    return SimpleNamespace(x0=x0, y0=y0, x1=x1, y1=y1, kind=kind, support_beam=support)


def test_a_beam_with_a_panel_on_one_side_only_is_a_spandrel():
    below = _panel(0, 0, 4, 4)
    above = _panel(0, 4, 4, 8)
    assert roles.resolve(_beam(), [below])[0] == "spandrel"
    assert roles.resolve(_beam(), [above])[0] == "spandrel"
    assert roles.resolve(_beam(), [below, above])[0] == "floor"
    assert roles.resolve(_beam(), [])[0] == "floor"                    # no slab at all: nothing to edge


def test_a_stair_or_lift_well_is_a_panel_so_a_beam_beside_one_is_not_a_spandrel():
    assert roles.resolve(_beam(), [_panel(0, 0, 4, 4), _panel(0, 4, 4, 8, kind="lift")])[0] == "floor"


def test_a_beam_a_balcony_hangs_on_is_a_spandrel_even_with_slab_on_both_sides():
    both = [_panel(0, 0, 4, 4), _panel(0, 4, 4, 8)]
    assert roles.resolve(_beam(), both, hung=True)[0] == "spandrel"
    cant = _panel(0, 4, 4, 5.2, kind="cantilever", support="B1")
    assert roles.resolve(_beam(), [_panel(0, 0, 4, 4), cant])[0] == "spandrel"


def test_the_user_can_set_a_role_and_the_plinth_level_is_plinth():
    both = [_panel(0, 0, 4, 4), _panel(0, 4, 4, 8)]
    assert roles.resolve(_beam(role="tie"), both) == ("tie", "set by the user")
    assert roles.resolve(_beam(role="spandrel"), both)[0] == "spandrel"
    assert roles.resolve(_beam(group="plinth"), both)[0] == "plinth"
    assert roles.resolve(_beam(group="plinth", role="tie"), both)[0] == "tie"
    assert roles.resolve(_beam(role="floor"), [_panel(0, 0, 4, 4)])[0] == "spandrel"      # floor means unset


def test_the_vertical_beam_is_read_the_same_way():
    left, right = _panel(0, 0, 4, 4), _panel(4, 0, 8, 4)
    v = _beam(horizontal=False)
    assert roles.resolve(v, [left])[0] == "spandrel"
    assert roles.resolve(v, [left, right])[0] == "floor"


# ------------------------------------------------------------------------------------------ the sample
def test_the_sample_roles_follow_the_floor_plate(base):
    rows = list(base.beams.values())
    assert {r["role"] for r in rows} == {"plinth", "spandrel", "floor"}
    assert all(r["role"] == "plinth" for r in rows if r["group"] == "plinth")
    by_id = {}
    for r in rows:
        by_id.setdefault(r["id"], set()).add(r["role"])
    assert all(len(v) == 1 for v in by_id.values()), "a beam is the same role on every level"
    spandrels = {i for i, v in by_id.items() if v == {"spandrel"}}
    # the beams on the north edge (y = 12) of the plan are spandrels, an inner beam is not
    north = [bm.id for bm in base.scheme.beams if bm.group == "floor" and abs(bm.y1 - 12.0) < 1e-6 and abs(bm.y2 - 12.0) < 1e-6]
    assert north and set(north) <= spandrels
    inner = [bm.id for bm in base.scheme.beams if bm.group == "floor" and abs(bm.y1 - 8.0) < 1e-6 and abs(bm.y2 - 8.0) < 1e-6]
    assert inner and not (set(inner) & spandrels)


def test_the_results_carry_the_role_and_why(base):
    from p2s.outputs import results_json
    r = json.loads(json.dumps(results_json.build(base)))
    by = {b["id"]: b["classification"] for b in r["beams"]}
    assert {c["role"] for c in by.values()} == {"plinth", "spandrel", "floor"}
    spandrel = next(c for c in by.values() if c["role"] == "spandrel")
    assert spandrel["role_why"] in ("edges the floor plate", "carries a balcony slab")


def test_compatibility_torsion_is_labelled_as_such(base):
    rows = [r for r in base.beams.values() if r["torsion"]]
    assert rows and all(r["torsion_kind"] == "compatibility" for r in rows)
    for r in rows:
        line = next(c["text"] for c in r["checks"] if c["text"].startswith("torsion Tu"))
        assert "compatibility" in line and "0.10 GJ" in line and "cl 41" in line
    assert all(r["torsion_kind"] is None for r in base.beams.values() if not r["torsion"])


# ------------------------------------------------------------------------------------------ roles that are set
def test_a_tie_has_no_flange(base):
    flanged = next(r for r in base.beams.values() if r["role"] == "floor" and r["flange"] and r["level"] == "Second")
    bid = flanged["id"]
    job = _run(lambda st: st["beams"][bid].update(params={"role": "tie"}))
    rows = [r for r in job.beams.values() if r["id"] == bid]
    assert rows and all(r["role"] == "tie" and r["flange"] is None for r in rows)
    assert all(r["role_why"] == "set by the user" for r in rows)
    mid = lambda j: next(r for r in j.beams.values() if r["key"] == flanged["key"])["req"]["bot"]
    assert mid(job) >= mid(base) - 1e-6                       # losing the flange never lowers the steel


def test_a_role_set_to_spandrel_overrides_the_position(base):
    inner = next(bm.id for bm in base.scheme.beams if bm.group == "floor" and abs(bm.y1 - 8.0) < 1e-6 and abs(bm.y2 - 8.0) < 1e-6)
    job = _run(lambda st: st["beams"][inner].update(params={"role": "spandrel"}))
    assert {r["role"] for r in job.beams.values() if r["id"] == inner} == {"spandrel"}


# ------------------------------------------------------------------------------------------ equilibrium torsion
def _hang_a_balcony(st):
    """CS1 widened past the slabs behind it, which are removed under it, so nothing takes its moment but the beams."""
    st["slabs"]["CS1"].update(x0=0.4, x1=9.0)
    for k in [k for k, v in st["slabs"].items()
              if abs(v["y0"]) < 1e-6 and v["kind"] == "slab" and v["x0"] >= 3.0 and v["x1"] <= 9.0]:
        del st["slabs"][k]


@pytest.fixture(scope="module")
def hung():
    return _run(_hang_a_balcony)


def test_a_balcony_without_a_back_span_puts_equilibrium_torsion_on_its_beams(hung, base):
    assert not base.model.eq_torque, "the sample's balconies have back-spans"
    assert hung.model.eq_torque
    # the line torque is the cantilever's moment at the support: w l^2 / 2 plus the parapet at the tip
    row = next(p for p in hung.model.panel_loads if p["panel"] == "CS1" and p["level"] == "First")
    mt = row["dead"] * row["projection"] ** 2 / 2 + row["parapet"] * row["projection"]
    assert max(hung.model.eq_torque.values()) == pytest.approx(mt, rel=1e-9)
    eq_rows = [r for r in hung.beams.values() if r["torsion_kind"] == "equilibrium"]
    assert eq_rows
    for r in eq_rows:
        line = next(c["text"] for c in r["checks"] if c["text"].startswith("torsion Tu"))
        assert "equilibrium torsion" in line and "back-span" in line
        assert r["role"] == "spandrel" and r["role_why"] == "carries a balcony slab"
        assert r["Tu"] > 0 and r["torsion"]


def test_the_balcony_scenario_converges_with_every_member_passing(hung):
    assert hung.history[-1]["changes"] == []
    assert hung.history[-1]["fails"] == {"beams": 0, "columns": 0, "slabs": 0}
