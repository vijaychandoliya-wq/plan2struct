"""The structure as an editable document (phase C): framing, regenerating with locked members, checks,
fixed parameters and member types through a design run, and the API."""
import copy
import json
from pathlib import Path

import pytest

from p2s.doc import ProjectDoc
from p2s.frame import check, errors, frame

SAMPLE_DOC = Path(__file__).resolve().parents[2] / "viewer" / "public" / "sample" / "project.json"


@pytest.fixture(scope="module")
def doc() -> ProjectDoc:
    return ProjectDoc.model_validate(json.loads(SAMPLE_DOC.read_text()))


@pytest.fixture(scope="module")
def framed(doc) -> dict:
    """The sample document with its framed structure, as plain JSON to edit."""
    st, _ = frame(doc)
    return doc.model_copy(update={"structure": st}).to_json()


def _with(framed: dict, edit) -> ProjectDoc:
    d = copy.deepcopy(framed)
    edit(d["structure"])
    return ProjectDoc.model_validate(d)


def _run(tmp_path, d: dict, name: str):
    from p2s.outputs import results_json
    from p2s.pipeline import run
    f = tmp_path / f"{name}.json"
    f.write_text(json.dumps(d))
    job = run(str(f), log=lambda *a: None)
    return job, json.loads(json.dumps(results_json.build(job)))


# ------------------------------------------------------------------------------------------- framing
def test_frame_gives_member_marks_and_a_footing_per_column(doc):
    st, notes = frame(doc)
    assert st.source == "auto"
    assert list(st.columns)[:3] == ["C1", "C2", "C3"] and len(st.columns) == 24
    assert any(k.startswith("PB") for k in st.beams) and "CS1" in st.slabs
    assert {k: f.columns for k, f in st.footings.items()} == {f"F{k[1:]}": [k] for k in st.columns}
    assert st.slabs["CS1"].edge == "S" and st.columns["C1"].note.startswith("wall junction")
    assert any(n["code"] == "SCH-COL" for n in notes)
    assert errors(check(doc.model_copy(update={"structure": st}))) == []


def test_framing_then_designing_matches_designing_from_the_walls(job, framed, tmp_path):
    """The document keeps the generator's marks, positions and starting sizes, so every number agrees."""
    from p2s.outputs import results_json
    from test_golden import diff
    alt, got = _run(tmp_path, framed, "framed")
    want = json.loads(json.dumps(results_json.build(job)))
    for r in (want, got):
        r.pop("notes")
    assert diff(want, got, limit=20) == []
    assert any(n["code"] == "SCH-USER" for n in alt.notes)
    assert [n["code"] for n in alt.notes if n["code"] == "SCH-DROP"] == ["SCH-DROP", "SCH-DROP"]


def test_regenerate_keeps_a_locked_column_and_drops_the_one_it_replaces(doc, framed):
    def edit(st):
        c = st["columns"]["C5"]
        c.update(x=c["x"] + 0.3, b=0.5, d=0.5, params={"b": 0.5, "d": 0.5}, locked=True)
        st["beams"]["B2"]["locked"] = True
    d = _with(framed, edit)
    st, notes = frame(d)
    c5 = st.columns["C5"]
    assert (c5.x, c5.y, c5.b, c5.params, c5.locked) == (12.8, 12.0, 0.5, {"b": 0.5, "d": 0.5}, True)
    assert sum(abs(c.x - 12.5) < 0.01 and abs(c.y - 12.0) < 0.01 for c in st.columns.values()) == 0
    drop = [n for n in notes if n["code"] == "FRM-DROP"]
    assert any("locked column C5" in n["message"] for n in drop), drop
    assert st.beams["B2"].locked and st.source == "auto+edits"
    assert any(f.columns == ["C5"] for f in st.footings.values())
    assert len(st.columns) == 24


def test_regenerate_after_moving_a_column_gives_back_the_edited_frame(framed):
    """As the Frame editor moves a column: the beams on it follow and are locked with it. Regenerating an
    unchanged plan must give the same members back, with no duplicates and nothing left mid-beam."""
    def edit(st):
        c = st["columns"]["C5"]
        old = (c["x"], c["y"])
        c.update(x=c["x"] + 0.3, locked=True)
        for b in st["beams"].values():
            for e in ("1", "2"):
                if (b["x" + e], b["y" + e]) == old:
                    b.update({"x" + e: c["x"], "locked": True})
    before = _with(framed, edit)
    st, notes = frame(before)
    ends = lambda b: tuple(sorted([(round(b.x1, 6), round(b.y1, 6)), (round(b.x2, 6), round(b.y2, 6))]))  # noqa: E731
    want = sorted((b.group, ends(b)) for b in before.structure.beams.values())
    got = sorted((b.group, ends(b)) for b in st.beams.values())
    assert got == want, set(got) ^ set(want)
    codes = {n["code"] for n in check(before.model_copy(update={"structure": st}))}
    assert "GEO-SPLIT" not in codes
    assert len(st.columns) == len(before.structure.columns)


