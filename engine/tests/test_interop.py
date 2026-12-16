"""Architecture DXF export (outputs/plan_dxf.py, phase H2) and PDF sheets (outputs/pdf.py, phase H3).

The plan export is tested by the round trip it exists for: a sheet written as a DXF and read back by the engine's own reader
gives the same walls, openings, room names and zones."""
import json
from pathlib import Path

import ezdxf
import pytest

from p2s.doc import ProjectDoc
from p2s.doc.convert import graph_from_plan, plan_from_graph
from p2s.ingest.dxf_plan import read_plan
from p2s.model import Label, Opening, Plan, Rect, Wall
from p2s.outputs import pdf, plan_dxf

SAMPLE = Path(__file__).resolve().parents[2] / "viewer" / "public" / "sample" / "project.json"


@pytest.fixture(scope="module")
def doc():
    return ProjectDoc.model_validate(json.loads(SAMPLE.read_text()))


def walls_of(plan):
    """Walls as comparable tuples: the box each covers, its thickness and its openings (kind, width), whatever the direction."""
    return sorted((round(min(w.x1, w.x2), 3), round(min(w.y1, w.y2), 3), round(max(w.x1, w.x2), 3), round(max(w.y1, w.y2), 3),
                   round(w.t, 3), tuple(sorted((o.kind, round(o.end - o.start, 3)) for o in w.openings))) for w in plan.walls)


def roundtrip(plan, tmp_path, name="p"):
    path = str(tmp_path / f"{name}.dxf")
    plan_dxf.write(plan, path)
    return read_plan(path, plan.name)


# ------------------------------------------------------------------------------------------------ the round trip
@pytest.mark.parametrize("sheet", ["stilt", "typical", "terrace"])
def test_every_sheet_of_the_sample_reads_back_the_same(doc, tmp_path, sheet):
    plan = plan_from_graph(doc.sheets[sheet], sheet)
    back = roundtrip(plan, tmp_path, sheet)
    assert walls_of(back) == walls_of(plan)
    assert sorted((lb.text, lb.x, lb.y) for lb in back.labels) == sorted((lb.text, round(lb.x, 4), round(lb.y, 4)) for lb in plan.labels)
    assert {k: sorted((r.x0, r.y0, r.x1, r.y1) for r in v) for k, v in back.rects.items()} == \
           {k: sorted((r.x0, r.y0, r.x1, r.y1) for r in v) for k, v in plan.rects.items()}
    assert back.warnings == []


def test_a_second_trip_changes_nothing(doc, tmp_path):
    first = roundtrip(plan_from_graph(doc.sheets["typical"], "typical"), tmp_path, "one")
    second = roundtrip(plan_from_graph(graph_from_plan(first), "typical"), tmp_path, "two")
    assert walls_of(second) == walls_of(first)
    assert [(lb.text, lb.x, lb.y) for lb in second.labels] == [(lb.text, lb.x, lb.y) for lb in first.labels]


def test_walls_in_both_directions_with_openings_near_either_end(tmp_path):
    plan = Plan("t", walls=[
        Wall(0.0, 0.0, 6.0, 0.0, 0.23, [Opening("door", 0.4, 1.3), Opening("window", 3.0, 4.2)]),
        Wall(6.0, 0.0, 6.0, 5.0, 0.23, [Opening("window", 1.0, 2.2)]),
        Wall(6.0, 5.0, 0.0, 5.0, 0.23, [Opening("door", 0.3, 1.2)]),            # drawn right to left: distances run from the right end
        Wall(0.0, 5.0, 0.0, 0.0, 0.23, [])])
    back = roundtrip(plan, tmp_path)
    assert walls_of(back) == walls_of(plan)
    top = next(w for w in back.walls if abs(w.y1 - 5.0) < 1e-6)
    door = top.openings[0]
    lo = min(top.x1, top.x2)
    got = sorted((lo + door.start, lo + door.end)) if top.x1 < top.x2 else None
    assert got == pytest.approx([4.8, 5.7], abs=1e-3)                            # 0.3 m from the right end (x = 6), 0.9 m wide


