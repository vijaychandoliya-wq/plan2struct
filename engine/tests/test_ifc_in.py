"""Reading an architect's IFC (ingest/ifc_plan.py, underlay.ifc_underlay, POST /api/underlay/ifc, `p2s ifc-plan`), phase H4.

The files are built with IfcOpenShell's API (tests/ifc_build.py): walls as extruded rectangles placed by a matrix, doors and
windows that fill an opening cut in a wall. The reader gets the geometry from IfcOpenShell's kernel in world coordinates, so a
file turned, moved or in millimetres must read the same as the plain one."""
import math

import pytest

pytest.importorskip("ifcopenshell")

from p2s.doc import PlanGraph                                    # noqa: E402
from p2s.doc.convert import plan_from_graph                       # noqa: E402
from p2s.ingest import ifc_plan                                   # noqa: E402
from p2s.ingest.dxf_plan import read_plan as read_dxf             # noqa: E402
from p2s.outputs import plan_dxf                                  # noqa: E402
from p2s.underlay import ifc_underlay                             # noqa: E402
from tests.ifc_build import Architect                             # noqa: E402


def walls_of(plan):
    """Walls as comparable tuples, whatever the direction they were drawn in."""
    return sorted((round(w.x1, 3), round(w.y1, 3), round(w.x2, 3), round(w.y2, 3), round(w.t, 3),
                   tuple((o.kind, round(o.start, 3), round(o.end, 3), round(o.sill, 3), round(o.head, 3)) for o in w.openings)) for w in plan.walls)


def flat(**kw) -> Architect:
    """A 6 x 4 m room with a door and a window, and a 115 mm partition down the middle, tee-ing into both long walls."""
    a = Architect(**kw)
    a.room(0, 0, 6, 4, name="HALL")
    a.wall(3, 0, 3, 4, 0.115, name="Partition")
    return a


EXPECTED = [
    (0.0, 0.0, 0.0, 4.0, 0.23, ()),
    (0.0, 0.0, 6.0, 0.0, 0.23, (("door", 1.0, 2.0, 0.0, 2.1),)),
    (0.0, 4.0, 6.0, 4.0, 0.23, (("window", 2.1, 3.9, 0.9, 2.1),)),
    (3.0, 0.0, 3.0, 4.0, 0.115, ()),
    (6.0, 0.0, 6.0, 4.0, 0.23, ()),
]


def read(a: Architect, tmp_path, **kw):
    return ifc_plan.read(a.save(tmp_path / "m.ifc"), **kw)


# ------------------------------------------------------------------------------------------------ walls and openings
def test_walls_openings_and_rooms_are_read_in_metres(tmp_path):
    r = read(flat(), tmp_path)
    sp = r.pick()
    assert walls_of(sp.plan) == EXPECTED
    (hall,) = sp.plan.labels
    assert hall.text == "HALL" and 0.0 < hall.x < 6.0 and 0.0 < hall.y < 4.0       # the seed is inside the room
    assert r.rotation == 0.0 and r.shift == (0.0, 0.0) and r.warnings == []


def test_a_wall_drawn_right_to_left_has_its_opening_measured_from_its_left_end(tmp_path):
    plan = read(flat(), tmp_path).pick().plan
    north = next(w for w in plan.walls if w.y1 == 4.0 and w.y2 == 4.0)
    assert north.x1 < north.x2 and north.openings[0].start == 2.1 and north.openings[0].end == 3.9


def test_a_file_in_millimetres_reads_the_same(tmp_path):
    assert walls_of(read(flat(unit="mm"), tmp_path).pick().plan) == EXPECTED


def test_a_building_turned_thirty_degrees_is_squared_up(tmp_path):
    r = read(flat(angle=math.radians(30)), tmp_path)
    assert walls_of(r.pick().plan) == EXPECTED
    assert r.rotation == pytest.approx(-30.0, abs=0.01) and any("turned" in n for n in r.warnings)
    assert 0.0 < r.pick().plan.labels[0].x < 6.0


