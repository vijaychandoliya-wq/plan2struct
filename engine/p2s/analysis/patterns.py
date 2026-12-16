"""Live-load patterns on the continuous beam lines of a model (IS 456:2000 cl 22.4.1).

A *line* is the beams of one gridline at one level (`Beam.line`); a *span* is the stretch of it between two
columns, which can be several beam elements when other beams frame into it. A line whose imposed load is more
than three quarters of its dead load on some span (cl 22.4.1(b)) gets the live-load arrangements of
:mod:`p2s.design.patterns`; every other line keeps the full imposed load on every span.

The arrangements of all lines are put into shared load cases LLP1, LLP2, ...: case k carries, on each patterned
line, that line's k-th arrangement, and the full imposed load everywhere else. The analysis is linear, so beam
design gets its pattern combinations by swapping LL for LLPk in the combinations that contain LL; the other
lines in the case are only further admissible live-load arrangements, which can only add to an envelope.
Columns, footings and slabs keep the full LL.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..design.patterns import live_patterns
from .frame3d import LoadCase


@dataclass
class Line:
    level: str
    line: str
    keys: list[str]                       # beam keys ("Level:Bk"), in order along the line
    spans: list[list[str]]                # the keys of each span, in order
    dead: list[float]                     # mean dead UDL per span, kN/m
    live: list[float]
    cantilevers: list[int] = field(default_factory=list)
    patterns: list[dict] = field(default_factory=list)     # {"name", "spans"}: the arrangements, [] when not needed

    @property
    def ratio(self) -> float:
        return max((lv / d for lv, d in zip(self.live, self.dead) if d > 0), default=0.0)


@dataclass
class PatternSet:
    lines: list[Line] = field(default_factory=list)
    cases: list[LoadCase] = field(default_factory=list)    # LLP1.. in order
    by_key: dict = field(default_factory=dict)             # beam key -> (line index, span index)

    @property
    def names(self) -> list[str]:
        return [c.name for c in self.cases]

    def patterned(self) -> list[Line]:
        return [ln for ln in self.lines if ln.patterns]

    def for_key(self, key: str) -> tuple[Line, int] | None:
        hit = self.by_key.get(key)
        return None if hit is None else (self.lines[hit[0]], hit[1])


def _total(case: LoadCase, e: int) -> float:
    """Total downward load on element e (kN), from its distributed pieces."""
    return -sum((b - a) * (qa + qb) / 2 for a, b, qa, qb in case.dist.get(e, ()))


def lines_of(m) -> list[Line]:
    """The continuous lines of the model's beams and their spans, with the mean dead and live load on each."""
    f = m.frame
    bm_of = {b.id: b for b in m.scheme.beams}
    cols = {(round(c.x, 3), round(c.y, 3)) for c in m.scheme.columns}
    touch: dict[int, int] = {}
    for el in f.elements:
        for n in (el.n1, el.n2):
            touch[n] = touch.get(n, 0) + 1
    def _tip(n: int) -> bool:
        return touch[n] == 1 and not f.is_support(n)          # nothing else on the node, and it is not a support

    groups: dict[tuple, list] = {}
    for key, e in m.beam_el.items():
        level, bid = key.split(":")
        bm = bm_of[bid]
        if bm.line:
            groups.setdefault((level, bm.group, bm.line), []).append((key, e, bm))

    out = []
    for (level, _group, line), items in groups.items():
        horiz = items[0][2].horizontal
        ax = 0 if horiz else 1

        def span_of(item):
            el = f.elements[item[1]]
            a, b = f.xyz[el.n1][ax], f.xyz[el.n2][ax]
            return min(a, b), max(a, b), el
        items.sort(key=lambda it: span_of(it)[0])
        chain, chains = [], []
        for it in items:                                           # pieces that touch end to end
            lo, hi, _ = span_of(it)
            if chain and abs(lo - span_of(chain[-1])[1]) > 1e-6:
                chains.append(chain)
                chain = []
            chain.append(it)
        chains.append(chain)
        for chain in chains:
            spans, cur = [], []
            for it in chain:
                cur.append(it)
                _, hi, el = span_of(it)
                n_hi = el.n2 if f.xyz[el.n2][ax] >= f.xyz[el.n1][ax] else el.n1
                if (round(f.xyz[n_hi][0], 3), round(f.xyz[n_hi][1], 3)) in cols and it is not chain[-1]:
                    spans.append(cur)
                    cur = []
            if cur:
                spans.append(cur)
            dead, live, cants = [], [], []
            for i, sp in enumerate(spans):
                length = sum(f.length(e) for _, e, _ in sp)
                dead.append(sum(_total(m.cases["DL"], e) for _, e, _ in sp) / length)
                live.append(sum(_total(m.cases["LL"], e) for _, e, _ in sp) / length)
                first, last = sp[0], sp[-1]
                el0, el1 = span_of(first)[2], span_of(last)[2]
                lo_node = el0.n1 if f.xyz[el0.n1][ax] <= f.xyz[el0.n2][ax] else el0.n2
                hi_node = el1.n2 if f.xyz[el1.n2][ax] >= f.xyz[el1.n1][ax] else el1.n1
                if (i == 0 and _tip(lo_node)) or (i == len(spans) - 1 and _tip(hi_node)):
                    cants.append(i)
            ln = Line(level, line, [k for it in chain for k in (it[0],)], [[k for k, _, _ in sp] for sp in spans],
                      dead, live, sorted(set(cants)))
            out.append(ln)
    return out


def build(m) -> PatternSet:
    """Lines, their arrangements, and the shared load cases LLP1.. for the model (empty when no line needs one)."""
    ps = PatternSet(lines=lines_of(m))
    for i, ln in enumerate(ps.lines):
        for j, sp in enumerate(ln.spans):
            for k in sp:
                ps.by_key[k] = (i, j)
        if len(ln.spans) > 1:
            # extended: each adjacent pair plus every second span beyond it, the influence-line worst case (the code's
            # two adjacent spans alone fall up to ~4 % short of the largest support moment on six spans)
            ln.patterns = live_patterns(len(ln.spans), ln.dead, ln.live, ln.cantilevers, extended=True)
    count = max((len(ln.patterns) for ln in ps.lines), default=0)
    ll = m.cases["LL"]
    elem_of = {k: e for k, e in m.beam_el.items()}
    for k in range(count):
        case = LoadCase(f"LLP{k + 1}")
        case.nodal = {n: v.copy() for n, v in ll.nodal.items()}
        case.master = {n: v.copy() for n, v in ll.master.items()}
        dropped = set()
        for ln in ps.lines:
            if k < len(ln.patterns):
                on = set(ln.patterns[k]["spans"])
                for j, sp in enumerate(ln.spans):
                    if j not in on:
                        dropped.update(elem_of[key] for key in sp)
        case.dist = {e: list(p) for e, p in ll.dist.items() if e not in dropped}
        case.torque = {e: list(p) for e, p in ll.torque.items() if e not in dropped}
        ps.cases.append(case)
        m.cases[case.name] = case
    return ps
