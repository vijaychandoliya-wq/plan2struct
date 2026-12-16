"""Shared design helpers: load combinations, bar sets, spacing rounding.

Load combinations (IS 456 Table 18, IS 1893 cl 6.3.4, IS 875-5):
  1.5(DL+LL)
  1.2(DL+LL +/- E),  1.5(DL +/- E),  0.9DL +/- 1.5E     E = EX + 0.3EY or 0.3EX + EY (cl 6.3.4.1)
  1.5(DL +/- WL),    1.2(DL+LL +/- WL), 0.9DL +/- 1.5WL
Seismic results from the response spectrum are magnitudes (CQC), so each seismic combination
is evaluated with + and - on the whole seismic vector.
"""
from __future__ import annotations

import math

import numpy as np

BAR_AREA = {d: math.pi * d * d / 4 for d in (6, 8, 10, 12, 16, 20, 25, 28, 32)}
BAR_KG_M = {d: d * d / 162.2 for d in BAR_AREA}          # 7850 kg/m3


def combos(vec: dict, patterns: list[str] | None = None) -> list[dict]:
    """Factored combinations as (name, gravity vector, lateral magnitude vector, factor).

    patterns: names of live-load pattern cases in vec (LLP1..; IS 456 cl 22.4.1). Each combination that carries
    the imposed load is repeated once per pattern with that load swapped for the pattern's, which is for the
    design of continuous beams only."""
    D, L = vec["DL"], vec["LL"]
    EX, EY = vec["EX"], vec["EY"]
    WX, WY = np.abs(vec["WLX"]), np.abs(vec["WLY"])
    E1, E2 = EX + 0.3 * EY, 0.3 * EX + EY
    out = [{"name": "1.5(DL+LL)", "g": 1.5 * (D + L), "e": None, "f": 0.0, "seismic": False, "gd": 1.5, "gl": 1.5}]
    for en, E in (("EX+0.3EY", E1), ("0.3EX+EY", E2)):
        out += [
            {"name": f"1.2(DL+LL±{en})", "g": 1.2 * (D + L), "e": E, "f": 1.2, "seismic": True, "gd": 1.2, "gl": 1.2},
            {"name": f"1.5(DL±{en})", "g": 1.5 * D, "e": E, "f": 1.5, "seismic": True, "gd": 1.5, "gl": 0.0},
            {"name": f"0.9DL±1.5({en})", "g": 0.9 * D, "e": E, "f": 1.5, "seismic": True, "gd": 0.9, "gl": 0.0},
        ]
    for wn, W in (("WLX", WX), ("WLY", WY)):
        out += [
            {"name": f"1.5(DL±{wn})", "g": 1.5 * D, "e": W, "f": 1.5, "seismic": False, "gd": 1.5, "gl": 0.0},
            {"name": f"1.2(DL+LL±{wn})", "g": 1.2 * (D + L), "e": W, "f": 1.2, "seismic": False, "gd": 1.2, "gl": 1.2},
            {"name": f"0.9DL±1.5{wn}", "g": 0.9 * D, "e": W, "f": 1.5, "seismic": False, "gd": 0.9, "gl": 0.0},
        ]
    with_live = [c for c in out if "LL" in c["name"]]
    for name in patterns or ():
        Lk = vec[name]
        for c in with_live:
            lf = 1.5 if c["name"].startswith("1.5") else 1.2              # the factor on LL in that combination
            out.append({**c, "name": f"{c['name']} [{name}]", "g": c["g"] + lf * (Lk - L), "pattern": name})
    return out


def envelope(cmb: list[dict], sl: slice) -> tuple[np.ndarray, np.ndarray]:
    """Max and min of every quantity in slice sl over all combinations."""
    hi = lo = None
    for c in cmb:
        g = c["g"][sl]
        e = c["e"][sl] * c["f"] if c["e"] is not None else 0.0
        a, b = g + e, g - e
        hi = a if hi is None else np.maximum(hi, a)
        lo = b if lo is None else np.minimum(lo, b)
    return hi, lo


def floor_to(v: float, step: float) -> float:
    return math.floor(v / step + 1e-9) * step


def ceil_to(v: float, step: float) -> float:
    return math.ceil(v / step - 1e-9) * step


def bars_fit(b: float, n: int, dia: int, cover: float, link: int, agg: float = 20.0) -> bool:
    """Single layer: clear spacing >= max(bar dia, aggregate + 5 mm) (IS 456 cl 26.3.2)."""
    if n < 2:
        return True
    clear = (b - 2 * cover - 2 * link - n * dia) / (n - 1)
    return clear >= max(dia, agg + 5)


def choose_bars(area: float, b: float, cover: float, link: int, dias=(12, 16, 20, 25), nmin: int = 2,
                nmax: int = 6):
    """Fewest bars of one diameter in one layer with area >= required; returns (n, dia) or None."""
    best = None
    for dia in dias:
        n = max(nmin, math.ceil(area / BAR_AREA[dia] - 1e-9))
        if n > nmax or not bars_fit(b, n, dia, cover, link):
            continue
        prov = n * BAR_AREA[dia]
        key = (prov, n)
        if best is None or key < best[0]:
            best = (key, (n, dia))
    return best[1] if best else None


def slab_bars(area_per_m: float, s_max: float, dias=(8, 10, 12)):
    """Bar diameter and spacing (25 mm steps, 75 mm minimum) for an area per metre width."""
    for dia in dias:
        s = floor_to(min(1000 * BAR_AREA[dia] / max(area_per_m, 1e-9), s_max), 25)
        if s >= 100 or (dia == dias[-1] and s >= 75):
            return dia, s, 1000 * BAR_AREA[dia] / s
    return None