def test_regenerated_members_get_marks_that_do_not_collide_with_locked_ones(framed):
    def edit(st):
        st["columns"]["C5"].update(x=20.0, y=20.0, locked=True)      # far from where the generator puts C5
    st, notes = frame(_with(framed, edit))
    assert (st.columns["C5"].x, st.columns["C5"].y) == (20.0, 20.0)
    moved = [k for k, c in st.columns.items() if abs(c.x - 12.5) < 0.01 and abs(c.y - 12.0) < 0.01]
    assert moved == ["C25"]
    assert len(st.columns) == 25 and not [n for n in notes if n["code"] == "FRM-DROP"]
    assert sorted(f.columns[0] for f in st.footings.values()) == sorted(st.columns)


# ---------------------------------------------------------------------------------------------- checks
def _codes(framed, edit) -> dict[str, str]:
    return {n["code"]: n["severity"] for n in check(_with(framed, edit))}


def _beam_at(st, x1, y1, x2, y2, group="floor"):
    return next(k for k, b in st["beams"].items() if b["group"] == group and
                {(b["x1"], b["y1"]), (b["x2"], b["y2"])} == {(x1, y1), (x2, y2)})


CASES = {
    "TYPE-UNKNOWN": lambda st: st["columns"]["C1"].update(type="col.rc.square"),
    "TYPE-FAMILY": lambda st: st["columns"]["C1"].update(type="beam.rc"),
    "TYPE-SHAPE": lambda st: st["columns"]["C1"].update(type="col.rc.helical"),     # a rectangle cannot take a helix
    "TYPE-PLANNED": lambda st: st["beams"]["B1"].update(type="beam.steel"),
    "PARAM-UNKNOWN": lambda st: st["columns"]["C1"].update(params={"Bx": 1.0}),
    "PARAM-RANGE": lambda st: st["columns"]["C1"].update(params={"b": 0.1}),
    "PARAM-VALUE": lambda st: st["columns"]["C1"].update(params={"b": "wide"}),
    "PARAM-CHOICE": lambda st: st["beams"]["B1"].update(params={"end_a": "fixed"}),
    "ROLE-GROUP": lambda st: st["beams"]["B1"].update(params={"role": "plinth"}),
    "GEO-SKEW": lambda st: st["beams"]["B1"].update(y2=11.5),
    "GEO-CLOSE": lambda st: st["columns"].update(C99={"x": 0.2, "y": 12.0, "b": 0.3, "d": 0.3}),
    "GEO-SPLIT": lambda st: st["columns"].update(C99={"x": 1.75, "y": 12.0, "b": 0.3, "d": 0.3}),
    "GEO-EDGE": lambda st: st["beams"].pop("B1"),
    "GEO-ALONE": lambda st: st["columns"].update(C99={"x": 30.0, "y": 30.0, "b": 0.3, "d": 0.3}),
    "GEO-FREE": lambda st: st["beams"].update(B99={"x1": 0.0, "y1": 12.0, "x2": 0.0, "y2": 13.5, "b": 0.23, "D": 0.4}),
    "GEO-CROSS": lambda st: st["beams"].update(B99={"x1": 1.75, "y1": 13.0, "x2": 1.75, "y2": 11.0, "b": 0.23, "D": 0.4}),
    "ENDS-PIN": lambda st: st["beams"].update(B99={"x1": 0.0, "y1": 12.0, "x2": 0.0, "y2": 13.5, "b": 0.23, "D": 0.4,
                                                   "params": {"end_b": "pinned"}}),
    "ENDS-MECH": lambda st: st["beams"].update(B99={"x1": 0.0, "y1": 12.0, "x2": 0.0, "y2": 13.5, "b": 0.23, "D": 0.4,
                                                    "params": {"end_a": "pinned", "end_b": "free"}}),
    "ENDS-ROT": lambda st: st["beams"].update(
        B98={"x1": 0.0, "y1": 12.0, "x2": 0.0, "y2": 13.5, "b": 0.23, "D": 0.4, "params": {"end_b": "pinned"}},
        B99={"x1": 0.0, "y1": 13.5, "x2": 1.5, "y2": 13.5, "b": 0.23, "D": 0.4, "params": {"end_a": "pinned"}}),
}
WARNINGS = {"TYPE-PLANNED", "PARAM-PLANNED", "GEO-ALONE", "GEO-FREE", "GEO-CROSS"}


