"""The member type registry, the catalogue the UI is built from, and the types written to results."""
import pytest

from p2s import types
from p2s.types import FAMILIES, REGISTRY, TYPES, catalog, check_defaults, resolve


def test_catalog_is_complete_and_consistent():
    c = catalog()
    assert c["schema"] == "plan2struct/catalog@1"
    keys = [t["key"] for t in c["types"]]
    assert len(keys) == len(set(keys))
    for t in TYPES:
        assert t.family in FAMILIES and t.status in types.registry.STATUSES and t.target in types.registry.STATUSES
        assert t.key.split(".")[0] in {"fdn", "col", "beam", "slab"}
        assert t.codes, f"{t.key} names no code"
        if t.status == "designed":
            assert callable(t.designer_fn()), t.key
        else:
            assert not t.designer, f"{t.key} is {t.status} but has a designer"
            assert t.phase or t.target != "designed", f"{t.key} is planned to be designed, but in no phase"
        for p in t.params:
            assert p.status in types.registry.STATUSES
    for family in FAMILIES:
        assert any(t.family == family and t.status == "designed" for t in TYPES), family
    assert "designer" not in c["types"][0]


def test_catalog_covers_the_requested_types():
    labels = " ".join(t.label.lower() for t in TYPES)
    for word in ("pad", "combined", "strip", "strap", "sloped", "stepped", "raft", "pile",
                 "helical", "steel", "composite", "precast",
                 "one-way", "two-way", "flat plate", "flat slab", "ribbed", "waffle", "hollow-core", "bubble",
                 "post-tensioned", "cantilever"):
        assert word in labels, word


def test_defaults_are_checked():
    assert check_defaults({}) == types.DEFAULTS
    assert check_defaults({"column": "col.rc.tied"})["column"] == "col.rc.tied"
    with pytest.raises(ValueError, match="unknown type"):
        check_defaults({"beam": "beam.glulam"})
    with pytest.raises(ValueError, match="is a slab type"):
        check_defaults({"footing": "slab.auto"})
    with pytest.raises(ValueError, match="needs a structure without interior beams"):
        check_defaults({"slab": "slab.flat_slab"})
    with pytest.raises(ValueError, match="needs a structure without interior beams"):
        check_defaults({"slab": "slab.flat_plate"})


def test_resolve_explains_every_choice():
    r = resolve(None)
    assert {f: a.type for f, a in r.items()} == {"footing": "fdn.isolated.pad", "column": "col.rc.tied",
                                                "beam": "beam.rc", "slab": "slab.auto"}
    assert r["footing"].source == "auto" and "combined" in r["footing"].reason
    assert r["column"].source == "default"
    assert types.for_panel("cantilever", r).type == "slab.cantilever"
    assert types.for_panel("slab", r).type == "slab.auto"
    assert types.for_panel("stair", r) is None
    assert types.resolve({"column": "auto"})["column"].type == "col.rc.tied"


def test_results_carry_types(job):
    from p2s.outputs import results_json
    r = results_json.build(job)
    assert r["schema"] == "plan2struct/results@2"
    assert set(r["types"]["families"]) == set(FAMILIES)
    for family, rows in (("column", r["columns"]), ("beam", r["beams"]), ("slab", r["slabs"]), ("footing", r["footings"])):
        for m in rows:
            assert m["type"] in REGISTRY and REGISTRY[m["type"]].family == family, (family, m["id"])
            assert m["type_source"] in ("user", "default", "auto") and m["type_reason"] and m["type_label"]
            assert all(p["mode"] == "auto" for p in m["params"].values())
            assert m["geometry3d"]["kind"] in ("prism", "beam", "slab", "box")
    kinds = {s["kind"]: s["type"] for s in r["slabs"]}
    assert kinds == {"slab": "slab.auto", "cantilever": "slab.cantilever"}
    c = r["columns"][0]
    assert c["classification"]["slender_storeys"] == [s["level"] for s in c["storeys"] if s["slender"]]
    assert len(c["geometry3d"]["storeys"]) == len(c["storeys"])


def test_catalog_endpoint():
    from fastapi.testclient import TestClient
    from p2s.api import app
    r = TestClient(app).get("/api/catalog")
    assert r.status_code == 200
    assert {t["key"] for t in r.json()["types"]} == set(REGISTRY)
