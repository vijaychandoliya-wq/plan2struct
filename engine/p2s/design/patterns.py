"""Pattern (chequerboard) loading of continuous beams, IS 456:2000 cl 22.4.1. Pure functions, no analysis.

A continuous beam is not worst-loaded with the full live load on every span. Cl 22.4.1 asks for the dead
load on all spans together with the live load arranged as

  (a) on two adjacent spans (this gives the largest hogging moment at the support between them), and
      on alternate spans (this gives the largest sagging moment in the loaded spans);
  (b) on all spans when the design live load is not more than three quarters of the design dead load,
      which is why :func:`needs_patterns` can switch the whole exercise off.

The analysis is linear, so a pattern needs only the response to its live load acting alone: the design
combination for pattern k is  base + live_k  where ``base`` is the response to everything that is on every
span (dead load, and whichever other factored cases belong to the combination) and ``live_k`` the factored
live response of the loaded spans of pattern k. :func:`pattern_envelope` takes the elementwise maximum and
minimum over k. The caller still takes the envelope of that with its own "all spans loaded" combination,
which is the pattern the functions here never return.

Cantilevers and overhangs. A cantilever (an overhang past the last support) has a bending moment at its
support that is statically determinate, and it affects the back span in the opposite sense to its own span:
its live load relieves the sagging in the back span (it hogs the support) while the cantilever itself is
always worst with its live load on. So the back span wants the cantilever unloaded and the cantilever wants
itself loaded, and the pattern list is built so that both are present:

* the cantilever counts as a span for the parity of the alternate-span sets, so one of the two alternate
  sets has the back span loaded and the cantilever unloaded (worst sagging in the back span) and the other
  has the cantilever loaded;
* ``cantilever c only`` (live on the cantilever, nothing elsewhere) is returned for every cantilever; it is
  the worst case for the cantilever's own moment and for the hogging at its support, so the adjacent-pair
  pattern at that support (same support moment, as it is determinate) is dropped;
* ``all but cantilever`` (live on every span except the cantilevers) is returned as well; it is the worst case
  for the back span with its neighbours loaded and the cantilever unloaded, a conservative companion to the
  pair patterns that costs one more analysis.

There are never more than ``n_spans + 2`` patterns, the "all spans" arrangement is never among them, and the
list is the same for the same input (pairs from the left, then the two alternate sets, then the cantilever
patterns). Spans that carry no live load are never "loaded": they are left out of every set and a set that
becomes the same as all spans-with-live-load is dropped, since that is the caller's base case.

IS 456 Table 12 (VERIFY coefficients against the BIS copy): for three or more spans within 15 % of each
other and uniform loads the code gives moment coefficients (x w L^2) instead of an analysis; they are NOT a
substitute for these patterns on unequal spans or point loads, and they are of a different kind: they are
approximate, partly conservative (interior spans) and partly not (the support next to the end support when
the live load is large), see the comparison in tests/test_patterns.py.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np

LIVE_TO_DEAD = 0.75          # cl 22.4.1(b): all spans loaded when design live <= 0.75 design dead
_REL_TOL = 1e-9


def _per_span(x, n: int | None, what: str) -> np.ndarray:
    a = np.atleast_1d(np.asarray(x, dtype=float))
    if a.ndim != 1:
        raise ValueError(f"{what}: expected one value per span")
    if n is not None and a.size == 1 and n != 1:
        a = np.full(n, float(a[0]))                   # one value for the whole line
    if n is not None and a.size != n:
        raise ValueError(f"{what}: {a.size} values for {n} spans")
    if np.any(a < 0):
        raise ValueError(f"{what}: loads cannot be negative")
    return a


def needs_patterns(dead, live) -> bool:
    """Cl 22.4.1(b): False when the design live load is at most 0.75 x the design dead load on every span
    (all spans loaded is then enough), True when it is more on any span. False for a one-span line and for
    a line with no live load. ``dead`` and ``live`` are per-span uniform design loads in the same unit (a
    scalar is one span); both must have the same number of spans."""
    d = _per_span(dead, None, "dead")
    lv = _per_span(live, None, "live")
    if d.size != lv.size:
        raise ValueError(f"dead has {d.size} spans but live has {lv.size}")
    if d.size < 2:
        return False
    return bool(np.any(lv > LIVE_TO_DEAD * d * (1.0 + _REL_TOL)))


def live_patterns(n_spans: int, dead, live, cantilever_spans: Sequence[int] = (), *,
                  extended: bool = False) -> list[dict]:
    """Live-load arrangements to add to the dead load on all spans, cl 22.4.1(a): ``[{"name", "spans"}]``.

    ``n_spans`` spans in the line (cantilevers included, numbered 0..n_spans-1 along the line); ``dead`` and
    ``live`` per-span design loads (a scalar applies to every span); ``cantilever_spans`` the indices of the
    overhangs, which can only be the first and the last span of the line. ``spans`` is the tuple of loaded
    span indices. Returns [] when :func:`needs_patterns` is False (live <= 0.75 dead everywhere) or when there
    is a single span. See the module docstring for the cantilever rules and the ordering.

    ``extended=False`` (default) is the code's wording: two adjacent spans. ``extended=True`` adds to each
    pair every second span beyond it on both sides (spans i-2, i-4, ... and i+3, i+5, ...), which is what the
    influence line asks for: loads on those spans also hog the support. The count is unchanged; the largest
    hogging moment at a support is then exact (equal to the worst of all 2^n arrangements) instead of up to
    ~2 % short for five spans and ~4 % for six equal spans at live = 0.8 x dead (tests/test_patterns.py)."""
    n = int(n_spans)
    if n < 1:
        raise ValueError("n_spans must be at least 1")
    d = _per_span(dead, n, "dead")
    lv = _per_span(live, n, "live")
    cants = sorted({int(c) for c in cantilever_spans})
    for c in cants:
        if c not in (0, n - 1):
            raise ValueError(f"cantilever span {c}: only the first and last span of a line can be an overhang")
    if n < 2 or not needs_patterns(d, lv):
        return []
    loaded = [i for i in range(n) if lv[i] > 0]               # spans that can carry live load
    all_set = tuple(loaded)

    cand: list[tuple[str, tuple[int, ...]]] = []
    for i in range(n - 1):                                    # adjacent pairs at each interior support
        if i in cants or i + 1 in cants:
            continue                                          # support moment next to a cantilever is determinate
        s = (i, i + 1)
        if extended:
            s = tuple(sorted({i, i + 1, *range(i - 2, -1, -2), *range(i + 3, n, 2)}))
        cand.append((f"adjacent spans {i + 1}+{i + 2}" + (" and alternates beyond" if len(s) > 2 else ""), s))
    for p in (0, 1):                                          # alternate sets, parity counted through the cantilever
        s = tuple(range(p, n, 2))
        cand.append(("alternate spans " + ",".join(str(i + 1) for i in s), s))
    for c in cants:
        cand.append((f"cantilever span {c + 1} only", (c,)))
    if cants:
        rest = tuple(i for i in range(n) if i not in cants)
        cand.append(("all spans but the cantilever" + ("s" if len(cants) > 1 else ""), rest))

    out: list[dict] = []
    seen: set[tuple[int, ...]] = set()
    for name, s in cand:
        s = tuple(i for i in s if lv[i] > 0)
        if not s or s == all_set or s in seen:
            continue
        seen.add(s)
        out.append({"name": name, "spans": s})
    return out[: n + 2]


def pattern_envelope(results_by_pattern: Sequence | Mapping, base) -> tuple[np.ndarray, np.ndarray]:
    """Elementwise (maximum, minimum) over the live patterns k of ``base + live_k``.

    ``base`` is the response vector of everything that acts on all spans (the dead-load combination, any
    other factored cases of it), already factored; ``results_by_pattern`` holds, per pattern k, the response
    vector to the factored live load of that pattern's loaded spans acting alone (a sequence of arrays, or a
    mapping name -> array; all the same shape as ``base``). Analysis is linear, so base + live_k is the
    response to dead load plus pattern k. With no patterns both outputs are copies of ``base``; the caller
    still envelopes the result with its "all spans loaded" combination."""
    b = np.asarray(base, dtype=float)
    items = list(results_by_pattern.values() if isinstance(results_by_pattern, Mapping) else results_by_pattern)
    if not items:
        return b.copy(), b.copy()
    stack = np.stack([np.asarray(r, dtype=float) for r in items])
    if stack.shape[1:] != b.shape:
        raise ValueError(f"pattern results are {stack.shape[1:]} but base is {b.shape}")
    tot = stack + b
    return tot.max(axis=0), tot.min(axis=0)