def test_roles_that_match_their_level_pass(framed):
    def edit(st):
        st["beams"]["B1"].update(params={"role": "spandrel"})
        st["beams"]["B2"].update(params={"role": "tie"})
        pl = next(k for k, b in st["beams"].items() if b["group"] == "plinth")
        st["beams"][pl].update(params={"role": "plinth"})
    assert not [c for c in _codes(framed, edit) if c.startswith("ROLE") or c.startswith("PARAM")]


def test_a_pin_on_a_column_and_a_declared_tip_pass(framed):
    def edit(st):
        st["beams"]["B1"].update(params={"end_a": "pinned", "end_b": "pinned"})
        st["beams"].update(B99={"x1": 0.0, "y1": 12.0, "x2": 0.0, "y2": 13.5, "b": 0.23, "D": 0.4,
                                "params": {"end_b": "free"}})
    got = _codes(framed, edit)
    assert not [c for c in got if c.startswith("ENDS") or c in ("GEO-FREE", "PARAM-PLANNED")], got


@pytest.mark.parametrize("code", sorted(CASES))
def test_check_reports(framed, code):
    got = _codes(framed, CASES[code])
    assert code in got, got
    assert got[code] == ("warning" if code in WARNINGS else "error")


def test_a_param_still_planned_warns_that_the_engine_ignores_it(framed, monkeypatch):
    """Every parameter of the shipped types is designed since phase G3, so the warning is checked on one made planned here."""
    from dataclasses import replace
    from p2s.types import REGISTRY
    t = REGISTRY["fdn.pile.cap"]
    planned = replace(t, params=tuple(replace(p, status="planned", phase="X") if p.name == "pile" else p for p in t.params))
    monkeypatch.setitem(REGISTRY, "fdn.pile.cap", planned)
    got = _codes(framed, lambda st: st["footings"]["F1"].update(type="fdn.pile.cap", params={"pile": "bored"}))
    assert got.get("PARAM-PLANNED") == "warning", got


RULE_CASES = {
    "one_column": lambda st: (st["footings"].pop("F2"), st["footings"]["F1"].update(columns=["C1", "C2"])),
    "two_or_more_columns": lambda st: st["footings"]["F1"].update(type="fdn.combined.rect"),
    "two_columns": lambda st: st["footings"]["F1"].update(type="fdn.strap"),
    "all_columns": lambda st: st["footings"]["F1"].update(type="fdn.raft.flat"),
    "pile_data": lambda st: st["footings"]["F1"].update(type="fdn.pile.cap"),
    "circle": lambda st: st["columns"]["C1"].update(type="col.rc.helical"),
    "no_beams_inside": lambda st: st["slabs"]["S1"].update(type="slab.flat_plate"),
}


@pytest.mark.parametrize("rule", sorted(RULE_CASES))
def test_check_enforces_type_rules(framed, rule):
    from p2s.types import RULES
    notes = check(_with(framed, RULE_CASES[rule]))
    hits = [n for n in notes if n["code"] == "TYPE-RULE" and n["message"].startswith(RULES[rule]["text"])]
    assert hits and hits[0]["severity"] == "error", notes


def test_helical_on_a_circle_and_auto_params_pass(framed):
    def edit(st):
        st["columns"]["C1"].update(type="col.rc.helical", shape="circle", b=0.45, d=0.45)
        st["beams"]["B1"].update(params={"b": "auto", "D": 0.45})
    notes = check(_with(framed, edit))
    assert errors(notes) == [] and [n["code"] for n in notes] == []        # helical is designed since phase E


def test_check_frames_a_document_without_a_structure(doc):
    assert errors(check(doc)) == []
    tiny = doc.model_copy(update={"sheets": {k: g.model_copy(update={"walls": {}, "openings": {}})
                                             for k, g in doc.sheets.items()}})
    assert [n["code"] for n in check(tiny)] == ["FRM-NONE"]


def test_design_refuses_a_structure_with_errors(framed, tmp_path):
    from p2s.pipeline import StructureProblems, run
    d = copy.deepcopy(framed)
    d["structure"]["columns"]["C1"]["type"] = "col.rc.square"
    f = tmp_path / "bad.json"
    f.write_text(json.dumps(d))
    with pytest.raises(StructureProblems, match="1 problem to fix") as err:
        run(str(f), log=lambda *a: None)
    assert [n["code"] for n in err.value.notes] == ["TYPE-UNKNOWN"]


