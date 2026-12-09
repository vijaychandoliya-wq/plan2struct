"""End-to-end on the bundled G+4 sample: physics sanity and the design verdict."""
import pytest


def test_converges_and_all_members_pass(job):
    assert not job.history[-1]["changes"], job.history[-1]
    assert all(b["status"] == "ok" for b in job.beams.values())
    assert all(c["status"] == "ok" for c in job.columns.values())
    assert all(s["status"] == "ok" for s in job.slabs)
    assert all(f["status"] == "ok" for f in job.footings)


def test_gravity_equilibrium(job):
    for case in ("DL", "LL"):
        g = job.results.gravity_check[case]
        assert g["reactions"] == pytest.approx(g["applied"], rel=1e-6)


def test_seismic_sanity(job):
    s = job.results.seismic
    assert 0.8 < job.results.modal["modes"][0]["T"] < 2.0          # cracked G+4 RC frame
    for d in ("X", "Y"):
        assert s[d]["VB_design"] >= s[d]["VB_min"]
        assert s[d]["VB_design"] == pytest.approx(max(s[d]["VB_static"], s[d]["VB_min"]), rel=1e-6)
        assert sum(m[f"m{d.lower()}"] for m in job.results.modal["modes"]) >= 0.9   # IS 1893 cl 7.7.5.2
    assert all(d["ok"] for d in job.results.drift)


def test_capacity_design_rules(job):
    assert all(s["ok"] for s in job.scwb)
    order = [lv.name for lv in job.project.levels]
    per = {}
    for cd in job.columns.values():
        per.setdefault(cd["id"], []).append(cd)
    for rows in per.values():                       # column steel never reduces going down
        rows.sort(key=lambda d: order.index(d["level"]))
        asc = [r["asc"] for r in rows]
        assert all(lo >= hi - 1e-6 for lo, hi in zip(asc, asc[1:]))


def test_open_storey_detected(job):
    assert job.open_storey and job.open_storey["storey"] == "Plinth"