def test_the_rotation_can_be_switched_off_and_the_walls_are_then_left_out(tmp_path):
    r = read(flat(angle=math.radians(30)), tmp_path, rotate=False)
    assert r.rotation == 0.0 and not r.pick().plan.walls
    assert any("5 walls more than 3 degrees off" in n for n in r.warnings)


def test_a_georeferenced_model_is_moved_to_the_origin(tmp_path):
    r = read(flat(origin=(500000.0, 4000000.0)), tmp_path)
    assert r.shift == (500000.0, 4000000.0)
    xs = [w.x1 for w in r.pick().plan.walls] + [w.x2 for w in r.pick().plan.walls]
    assert min(xs) == pytest.approx(0.0, abs=1e-6) and max(xs) == pytest.approx(6.0, abs=1e-6)
    assert any("from the origin" in n for n in r.warnings)


def test_a_close_model_is_not_moved(tmp_path):
    assert read(flat(origin=(120.0, 80.0)), tmp_path).shift == (0.0, 0.0)


def test_a_plain_opening_with_no_door_reads_as_an_opening(tmp_path):
    a = Architect()
    s, ang = a.wall(0, 0, 6, 0)
    a.wall(6, 0, 6, 4)
    a.hole(s, ang, 3.0, 0.0, 2.0, 0.0, 2.4, name="Arch", filler=False)
    (w,) = [w for w in read(a, tmp_path).pick().plan.walls if w.horizontal]
    assert [(o.kind, o.start, o.end, o.sill, o.head) for o in w.openings] == [("opening", 2.0, 4.0, 0.0, 2.4)]


def test_a_door_that_fills_no_opening_is_found_by_the_wall_it_stands_in(tmp_path):
    a = Architect()
    a.wall(0, 0, 6, 0)
    a.wall(6, 0, 6, 4)
    a.loose(2.0, 0.0, 0.9, 0.0, 2.1, name="Door D9")
    a.loose(4.5, 9.0, 0.9, 0.0, 2.1, name="Stray")                    # in no wall
    r = read(a, tmp_path)
    (w,) = [w for w in r.pick().plan.walls if w.horizontal]
    assert [(o.kind, o.start, o.end) for o in w.openings] == [("door", pytest.approx(1.55, abs=1e-3), pytest.approx(2.45, abs=1e-3))]
    assert any("Stray" in n and "no wall" in n for n in r.warnings)


def test_two_openings_that_overlap_keep_the_first(tmp_path):
    a = Architect()
    s, ang = a.wall(0, 0, 6, 0)
    a.wall(6, 0, 6, 4)
    a.hole(s, ang, 2.0, 0.0, 1.0, 0.0, 2.1, name="D1")
    a.hole(s, ang, 2.4, 0.0, 1.0, 0.0, 2.1, cls="IfcWindow", name="W1")
    (w,) = [w for w in read(a, tmp_path).pick().plan.walls if w.horizontal]
    assert len(w.openings) == 1


def test_walls_the_engine_cannot_take_are_left_out_and_counted(tmp_path):
    a = flat()
    a.wall(10, 0, 10, 0.1, t=0.05, name="Tiny")                        # 0.1 m long
    a.wall(8, 0, 12, 0, h=0.4, name="Parapet")                         # under 0.5 m high
    a.wall(8, 6, 12, 6, t=1.5, name="Pier")                            # thicker than 1 m
    a.wall(0, 8, 4, 12, name="Diagonal")                               # 45 degrees to the axes
    r = read(a, tmp_path)
    text = " | ".join(r.warnings)
    assert "1 walls under 0.5 m high" in text and "1 walls thicker than 1 m" in text and "1 walls more than 3 degrees off" in text
    assert "shorter than 0.2 m" in text
    assert len(r.pick().plan.walls) == 5                               # the room's four and the partition


def test_a_wall_two_degrees_off_the_axis_is_straightened(tmp_path):
    a = Architect()
    a.wall(0, 0, 6, 0)
    a.wall(0, 4, 6, 4)
    a.wall(6, 0, 6.1, 4, name="Leaning")                               # 1.4 degrees off vertical
    sp = read(a, tmp_path, rotate=False).pick()
    assert len(sp.plan.walls) == 3 and all(w.horizontal or abs(w.x1 - w.x2) < 1e-9 for w in sp.plan.walls)