# ------------------------------------------------------------------- fixed parameters and member types
def test_fixed_params_and_planned_types_through_a_design_run(framed, tmp_path):
    d = copy.deepcopy(framed)
    st = d["structure"]
    st["columns"]["C1"]["params"] = {"b": 0.23, "d": 0.23}
    st["beams"]["B1"]["params"] = {"b": 0.2, "D": 0.3}
    st["slabs"]["S1"]["params"] = {"t": 100}
    st["footings"]["F1"]["params"] = {"Bx": 0.6, "By": 0.6, "D": 300}
    st["columns"]["C2"].update(type="col.steel", shape="circle", b=0.45, d=0.45)
    st["beams"]["B2"]["type"] = "beam.steel"
    st["footings"]["F3"]["type"] = "fdn.isolated.sloped"
    job, r = _run(tmp_path, d, "fixed")
    col = {c["id"]: c for c in r["columns"]}
    beam = {b["id"]: b for b in r["beams"]}
    fdn = {f["id"]: f for f in r["footings"]}

    c1 = col["C1"]
    assert {(s["b"], s["d"]) for s in c1["storeys"]} == {(230, 230)}
    assert c1["params"] == {"b": {"value": 0.23, "mode": "fixed"}, "d": {"value": 0.23, "mode": "fixed"}}
    assert any(s["status"] == "fail" for s in c1["storeys"])
    b1 = beam["B1"]
    assert {(lv["b"], lv["D"]) for lv in b1["levels"]} == {(200, 300)} and b1["params"]["D"]["mode"] == "fixed"
    s1 = [s for s in r["slabs"] if s["id"] == "S1"]
    assert s1 and {s["D"] for s in s1} == {100} and s1[0]["params"]["t"] == {"value": 100, "mode": "fixed"}
    f1 = fdn["F1"]
    assert (f1["Bx"], f1["By"], f1["D"]) == (0.6, 0.6, 300) and f1["status"] != "ok"
    assert f1["params"]["Bx"]["mode"] == "fixed"
    assert col["C3"]["params"]["b"]["mode"] == "auto"

    c2 = col["C2"]
    assert c2["shape"] == {"kind": "circle", "D": c2["b"]} and c2["type"] == "col.steel"
    assert c2["type_source"] == "user" and {s["status"] for s in c2["storeys"]} == {"flagged"}
    assert "not designed" in c2["storeys"][0]["checks"][-1]["text"]
    assert len(c2["geometry3d"]["storeys"][0]["profile"]) == 24
    assert beam["B2"]["type"] == "beam.steel" and {lv["status"] for lv in beam["B2"]["levels"]} == {"flagged"}
    assert fdn["F3"]["type"] == "fdn.isolated.sloped" and fdn["F3"]["status"] == "flagged"
    assert beam["B3"]["type_source"] != "user"
    assert {n["code"] for n in job.notes} >= {"TYPE-PLANNED", "SCH-USER"}


# ---------------------------------------------------------------------------------------------------- API
fastapi = pytest.importorskip("fastapi")


@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from p2s import api
    monkeypatch.setattr(api, "PROJECTS", tmp_path / "projects")
    return TestClient(api.app)


def test_api_frame_and_check(client, doc, framed):
    body = doc.to_json()
    r = client.post("/api/frame", json=body)
    assert r.status_code == 200, r.text
    st = r.json()["structure"]
    assert len(st["columns"]) == 24 and st["footings"]["F1"]["columns"] == ["C1"]
    assert any(n["code"] == "SCH-COL" for n in r.json()["notes"])

    r = client.post("/api/check", json=framed)
    assert r.status_code == 200 and r.json() == {"notes": [], "errors": 0, "warnings": 0}

    bad = copy.deepcopy(framed)
    bad["structure"]["columns"]["C1"]["type"] = "col.rc.square"
    r = client.post("/api/check", json=bad)
    assert r.json()["errors"] == 1 and r.json()["notes"][0]["code"] == "TYPE-UNKNOWN"

    assert client.post("/api/frame", json={"schema": "plan2struct/project@2", "name": "x"}).status_code == 400
    assert client.post("/api/check", content=b"not json").status_code == 400


def test_api_project_frame_check_and_design(client, framed):
    bad = copy.deepcopy(framed)
    bad["structure"]["columns"]["C1"]["type"] = "col.rc.square"
    pid = client.post("/api/projects", json=bad).json()["id"]
    r = client.post(f"/api/projects/{pid}/check")
    assert r.status_code == 200 and r.json()["errors"] == 1
    r = client.post(f"/api/projects/{pid}/frame")
    assert r.status_code == 200 and r.json()["structure"]["source"] == "auto"
    r = client.post(f"/api/projects/{pid}/design")
    assert r.status_code == 400
    detail = r.json()["detail"]
    assert "1 problem to fix" in detail["message"] and detail["errors"][0]["code"] == "TYPE-UNKNOWN"
    assert client.post("/api/projects/nope/check").status_code == 404
