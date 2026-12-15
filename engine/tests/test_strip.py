"""Phase G2: the strip footing under a column line (fdn.strip.column), a beam on Winkler springs.

The force envelope of a strip is checked against the rigid-footing statics it replaces (a stiff strip must give them back),
against its own equilibrium, and the design through direct calls (sizes, fixed parameters, the soil checks) and through the
pipeline (the engine's choice of a strip for three or more overlapping pads, a strip the user asks for)."""
import numpy as np
import pytest

from p2s.design import combined as cb
from p2s.design import soil
from p2s.model import DesignBasis


def _col(i, x, y, P, b=0.4, d=0.4):
    z = np.zeros(6)
    D = z.copy()
    D[2] = 0.7 * P
    L = z.copy()
    L[2] = 0.3 * P
    return cb.Col(f"C{i}", x, y, b, d, D, L, z.copy())


def _line(loads, sp=4.0):
    return [_col(i + 1, sp * i, 0.0, P) for i, P in enumerate(loads)]


def _fcases(cols):
    return cb.factored_cases(cols)[:1]            # the gravity case alone: a clean comparison with the rigid statics


# ------------------------------------------------------------------------------------------------ the force envelope
def test_a_stiff_strip_gives_back_the_rigid_footing_diagrams():
    cols = _line([800, 900, 1000, 900, 800])
    plan = cb.Strip("x", -1.0, 18.0, 0.0, 2.0, 2.0)
    rigid = cb.Envelope(plan, cols, _fcases(cols))
    ks = 20000.0
    stiff = cb.Envelope(plan, cols, _fcases(cols), {"EI": 1e12, "ks": ks})
    assert stiff.sag == pytest.approx(rigid.sag, rel=0.03, abs=2.0)
    assert stiff.hog == pytest.approx(rigid.hog, rel=0.03, abs=2.0)
    assert stiff.Pu_max == pytest.approx(rigid.Pu_max)


def test_a_flexible_strip_has_less_hogging_between_the_columns_and_more_pressure_under_them():
    cols = _line([800, 800, 800, 800, 800], sp=6.0)
    plan = cb.Strip("x", -1.0, 26.0, 0.0, 2.0, 2.0)
    rigid = cb.Envelope(plan, cols, _fcases(cols))
    soft = cb.Envelope(plan, cols, _fcases(cols), {"EI": 27e6 * 2.0 * 0.5 ** 3 / 12, "ks": 40000.0})      # thin strip on stiff soil
    assert soft.hog < rigid.hog                                           # the rigid statics overstate the hogging of a flexible footing
    assert max(p[1] for p in soft.punch[2]) > max(p[1] for p in rigid.punch[2])


def test_the_strip_diagrams_close_in_shear_and_moment_at_both_ends():
    cols = _line([700, 1100, 900, 1300])
    plan = cb.Strip("x", -1.2, 14.4, 0.0, 2.4, 2.4)
    env = cb.Envelope(plan, cols, cb.factored_cases(cols), {"EI": 27e6 * 2.4 * 0.7 ** 3 / 12, "ks": 9000.0})
    for v in env._V:                                                      # |V| at the first and last station: a free beam ends with no shear
        assert v[0] < 1e-3 * max(v.max(), 1.0) and v[-1] < 1e-3 * max(v.max(), 1.0)
    big = max(abs(env.Mpos).max(), abs(env.Mneg).max())
    assert max(abs(env.Mpos[0]), abs(env.Mpos[-1]), abs(env.Mneg[0]), abs(env.Mneg[-1])) < 1e-3 * big   # and no moment


# ------------------------------------------------------------------------------------------------ the design
BASIS = DesignBasis(sbc=120.0, ks=18000.0)


def _strip(loads=(800, 900, 1000, 900, 800), sp=4.0, basis=BASIS, fixed=None, plot=None):
    cols = _line(list(loads), sp)
    return cols, cb.design_combined(basis, cols, "strip", fixed or {}, plot, "S1", "")


def test_a_strip_designs_and_says_it_is_a_beam_on_springs():
    cols, r = _strip()
    assert r["type"] == "fdn.strip.column" and r["status"] == "ok" and r["columns"] == [c.id for c in cols]
    texts = " ".join(c["text"] for c in r["checks"])
    for part in ("beam on Winkler springs", "settlement", "differential settlement", "relative stiffness", "longitudinal flexure",
                 "one-way shear", "punching", "transverse band"):
        assert part in texts
    assert r["detail"]["method"] == "springs" and r["D"] % 50 == 0 and r["D"] >= 300
    assert not r["pressure"]["uniform"] and r["pressure"]["q_max"] > r["pressure"]["q_min"]
    assert r["pressure"]["q_max"] <= BASIS.sbc + 1e-9                     # DL+LL peak within the SBC
    assert r["detail"]["length"] == pytest.approx(16.0 + 0.4 + 2 * 0.3)  # the minimum projection beyond the end columns
    assert r["detail"]["soil"]["ks"] == pytest.approx(soil.ks_for(BASIS, r["detail"]["B0"]))