def test_walls_lying_on_each_other_are_merged_and_their_openings_go_with_them(tmp_path):
    a = Architect()
    a.wall(6, 0, 6, 4, name="East wall of room A")
    other, ang = a.wall(6, 0, 6, 4, name="West wall of room B")            # the same line, drawn again by the next room
    a.wall(6, 0, 6, 1.5, name="Short piece")                               # and a piece of it
    a.hole(other, ang, 6.0, 2.0, 1.0, 0.0, 2.1, name="Door")               # the door is cut in the second wall
    r = read(a, tmp_path)
    (w,) = r.pick().plan.walls
    assert (w.x1, w.y1, w.x2, w.y2) == (6.0, 0.0, 6.0, 4.0) and [(o.kind, o.start, o.end) for o in w.openings] == [("door", 1.5, 2.5)]
    assert any("2 walls lying on other walls were merged" in n for n in r.warnings)


def test_walls_that_only_touch_or_run_side_by_side_are_not_merged(tmp_path):
    a = Architect()
    a.wall(0, 0, 3, 0, name="Left half")
    a.wall(3, 0, 6, 0, name="Right half")                                  # end to end on the same line
    a.wall(0, 0.3, 6, 0.3, name="Parallel 300 mm away")                    # a cavity wall's other leaf
    a.wall(0, 2, 6, 2, name="Long")
    a.wall(1, 2, 4, 2, t=0.115, name="Half of it")                         # half of the long wall, thinner: inside it, so merged
    a.wall(8, 2, 14, 2, name="Other long")
    a.wall(11, 2, 17, 2, name="Overlaps only half")
    r = read(a, tmp_path)
    assert sorted((w.x1, w.x2) for w in r.pick().plan.walls if w.y1 == 0.0) == [(0.0, 3.0), (3.0, 6.0)]
    assert len([w for w in r.pick().plan.walls if w.y1 == 0.3]) == 1
    assert len([w for w in r.pick().plan.walls if w.y1 == 2.0]) == 3          # Long, Other long and Overlaps only half
    assert any("1 walls lying on other walls were merged" in n for n in r.warnings)


def test_columns_beams_and_slabs_are_not_read_but_counted(tmp_path):
    a = flat()
    a.block("IfcColumn", 1.0, 1.0, 1.3, 1.3, "C1")
    a.block("IfcColumn", 4.0, 1.0, 4.3, 1.3, "C2")
    r = read(a, tmp_path)
    assert r.ignored == {"IfcColumn": 2} and any("2 columns" in n for n in r.warnings)


# ------------------------------------------------------------------------------------------------ rooms and zones
def test_room_names_prefer_the_long_name_and_stairs_lifts_and_balconies_become_zones(tmp_path):
    a = Architect()
    a.room(0, 0, 6, 4, window=False)
    a.space([(0.2, 0.2), (3.0, 0.2), (3.0, 3.8), (0.2, 3.8)], "101", "BEDROOM 1")
    a.space([(3.0, 0.2), (5.8, 0.2), (5.8, 1.2), (3.0, 1.2)], "102", "Lift lobby")                  # not a lift
    a.space([(6.2, 0.0), (8.2, 0.0), (8.2, 4.0), (6.2, 4.0)], "Balcony")
    a.space([(8.2, 0.0), (9.4, 0.0), (9.4, 3.0), (8.2, 3.0)], "LIFT")
    a.block("IfcStair", 9.4, 0.0, 12.4, 1.5, "Stair 1")
    a.block("IfcTransportElement", 12.4, 0.0, 13.6, 1.4, "Lift car", PredefinedType="ELEVATOR")
    r = read(a, tmp_path)
    plan = r.pick().plan
    assert sorted(lb.text for lb in plan.labels) == ["BEDROOM 1", "LIFT", "Lift lobby"]      # the lobby is a room, not the lift; the open balcony is a zone only
    assert [(round(z.x0, 2), round(z.x1, 2)) for z in plan.rects["A-BALC"]] == [(6.2, 8.2)]
    assert sorted((round(z.x0, 1), round(z.x1, 1)) for z in plan.rects["A-LIFT"]) == [(8.2, 9.4), (12.4, 13.6)]
    assert [(round(z.x0, 1), round(z.x1, 1)) for z in plan.rects["A-STAIR"]] == [(9.4, 12.4)]
    assert "A-PARK" not in plan.rects


