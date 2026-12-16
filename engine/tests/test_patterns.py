"""IS 456 cl 22.4.1 pattern loading (design/patterns.py).

Correctness anchor: an independent continuous-beam solver written here (the three-moment equation, no p2s
imports besides the module under test) and a brute force over every one of the 2^n live-load arrangements.
"""
from __future__ import annotations

import itertools

import numpy as np
import pytest

from p2s.design.patterns import live_patterns, needs_patterns, pattern_envelope

L, WD, WL = 5.0, 10.0, 8.0          # equal spans [m], dead and live [kN/m]


# ---------------------------------------------------------------- independent continuous-beam solver

def solve_line(lens, w, m_left=0.0, m_right=0.0, m=101):
    """Bending moments (sagging +, kN.m) at ``m`` stations of every span of a continuous beam on simple
    supports, constant EI, uniform load w[i] on span i, from the three-moment equation
        M[j-1] L[j-1] + 2 M[j] (L[j-1] + L[j]) + M[j+1] L[j] = -(w[j-1] L[j-1]^3 + w[j] L[j]^3) / 4
    with the end support moments m_left / m_right given (0 for a simple end; -w L^2/2 behind a cantilever).
    Returns an (n, m) array."""
    n = len(lens)
    sup = np.zeros(n + 1)
    sup[0], sup[n] = m_left, m_right
    if n > 1:
        a = np.zeros((n - 1, n - 1))
        b = np.zeros(n - 1)
        for j in range(1, n):
            a[j - 1, j - 1] = 2 * (lens[j - 1] + lens[j])
            if j - 1 >= 1:
                a[j - 1, j - 2] = lens[j - 1]
            if j + 1 <= n - 1:
                a[j - 1, j] = lens[j]
            b[j - 1] = -(w[j - 1] * lens[j - 1] ** 3 + w[j] * lens[j] ** 3) / 4
            if j == 1:
                b[j - 1] -= sup[0] * lens[0]
            if j == n - 1:
                b[j - 1] -= sup[n] * lens[j]
        sup[1:n] = np.linalg.solve(a, b)
    out = np.empty((n, m))
    for i in range(n):
        x = np.linspace(0.0, lens[i], m)
        out[i] = w[i] * x * (lens[i] - x) / 2 + sup[i] * (1 - x / lens[i]) + sup[i + 1] * x / lens[i]
    return out


def brute_force(lens, wd, wl, loaded_idx=None, m=101):
    """Dead everywhere + every subset of the live-loaded spans: (max, min) of moment at every station."""
    n = len(lens)
    idx = list(range(n)) if loaded_idx is None else list(loaded_idx)
    hi = lo = None
    for flags in itertools.product((0, 1), repeat=len(idx)):
        w = list(wd)
        for k, f in zip(idx, flags):
            w[k] += wl[k] * f
        t = solve_line(lens, w, m=m)
        hi = t if hi is None else np.maximum(hi, t)
        lo = t if lo is None else np.minimum(lo, t)
    return hi, lo


def line_envelope(n, lens=None, dead=None, live=None, m=101, extended=False):
    """The module's patterns solved with the helper above, enveloped with 'all loaded' and 'dead only'."""
    lens = [L] * n if lens is None else lens
    dead = [WD] * n if dead is None else dead
    live = [WL] * n if live is None else live
    base = solve_line(lens, dead, m=m)
    pats = live_patterns(n, dead, live, extended=extended)
    res = []
    for p in pats:
        w = [live[i] if i in p["spans"] else 0.0 for i in range(n)]
        res.append(solve_line(lens, w, m=m))
    res.append(solve_line(lens, live, m=m))                      # the all-spans case the caller owns
    hi, lo = pattern_envelope(res, base)
    return np.maximum(hi, base), np.minimum(lo, base), pats


def sagging(hi):
    return hi.max(axis=1)                                         # max sagging per span


def hogging(lo):
    return np.array([lo[j, -1] for j in range(lo.shape[0] - 1)])  # moment at support j|j+1 (most negative)


# ---------------------------------------------------------------- the solver itself (hand derivation)