def test_a_strip_that_is_not_loaded_to_the_sbc_keeps_a_narrow_width():
    _, r = _strip(basis=DesignBasis(sbc=400.0, ks=40000.0))
    assert r["status"] == "ok" and r["detail"]["B0"] <= 1.3                                  # the column plus its minimum projection, not the SBC, sets it


def test_a_missing_plate_value_is_flagged_as_assumed_soil_data():
    _, r = _strip(basis=DesignBasis(sbc=120.0))
    chk = next(c for c in r["checks"] if c["text"].startswith("assumed soil data"))
    assert chk["warn"] and r["status"] == "ok" and r["detail"]["soil"]["assumed"]


def test_a_weaker_soil_widens_the_strip_until_the_peak_pressure_bears():
    _, strong = _strip(basis=DesignBasis(sbc=200.0, ks=24000.0))
    _, weak = _strip(basis=DesignBasis(sbc=90.0, ks=10800.0))
    assert weak["detail"]["B0"] > strong["detail"]["B0"]
    assert weak["pressure"]["q_max"] <= 90.0 + 1e-9


def test_fixed_width_depth_and_projection_are_kept():
    cols, r = _strip(fixed={"B": 3.0, "D": 700.0, "proj": 1.0})
    assert r["detail"]["B0"] == pytest.approx(3.0) and r["D"] == 700.0
    assert r["detail"]["length"] == pytest.approx(16.0 + 0.4 + 2 * 1.0) and r["detail"]["proj"] == pytest.approx(1.0)


def test_a_fixed_depth_that_is_too_thin_fails_its_shear_or_punching():
    _, r = _strip(loads=(2500, 2800, 2500), fixed={"D": 300.0})
    assert r["D"] == 300.0 and r["status"] == "fail"


def test_a_strip_that_is_too_narrow_for_the_soil_fails_bearing():
    _, r = _strip(basis=DesignBasis(sbc=60.0, ks=7200.0), fixed={"B": 0.8})
    assert r["status"] != "ok" and any("max soil pressure" in c["text"] and not c["ok"] for c in r["checks"])


def test_a_strip_that_crosses_the_plot_line_is_flagged():
    from p2s.model import Rect
    cols = _line([800, 900, 1000])
    r = cb.design_combined(BASIS, cols, "strip", {}, Rect(-0.1, -3.0, 8.1, 3.0), "S1", "")
    assert r["status"] != "ok" and any("crosses the plot line" in c["text"] and not c["ok"] for c in r["checks"])


def test_columns_not_in_a_line_are_not_a_strip():
    cols = [_col(1, 0, 0, 900), _col(2, 4, 0, 900), _col(3, 8, 3, 900)]
    r = cb.design_combined(BASIS, cols, "strip", {}, None, "S1", "")
    assert r.get("failed") or r.get("status") != "ok"


def test_the_strip_is_centred_on_the_load_resultant():
    cols, r = _strip(loads=(500, 700, 1500))
    P = np.array([500.0, 700.0, 1500.0])
    xr = float((P * np.array([0.0, 4.0, 8.0])).sum() / P.sum())
    assert r["x"] == pytest.approx(xr, abs=1e-6) and r["reactions"]["resultant"][0] == pytest.approx(r["x"], abs=1e-6)


def test_a_flexible_strip_is_checked_for_relative_stiffness_without_failing():
    _, r = _strip(loads=(600, 600, 600), sp=10.0, basis=DesignBasis(sbc=150.0, ks=30000.0))
    chk = next(c for c in r["checks"] if c["text"].startswith("relative stiffness"))
    assert chk["ok"] and ("flexible" in chk["text"] or "rigid" in chk["text"])


def test_settlement_comes_from_the_beam_on_springs():
    cols, r = _strip()
    s = r["detail"]["soil"]
    assert 0 < s["settlement_min"] <= s["settlement_max"] and s["differential"] >= 0
    # the column under the heaviest load settles most: the worst settlement is at least the mean pressure over ks
    q_mean = 1.10 * sum(float((c.D + c.L)[2]) for c in cols) / (r["Bx"] * r["By"])
    assert s["settlement_max"] >= 1000 * q_mean / s["ks"] * 0.9
