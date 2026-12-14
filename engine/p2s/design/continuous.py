"""A one-way continuous slab as a 1 m strip on rigid line supports (IS 456 cl 22.2, 22.4, 24.2). Pure functions.

The strip is a continuous beam of constant section, so the moments follow from the three-moment equation and
need no stiffness at all. The supports are the beams under the slab, taken as unyielding (the same assumption
Table 12 makes); the two ends are simple supports, whatever the slab does at an edge beam: the top steel there
is detailed for a fraction of the mid-span steel by the caller, as for any discontinuous edge.

Loads are factored here. Live load is arranged as cl 22.4.1 asks, with the arrangements of
:mod:`p2s.design.patterns` (the extended ones, as for beams: each adjacent pair with every second span beyond it), unless the design live load is at most three quarters of the design dead load on
every span (cl 22.4.1(b)), when all spans loaded is the only case. The result is the envelope over the cases:
the largest sagging moment in each span, the largest hogging moment at each support, the largest shear at each
support face, in kN, kNm and per metre of width.

Convention: moments are positive hogging at supports (``hog``) and positive sagging in spans (``sag``).
"""
from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from . import patterns as pat

GAMMA_F = 1.5


def hogging(L: Sequence[float], w: Sequence[float]) -> np.ndarray:
    """Support hogging moments H[0..n] (kNm/m, positive hogging) of n spans of length L (m) under uniform loads w
    (kN/m per m of strip), simply supported at both ends: the three-moment equation
    H[i-1] L[i] + 2 H[i] (L[i] + L[i+1]) + H[i+1] L[i+1] = (w[i] L[i]^3 + w[i+1] L[i+1]^3) / 4."""
    L = np.asarray(L, dtype=float)
    w = np.asarray(w, dtype=float)
    n = L.size
    H = np.zeros(n + 1)
    if n < 2:
        return H
    A = np.zeros((n - 1, n - 1))
    rhs = np.zeros(n - 1)
    for k in range(1, n):                                    # interior support k, between span k-1 and span k (0-based spans)
        i = k - 1
        A[i, i] = 2 * (L[k - 1] + L[k])
        if i > 0:
            A[i, i - 1] = L[k - 1]
        if i < n - 2:
            A[i, i + 1] = L[k]
        rhs[i] = (w[k - 1] * L[k - 1] ** 3 + w[k] * L[k] ** 3) / 4
    H[1:n] = np.linalg.solve(A, rhs)
    return H


def span_sagging(L: float, w: float, h_a: float, h_b: float) -> tuple[float, float]:
    """(largest sagging moment, its distance from the left support) in a span of length L under w with hogging
    moments h_a, h_b at its ends. M(x) = w x (L - x) / 2 - h_a (1 - x/L) - h_b x/L; zero or negative: no sagging."""
    if w <= 0:
        return 0.0, 0.0
    x = L / 2 + (h_a - h_b) / (w * L)
    x = min(max(x, 0.0), L)
    m = w * x * (L - x) / 2 - h_a * (1 - x / L) - h_b * x / L
    return max(m, 0.0), x


def support_shears(L: Sequence[float], w: Sequence[float], H: np.ndarray) -> np.ndarray:
    """Shear at the two ends of every span, shape (n, 2): (V_left, V_right), kN/m, both positive (magnitudes)."""
    out = np.zeros((len(L), 2))
    for i, (li, wi) in enumerate(zip(L, w)):
        va = wi * li / 2 + (H[i] - H[i + 1]) / li
        out[i] = (abs(va), abs(wi * li - va))
    return out


def envelope(L: Sequence[float], dead: Sequence[float] | float, live: Sequence[float] | float,
             gamma: float = GAMMA_F, use_patterns: bool = True) -> dict:
    """Design envelope of a strip. ``dead`` and ``live`` are the unfactored uniform loads per span (a scalar is one
    value for every span), kN/m2 on a 1 m strip. Returns

    ``sag[i]``   largest sagging moment of span i (kNm/m), ``sag_x[i]`` where it is,
    ``hog[k]``   largest hogging moment of support k, 0..n (the two ends are 0),
    ``shear[i]`` (left, right) largest shear at the ends of span i,
    ``cases``    the load arrangements run: ``[{"name", "spans"}]`` (spans loaded with live load),
    ``patterns`` True when cl 22.4.1(b) asked for them, ``governing`` which case gave each span and support its figure.
    """
    L = np.asarray(L, dtype=float)
    n = L.size
    d = np.full(n, float(dead)) if np.ndim(dead) == 0 else np.asarray(dead, dtype=float)
    lv = np.full(n, float(live)) if np.ndim(live) == 0 else np.asarray(live, dtype=float)
    asked = use_patterns and pat.needs_patterns(gamma * d, gamma * lv)
    cases = [{"name": "all spans", "spans": list(range(n))}]
    if asked:
        cases += [{"name": c["name"], "spans": list(c["spans"])} for c in pat.live_patterns(n, gamma * d, gamma * lv, extended=True)]
    sag = np.zeros(n)
    sag_x = np.zeros(n)
    hog = np.zeros(n + 1)
    shear = np.zeros((n, 2))
    gov_sag = [""] * n
    gov_hog = [""] * (n + 1)
    for c in cases:
        w = gamma * d.copy()
        for i in c["spans"]:
            w[i] += gamma * lv[i]
        H = hogging(L, w)
        for k in range(n + 1):
            if H[k] > hog[k] + 1e-12:
                hog[k], gov_hog[k] = H[k], c["name"]
        for i in range(n):
            m, x = span_sagging(L[i], w[i], H[i], H[i + 1])
            if m > sag[i] + 1e-12:
                sag[i], sag_x[i], gov_sag[i] = m, x, c["name"]
        shear = np.maximum(shear, support_shears(L, w, H))
    return {"sag": sag, "sag_x": sag_x, "hog": hog, "shear": shear, "cases": cases, "patterns": asked,
            "governing": {"sag": gov_sag, "hog": gov_hog}}