def test_solver_matches_closed_forms_three_spans():
    # equal spans, equal w: M_B = M_C = -w L^2 / 10;  mid-span of an end span w L^2/8 - 0.4 w L^2/... by hand
    t = solve_line([L] * 3, [18.0] * 3)
    assert t[0, -1] == pytest.approx(-18 * L * L / 10)
    assert t[1, 50] == pytest.approx(18 * L * L / 8 - 18 * L * L / 10)
    # M_B = -L^2 (4 w1 + 3 w2 - w3) / 60 from the three-moment pair  4 M_B + M_C = -(w1+w2) L^2/4, ...
    w1, w2, w3 = 18.0, 18.0, 10.0
    t = solve_line([L] * 3, [w1, w2, w3])
    assert t[0, -1] == pytest.approx(-L * L * (4 * w1 + 3 * w2 - w3) / 60)
    assert t[1, -1] == pytest.approx(-L * L * (4 * w3 + 3 * w2 - w1) / 60)
    # continuity of moment at the support and zero moment at the simple ends
    assert t[0, -1] == pytest.approx(t[1, 0]) and t[0, 0] == 0.0 and t[2, -1] == 0.0


# ---------------------------------------------------------------- needs_patterns, cl 22.4.1(b)

def test_needs_patterns_rule():
    assert not needs_patterns([10, 10, 10], [7.5, 7.5, 7.5])            # exactly 0.75 x dead
    assert needs_patterns([10, 10, 10], [7.6, 0, 0])                    # one span over is enough
    assert needs_patterns([10, 10], [8, 8])
    assert not needs_patterns([10, 10, 10], [0, 0, 0])                  # no live load
    assert needs_patterns([0, 10], [1, 0])                              # live on a span with no dead
    assert not needs_patterns([10], [100])                              # one span: nothing to arrange
    assert not needs_patterns(10.0, 100.0)                              # a scalar is one span
    assert not needs_patterns([10.0, 20.0], [7.5, 15.0])                # per-span ratio, both at the limit


def test_needs_patterns_validation():
    with pytest.raises(ValueError):
        needs_patterns([10, 10], [5])
    with pytest.raises(ValueError):
        needs_patterns([10, -1], [5, 5])


# ---------------------------------------------------------------- pair and alternate sets by hand

def spans_of(pats):
    return [p["spans"] for p in pats]


def test_two_spans_only_alternates():
    # the pair of adjacent spans is the all-spans case, so only "span 1" and "span 2" remain
    assert spans_of(live_patterns(2, [10] * 2, [8] * 2)) == [(0,), (1,)]


def test_three_four_five_span_sets_by_hand():
    assert spans_of(live_patterns(3, [10] * 3, [8] * 3)) == [(0, 1), (1, 2), (0, 2), (1,)]
    assert spans_of(live_patterns(4, [10] * 4, [8] * 4)) == [(0, 1), (1, 2), (2, 3), (0, 2), (1, 3)]
    assert spans_of(live_patterns(5, [10] * 5, [8] * 5)) == [
        (0, 1), (1, 2), (2, 3), (3, 4), (0, 2, 4), (1, 3)]


def test_names_are_one_based_and_readable():
    pats = live_patterns(3, [10] * 3, [8] * 3)
    assert [p["name"] for p in pats] == [
        "adjacent spans 1+2", "adjacent spans 2+3", "alternate spans 1,3", "alternate spans 2"]
    assert all(set(p) == {"name", "spans"} and isinstance(p["spans"], tuple) for p in pats)


def test_single_span_and_light_live_load_give_none():
    assert live_patterns(1, [10], [80]) == []
    assert live_patterns(1, 10, 80) == []
    for n in (2, 3, 5):
        assert live_patterns(n, [10] * n, [7.5] * n) == []               # live = 0.75 dead exactly
        assert live_patterns(n, 10.0, 5.0) == []                         # scalars broadcast to every span
    assert live_patterns(4, [10] * 4, [0] * 4) == []                     # nothing to place


def test_scalar_loads_broadcast_like_sequences():
    assert live_patterns(4, 10.0, 8.0) == live_patterns(4, [10] * 4, [8] * 4)
    with pytest.raises(ValueError):
        live_patterns(4, [10, 10], [8] * 4)
    with pytest.raises(ValueError):
        live_patterns(0, 1, 1)


def test_no_pattern_is_all_spans_and_counts_are_bounded():
    for n in range(1, 11):
        for cants in ((), (0,), (n - 1,), (0, n - 1)):
            if n == 1 and cants:
                continue
            pats = live_patterns(n, [10] * n, [8] * n, cants)
            sets = spans_of(pats)
            assert len(pats) <= n + 2
            assert len(set(sets)) == len(sets)                           # no duplicates
            for s in sets:
                assert tuple(range(n)) != s and len(s) > 0
                assert list(s) == sorted(set(s)) and 0 <= s[0] and s[-1] < n