def test_a_plain_opening_up_to_two_metres_survives_and_a_wider_one_splits_the_wall(tmp_path):
    ok = Plan("t", walls=[Wall(0.0, 0.0, 6.0, 0.0, 0.23, [Opening("opening", 2.0, 3.8)])])
    assert walls_of(roundtrip(ok, tmp_path, "a")) == walls_of(ok)
    wide = Plan("t", walls=[Wall(0.0, 0.0, 8.0, 0.0, 0.23, [Opening("opening", 2.0, 4.5)])])   # 2.5 m with no symbol: the reader cuts the wall
    assert len(roundtrip(wide, tmp_path, "b").walls) == 2


# ------------------------------------------------------------------------------------------------ what is in the file
def entities(plan, layer):
    d = plan_dxf.build(plan)
    return [e for e in d.modelspace() if e.dxf.layer == layer]


def test_layers_and_units():
    plan = Plan("t", walls=[Wall(0.0, 0.0, 4.0, 0.0, 0.23, [Opening("door", 1.0, 1.9), Opening("window", 2.5, 3.5)])],
                labels=[Label("HALL", 2.0, 1.0)], rects={"A-BALC": [Rect(0.0, -1.5, 4.0, 0.0)]})
    d = plan_dxf.build(plan)
    assert d.header["$INSUNITS"] == 6 and set(plan_dxf.LAYERS) <= {l.dxf.name for l in d.layers}
    assert len(entities(plan, "A-WALL")) == 6                                     # three pieces, two faces each, broken at two openings
    assert [e.dxftype() for e in entities(plan, "A-DOOR")] == ["LINE", "ARC"]
    assert [e.dxftype() for e in entities(plan, "A-GLAZ")] == ["LINE"] * 3
    (t,) = entities(plan, "A-ANNO-ROOM")
    assert t.dxf.text == "HALL" and tuple(t.dxf.insert)[:2] == (2.0, 1.0)
    (z,) = entities(plan, "A-BALC")
    assert z.dxftype() == "LWPOLYLINE" and z.closed


def test_the_door_swings_from_its_near_jamb():
    plan = Plan("t", walls=[Wall(0.0, 0.0, 4.0, 0.0, 0.23, [Opening("door", 1.0, 1.9)])])
    arc = next(e for e in entities(plan, "A-DOOR") if e.dxftype() == "ARC")
    assert tuple(arc.dxf.center)[:2] == (1.0, 0.0) and arc.dxf.radius == pytest.approx(0.9)
    assert (arc.dxf.start_angle, arc.dxf.end_angle) == (0.0, 90.0)
    leaf = next(e for e in entities(plan, "A-DOOR") if e.dxftype() == "LINE")
    assert tuple(leaf.dxf.end)[:2] == pytest.approx((1.0, 0.9))


def test_the_fill_is_on_its_own_layer_and_can_be_left_out():
    plan = Plan("t", walls=[Wall(0.0, 0.0, 4.0, 0.0, 0.23, [])])
    assert [e.dxftype() for e in entities(plan, "A-WALL-PATT")] == ["HATCH"]
    assert not [e for e in plan_dxf.build(plan, fill=False).modelspace() if e.dxf.layer == "A-WALL-PATT"]


def test_a_wall_off_the_axes_is_left_out_with_a_note(doc):
    g = doc.sheets["terrace"].model_copy(deep=True)
    first = next(iter(g.walls.values()))
    g.nodes[first.b] = g.nodes[first.b].model_copy(update={"x": g.nodes[first.b].x + 1.0, "y": g.nodes[first.b].y + 1.0})
    drawing, notes = plan_dxf.from_graph(g, "terrace")
    assert any("off the X or Y axis" in n for n in notes)