def test_a_stair_space_and_its_stair_make_one_zone(tmp_path):
    a = Architect()
    a.room(0, 0, 4, 4, window=False)
    a.space([(0.2, 0.2), (3.8, 0.2), (3.8, 3.8), (0.2, 3.8)], "Staircase")
    a.block("IfcStair", 0.2, 0.2, 3.8, 3.8, "Stair")
    assert len(read(a, tmp_path).pick().plan.rects["A-STAIR"]) == 1


# ------------------------------------------------------------------------------------------------ storeys
def two_storeys() -> Architect:
    a = flat()
    a.storey("First floor", 3.2)
    a.room(0, 0, 6, 4, name="BEDROOM")
    a.storey("Terrace", 6.4)
    a.wall(0, 0, 6, 0, h=0.4, name="Parapet")                          # a parapet only: nothing the engine can use
    return a


def test_every_storey_is_a_plan_with_its_elevation(tmp_path):
    r = read(two_storeys(), tmp_path)
    assert list(r.storeys) == ["Ground", "First floor"]                # the terrace has a parapet and no room: left out
    assert [s.elevation for s in r.storeys.values()] == [0.0, 3.2]
    assert walls_of(r.storeys["First floor"].plan) == [w for w in EXPECTED if w[4] != 0.115]       # the room's walls, no partition
    assert [lb.text for lb in r.storeys["First floor"].plan.labels] == ["BEDROOM"]


def test_the_storey_with_most_walls_is_the_default_and_a_name_picks_another(tmp_path):
    r = read(two_storeys(), tmp_path)
    assert r.pick().name == "Ground"                                   # five walls against four
    assert r.pick("first FLOOR").name == "First floor"
    with pytest.raises(ValueError, match="no storey named 'Roof'.*Ground, First floor"):
        r.pick("Roof")


def test_read_plan_is_the_one_call_the_dxf_reader_has(tmp_path):
    path = two_storeys().save(tmp_path / "m.ifc")
    assert len(ifc_plan.read_plan(path).walls) == 5
    p = ifc_plan.read_plan(path, name="typical", storey="First floor")
    assert p.name == "typical" and len(p.walls) == 4


# ------------------------------------------------------------------------------------------------ files that are not right
def test_a_file_that_is_not_an_ifc_is_refused(tmp_path):
    f = tmp_path / "junk.ifc"
    f.write_text("this is not an IFC file")
    with pytest.raises(ValueError, match="not a readable IFC"):
        ifc_plan.read(f)


def test_the_ifc2x3_schema_is_read_too(tmp_path):
    assert walls_of(read(flat(schema="IFC2X3"), tmp_path).pick().plan) == EXPECTED


def test_an_ifc_with_no_storeys_reads_as_one_level(tmp_path):
    a = Architect(ground=False)
    a.room(0, 0, 6, 4, name="HALL")
    r = read(a, tmp_path)
    assert list(r.storeys) == ["Level 0"] and len(r.storeys["Level 0"].plan.walls) == 4


# ------------------------------------------------------------------------------------------------ the underlay and the plan graph
def underlay(a: Architect, tmp_path, **kw):
    a.save(tmp_path / "m.ifc")
    return ifc_underlay((tmp_path / "m.ifc").read_bytes(), "m", **kw)


def test_the_underlay_has_line_work_texts_and_a_plan_graph_the_editor_takes(tmp_path):
    u = underlay(flat(), tmp_path)
    assert u["source"] == "ifc" and u["units"] == "m" and u["storey"] == "Ground"
    assert u["graph_info"] == {"walls": 5, "openings": 2, "rooms": 1, "warnings": []}
    assert set(u["layers"]) == {"IFC-WALL", "IFC-DOOR", "IFC-WINDOW", "IFC-SPACE"} and u["layers"]["IFC-WALL"] == 5
    assert [t["text"] for t in u["texts"]] == ["HALL"]
    (x0, y0), (x1, y1) = u["bounds"]
    assert (x0, y0, x1, y1) == (pytest.approx(-0.115), pytest.approx(-0.115), pytest.approx(6.115), pytest.approx(4.115))
    g = PlanGraph.model_validate(u["graph"])
    assert walls_of(plan_from_graph(g, "m")) == EXPECTED