def test_deterministic_and_input_not_mutated():
    dead, live = [10.0, 12.0, 9.0, 10.0], [8.0, 9.0, 8.5, 7.0]
    a = live_patterns(4, dead, live, cantilever_spans=[0])
    b = live_patterns(4, tuple(dead), tuple(live), cantilever_spans=(0,))
    assert a == b
    assert dead == [10.0, 12.0, 9.0, 10.0] and live == [8.0, 9.0, 8.5, 7.0]


# ---------------------------------------------------------------- cantilevers

def test_cantilever_patterns():
    # back span + overhang: the only arrangements are "overhang loaded" and "back span loaded"
    assert spans_of(live_patterns(2, [10] * 2, [8] * 2, (1,))) == [(0,), (1,)]
    # overhang at the left of three spans: no pair at the (determinate) cantilever support, an alternate set
    # with it loaded and one with it unloaded, and the overhang alone
    p = live_patterns(3, [10] * 3, [8] * 3, (0,))
    assert spans_of(p) == [(1, 2), (0, 2), (1,), (0,)]
    assert [x["name"] for x in p][-1] == "cantilever span 1 only"
    # four spans, overhang at the left: also all-but-cantilever
    p = live_patterns(4, [10] * 4, [8] * 4, (0,))
    assert spans_of(p) == [(1, 2), (2, 3), (0, 2), (1, 3), (0,), (1, 2, 3)]
    assert p[-1]["name"] == "all spans but the cantilever" and len(p) == 4 + 2
    # overhangs at both ends
    p = live_patterns(4, [10] * 4, [8] * 4, (0, 3))
    assert spans_of(p) == [(1, 2), (0, 2), (1, 3), (0,), (3,)]
    assert (1, 2) in spans_of(p) and len(p) <= 6


def test_cantilever_rules_each_one_loaded_and_unloaded_when_needed():
    for n, c in ((3, 0), (4, 0), (5, 4), (4, 3), (6, 0)):
        sets = spans_of(live_patterns(n, [10] * n, [8] * n, (c,)))
        assert (c,) in sets                                              # worst case for the overhang itself
        back = c + 1 if c == 0 else c - 1
        assert any(back in s and c not in s for s in sets)               # back span loaded, overhang off
        assert any(c in s and len(s) > 1 for s in sets)                  # overhang loaded with other spans


def test_cantilever_index_validation():
    with pytest.raises(ValueError):
        live_patterns(4, 10, 8, (1,))                                    # an overhang is an end span
    with pytest.raises(ValueError):
        live_patterns(4, 10, 8, (4,))


def test_spans_without_live_load_are_never_loaded():
    pats = live_patterns(4, [10] * 4, [8, 8, 0, 8])
    assert pats and all(2 not in p["spans"] for p in pats)
    all_with_live = (0, 1, 3)
    assert all(p["spans"] != all_with_live for p in pats)
    # loading only the spans that carry live load is the caller's base case
    assert live_patterns(3, [10] * 3, [8, 0, 0]) == []


# ---------------------------------------------------------------- envelope helper

def test_envelope_elementwise_max_min():
    base = np.array([1.0, -2.0, 3.0])
    pats = [np.array([0.5, 1.0, -1.0]), np.array([-2.0, 0.0, 4.0]), np.array([0.0, 0.0, 0.0])]
    hi, lo = pattern_envelope(pats, base)
    assert hi.tolist() == [1.5, -1.0, 7.0]
    assert lo.tolist() == [-1.0, -2.0, 2.0]
    assert base.tolist() == [1.0, -2.0, 3.0]                            # inputs untouched


def test_envelope_accepts_mapping_and_2d_and_empty():
    base = np.array([[1.0, 2.0], [3.0, 4.0]])
    hi, lo = pattern_envelope({"a": np.ones((2, 2)), "b": -np.ones((2, 2))}, base)
    assert hi.tolist() == [[2.0, 3.0], [4.0, 5.0]] and lo.tolist() == [[0.0, 1.0], [2.0, 3.0]]
    hi, lo = pattern_envelope([], base)
    assert hi.tolist() == base.tolist() and lo.tolist() == base.tolist()
    assert hi is not base and lo is not base
    with pytest.raises(ValueError):
        pattern_envelope([np.zeros(3)], base)


# ---------------------------------------------------------------- the code's arrangements against a real solve