# ------------------------------------------------------------------------------------------------ the API and the command line
def test_the_api_returns_a_dxf_the_reader_takes_back(doc, tmp_path):
    fastapi = pytest.importorskip("fastapi")                                  # noqa: F841
    from fastapi.testclient import TestClient

    from p2s import api
    client = TestClient(api.app)
    body = json.dumps(doc.to_json()).encode()
    r = client.post("/api/plan-dxf?sheet=typical", content=body)
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/dxf")
    assert 'filename="' in r.headers["content-disposition"] and r.headers["content-disposition"].endswith('.dxf"')
    f = tmp_path / "got.dxf"
    f.write_bytes(r.content)
    assert walls_of(read_plan(str(f), "typical")) == walls_of(plan_from_graph(doc.sheets["typical"], "typical"))
    assert client.post("/api/plan-dxf", content=body).status_code == 200      # the first sheet by default
    bad = client.post("/api/plan-dxf?sheet=nope", content=body)
    assert bad.status_code == 400 and "typical" in bad.json()["detail"]
    assert client.post("/api/plan-dxf", content=b"{").status_code == 400


def test_the_command_line_writes_a_dxf_per_sheet(tmp_path, capsys):
    from p2s.__main__ import main
    assert main(["plan-dxf", str(SAMPLE), "--out", str(tmp_path)]) == 0
    assert sorted(p.name for p in tmp_path.glob("*.dxf")) == ["plan-stilt.dxf", "plan-terrace.dxf", "plan-typical.dxf"]
    assert ezdxf.readfile(str(tmp_path / "plan-typical.dxf")).header["$INSUNITS"] == 6
    assert main(["plan-dxf", str(SAMPLE), "--out", str(tmp_path), "--sheet", "nope"]) == 1
    assert "no such sheet: nope" in capsys.readouterr().err


# ------------------------------------------------------------------------------------------------ PDF sheets
@pytest.mark.skipif(not pdf.AVAILABLE, reason="matplotlib is not installed")
def test_a_pdf_has_a_page_per_sheet(doc, tmp_path):
    paths = []
    for n in ("stilt", "terrace"):
        p = tmp_path / f"plan-{n}.dxf"
        plan_dxf.write(plan_from_graph(doc.sheets[n], n), str(p))
        paths.append(str(p))
    info = pdf.write(paths + [str(tmp_path / "notes.txt")], str(tmp_path / "out" / "sheets.pdf"), "Test sheets")
    assert info["pages"] == 2                                                  # only the DXF files count
    raw = (tmp_path / "out" / "sheets.pdf").read_bytes()
    assert raw.startswith(b"%PDF") and raw.count(b"/Type /Page\n") + raw.count(b"/Type /Page ") >= 2 and b"Test sheets" in raw


@pytest.mark.skipif(not pdf.AVAILABLE, reason="matplotlib is not installed")
def test_there_must_be_a_drawing_to_make_a_pdf(tmp_path):
    with pytest.raises(ValueError, match="no DXF"):
        pdf.write([], str(tmp_path / "x.pdf"))


@pytest.mark.skipif(not pdf.AVAILABLE, reason="matplotlib is not installed")
def test_the_command_line_makes_a_pdf_of_a_folder(doc, tmp_path, capsys):
    from p2s.__main__ import main
    d = tmp_path / "drawings"
    d.mkdir()
    plan_dxf.write(plan_from_graph(doc.sheets["terrace"], "terrace"), str(d / "S-101-a.dxf"))
    assert pdf.sheets_in(str(tmp_path)) == [str(d / "S-101-a.dxf")]            # the out folder or its drawings folder
    assert main(["pdf", str(tmp_path)]) == 0
    assert (d / "drawings.pdf").is_file() and "1 pages" in capsys.readouterr().out
    assert main(["pdf", str(tmp_path / "empty")]) == 1