def test_the_underlay_lists_the_storeys_and_takes_one_by_name(tmp_path):
    a = two_storeys()
    u = underlay(a, tmp_path)
    assert [s["name"] for s in u["storeys"]] == ["Ground", "First floor"] and u["storeys"][1] == {
        "name": "First floor", "elevation": 3.2, "walls": 4, "openings": 2, "rooms": 1}
    assert underlay(a, tmp_path, storey="First floor")["graph_info"]["walls"] == 4
    with pytest.raises(ValueError, match="no storey named"):
        underlay(a, tmp_path, storey="Cellar")


def test_a_file_with_no_walls_or_rooms_says_so(tmp_path):
    a = Architect()
    a.block("IfcColumn", 0, 0, 0.3, 0.3, "C1")
    with pytest.raises(ValueError, match="no walls or rooms"):
        underlay(a, tmp_path)


def test_the_plan_goes_out_as_a_dxf_and_back_with_the_same_walls(tmp_path):
    """IFC in, DXF out, DXF in: the engine's own reader sees the same walls, openings and room as the IFC reader did."""
    plan = read(flat(), tmp_path).pick().plan
    path = str(tmp_path / "plan.dxf")
    plan_dxf.write(plan, path)
    back = read_dxf(path, "m")
    shape = lambda p: [(w[:5], [(o[0], o[1], o[2]) for o in w[5]]) for w in walls_of(p)]      # noqa: E731 (sill and head are re-derived by the DXF reader)
    assert shape(back) == shape(plan)
    assert [lb.text for lb in back.labels] == ["HALL"]


# ------------------------------------------------------------------------------------------------ the API and the command line
def test_the_api_takes_an_ifc_and_a_storey(tmp_path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from p2s import api
    client = TestClient(api.app)
    two_storeys().save(tmp_path / "m.ifc")
    data = (tmp_path / "m.ifc").read_bytes()
    r = client.post("/api/underlay/ifc", files={"file": ("building.ifc", data)})
    assert r.status_code == 200 and r.json()["storey"] == "Ground" and r.json()["graph_info"]["walls"] == 5
    r = client.post("/api/underlay/ifc?storey=First%20floor", files={"file": ("building.ifc", data)})
    assert r.json()["storey"] == "First floor"
    r = client.post("/api/underlay/ifc?storey=Cellar", files={"file": ("building.ifc", data)})
    assert r.status_code == 400 and "Ground" in r.json()["detail"]
    assert client.post("/api/underlay/ifc", files={"file": ("building.ifc", b"junk")}).status_code == 400
    assert client.post("/api/underlay/ifc", files={"file": ("building.dxf", data)}).status_code == 400


def test_the_command_line_writes_a_dxf_per_storey(tmp_path, capsys):
    from p2s.__main__ import main
    path = two_storeys().save(tmp_path / "building.ifc")
    assert main(["ifc-plan", path, "--out", str(tmp_path / "plans")]) == 0
    out = capsys.readouterr().out
    assert "plan-Ground.dxf: storey Ground (+0 m), 5 walls, 2 openings, 1 rooms" in out and "plan-First-floor.dxf" in out
    assert sorted(p.name for p in (tmp_path / "plans").glob("*.dxf")) == ["plan-First-floor.dxf", "plan-Ground.dxf"]
    assert main(["ifc-plan", path, "--out", str(tmp_path / "one"), "--storey", "first floor"]) == 0
    assert [p.name for p in (tmp_path / "one").glob("*.dxf")] == ["plan-First-floor.dxf"]
    assert main(["ifc-plan", path, "--out", str(tmp_path / "x"), "--storey", "Cellar"]) == 1
    assert "no storey named" in capsys.readouterr().err
    junk = tmp_path / "junk.ifc"
    junk.write_text("nope")
    assert main(["ifc-plan", str(junk)]) == 1