def test_three_span_envelope_by_hand():
    """Hand derivation (three-moment equation, L = 5, w_dead 10, w_live 8): the figures are in kN.m."""
    hi, lo, pats = line_envelope(3)
    assert len(pats) == 4
    # hogging at a support: both adjacent spans live: M_B = -L^2 (4*18 + 3*18 - 10)/60 = -48.333
    assert hogging(lo) == pytest.approx([-L * L * 116 / 60] * 2, abs=1e-9)
    # end span sagging: live on spans 1 and 3: M_B = -L^2 (4*18 + 3*10 - 18)/60 = -35, then
    # M(x) = 9 x (5 - x) - 7 x peaks at x = 19/9 with 361/9 = 40.111
    assert sagging(hi)[0] == pytest.approx(361 / 9, abs=2e-3)
    assert sagging(hi)[2] == pytest.approx(361 / 9, abs=2e-3)
    # middle span sagging: live on it alone, M_B = M_C = -35: 18 L^2 / 8 - 35 = 21.25
    assert sagging(hi)[1] == pytest.approx(21.25, abs=1e-9)


@pytest.mark.parametrize("n", [3, 4, 5, 6])
def test_envelope_sagging_equals_brute_force_over_all_arrangements(n):
    """Largest sagging in each span: the IS alternate sets give exactly what all 2^n arrangements give."""
    hi, lo, _ = line_envelope(n)
    bh, bl = brute_force([L] * n, [WD] * n, [WL] * n)
    assert sagging(hi) == pytest.approx(sagging(bh), abs=1e-9)


@pytest.mark.parametrize("n", [3, 4, 5, 6])
def test_envelope_hogging_against_brute_force(n):
    """Largest hogging at each support, the code's wording (two adjacent spans). Exact for three spans; for more,
    the every-other-span loads beyond the pair (part of the true worst arrangement) are not there, and the
    envelope is short of the true worst by 1.5-2.3 % (four and five spans) and 4.3 % (six spans, centre
    support) at live = 0.8 x dead. Never beyond the true worst."""
    hi, lo, _ = line_envelope(n)
    bh, bl = brute_force([L] * n, [WD] * n, [WL] * n)
    got, true = hogging(lo), hogging(bl)
    assert np.all(got >= true - 1e-9)
    shortfall = (got - true) / -true                                    # fraction of the true hogging not covered
    assert shortfall.max() < 0.05
    if n == 3:
        assert shortfall.max() == pytest.approx(0.0, abs=1e-12)
    else:
        assert shortfall.max() > 0.01                                   # the gap is real, not rounding


@pytest.mark.parametrize("n", [3, 4, 5, 6, 7])
def test_extended_patterns_equal_brute_force_hogging_and_sagging(n):
    """extended=True (pair + every other span beyond it) reproduces the worst of all 2^n arrangements."""
    hi, lo, pats = line_envelope(n, extended=True)
    bh, bl = brute_force([L] * n, [WD] * n, [WL] * n)
    assert len(pats) <= n + 2
    assert hogging(lo) == pytest.approx(hogging(bl), abs=1e-9)
    assert sagging(hi) == pytest.approx(sagging(bh), abs=1e-9)


def test_extended_patterns_by_hand_and_relation_to_the_default():
    assert live_patterns(3, 10, 8, extended=True) == live_patterns(3, 10, 8)        # nothing lies beyond a pair
    assert spans_of(live_patterns(4, 10, 8, extended=True)) == [(0, 1, 3), (1, 2), (0, 2, 3), (0, 2), (1, 3)]
    assert spans_of(live_patterns(6, 10, 8, extended=True))[:5] == [
        (0, 1, 3, 5), (1, 2, 4), (0, 2, 3, 5), (1, 3, 4), (0, 2, 4, 5)]
    for n in range(2, 12):
        d, e = live_patterns(n, 10, 8), live_patterns(n, 10, 8, extended=True)
        assert len(d) == len(e) <= n + 2
        for a, b in zip(d, e):
            assert set(a["spans"]) <= set(b["spans"]) and b["spans"] != tuple(range(n))


def test_envelope_numbers_for_three_and_four_spans_and_table_12():
    """The figures reported in the handback, and how they sit against IS 456 Table 12 (VERIFY coefficients:
    end span +1/12 dead, +1/10 live; interior span +1/16, +1/12; first interior support -1/10, -1/9; other
    interior supports -1/12, -1/9). Table 12 is partly conservative (interior spans) and not an envelope of
    the exact patterns (it can be a few % short at the supports next to the end supports)."""
    wd, wl = WD * L * L, WL * L * L
    t12 = {"end": wd / 12 + wl / 10, "interior": wd / 16 + wl / 12,
           "first": -(wd / 10 + wl / 9), "other": -(wd / 12 + wl / 9)}
    hi3, lo3, _ = line_envelope(3)
    s3, h3 = sagging(hi3), hogging(lo3)
    assert (s3[0], s3[1]) == pytest.approx((40.111, 21.250), abs=2e-3)
    assert h3[0] == pytest.approx(-48.333, abs=1e-3)
    hi4, lo4, _ = line_envelope(4)
    s4, h4 = sagging(hi4), hogging(lo4)
    assert s4 == pytest.approx([39.060, 25.173, 25.173, 39.060], abs=2e-3)
    assert h4 == pytest.approx([-50.0, -39.286, -50.0], abs=2e-3)
    for s in (s3, s4):
        assert s[0] <= t12["end"] and s[0] > 0.9 * t12["end"]            # end span: pattern slightly under Table 12
        assert max(s[1:-1]) < t12["interior"]                            # interior spans: Table 12 is conservative
    for first in (h3[0], h4[0]):
        assert -first > -t12["first"]                                    # exact pattern hogging above Table 12 ...
        assert -first < 1.07 * -t12["first"]                             # ... by under 7 %
    assert -h4[1] < -t12["other"]                                        # centre support of four spans: below Table 12


# ---------------------------------------------------------------- unequal loads and spans, and an overhang

def test_unequal_spans_and_loads_still_match_brute_force_sagging():
    lens = [4.0, 6.5, 5.0, 3.5]
    dead = [14.0, 9.0, 11.0, 12.0]
    live = [10.0, 11.0, 7.0, 9.0]
    assert needs_patterns(dead, live)
    hi, lo, _ = line_envelope(4, lens=lens, dead=dead, live=live)
    bh, bl = brute_force(lens, dead, live)
    assert sagging(hi) == pytest.approx(sagging(bh), abs=1e-9)
    assert np.all(hogging(lo) >= hogging(bl) - 1e-9)
    assert ((hogging(lo) - hogging(bl)) / -hogging(bl)).max() < 0.03


@pytest.mark.parametrize("extended", [False, True])
def test_overhang_line_against_brute_force(extended):
    """Overhang (2 m) + three 5 m spans: the continuous part is solved with the overhang's determinate moment
    -w Lc^2/2 at its support, which depends on whether the overhang carries live load."""
    lc = 2.0
    wd, wl = WD, WL
    lens = [L] * 3

    def cant_moment(loaded):
        return -((wd + (wl if loaded else 0.0)) * lc * lc / 2)

    def solve(live_flags, cant_on):
        w = [wd + wl * f for f in live_flags]
        return solve_line(lens, w, m_left=cant_moment(cant_on))

    pats = live_patterns(4, [wd] * 4, [wl] * 4, (0,), extended=extended)
    # envelope over the module's patterns (index 0 is the overhang, 1..3 the continuous spans), plus all loaded
    res = []
    for p in pats:
        flags = [1 if (i + 1) in p["spans"] else 0 for i in range(3)]
        on = 0 in p["spans"]
        w = [wl * f for f in flags]
        res.append(solve_line(lens, w, m_left=-(wl * lc * lc / 2 if on else 0.0)))
    res.append(solve_line(lens, [wl] * 3, m_left=-(wl * lc * lc / 2)))
    base = solve_line(lens, [wd] * 3, m_left=-(wd * lc * lc / 2))
    hi, lo = pattern_envelope(res, base)
    hi, lo = np.maximum(hi, base), np.minimum(lo, base)
    bh = bl = None
    for flags in itertools.product((0, 1), repeat=3):
        for on in (False, True):
            t = solve(flags, on)
            bh = t if bh is None else np.maximum(bh, t)
            bl = t if bl is None else np.minimum(bl, t)
    assert sagging(hi) == pytest.approx(sagging(bh), abs=1e-9)           # every span's worst sagging is covered
    # the support next to the overhang is determinate: hogging = overhang moment with its live load on
    assert lo[0, 0] == pytest.approx(-((wd + wl) * lc * lc / 2))
    assert lo[0, 0] == pytest.approx(bl[0, 0])
    # back span: its worst sagging has the overhang unloaded, and loading it relieves that span
    assert sagging(hi)[0] > solve_line(lens, [wd + wl, wd, wd], m_left=cant_moment(True)).max(axis=1)[0] - 1e-9
    back_pattern = [p for p in pats if 1 in p["spans"] and 0 not in p["spans"]]
    assert back_pattern
    # hogging at the other supports: below the true worst by 2 % (code wording) or not at all (extended)
    assert np.all(hogging(lo) >= hogging(bl) - 1e-9)
    gap = ((hogging(lo) - hogging(bl)) / -hogging(bl)).max()
    assert gap == pytest.approx(0.0, abs=1e-9) if extended else 0.0 < gap < 0.03
