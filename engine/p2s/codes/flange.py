"""IS 456:2000 flanged (T and L) beams: effective flange width and flexure in sagging.

Units N, mm, N/mm^2 like codes/is456.py. Hogging moments put the flange in tension, so a flanged beam is
designed as a rectangle of width bw there (use is456.design_flexure); everything below is for sagging.

Clauses: cl 23.1.2 (effective flange width), Annex G-2.2 (flanged beams: limiting moment of resistance and
moment of resistance when the neutral axis is below the flange), G-1.1 / G-1.2 (the rectangular and doubly
reinforced forms they build on), cl 38.1 (strain compatibility), cl 26.5.1.1(a) is not touched here.

The flexure functions use the Annex G block, as codes/is456.py does for rectangles:

* neutral axis inside the flange (xu <= Df): the section is a rectangle bf wide: C = 0.36 fck bf xu acting
  0.42 xu below the top;
* neutral axis below the flange: the web carries 0.36 fck bw xu (0.42 xu below the top) and the outstand of
  the flange carries 0.45 fck (bf - bw) yf acting yf/2 below the top, with yf = Df when Df/d <= 0.2 and
  yf = 0.15 xu + 0.65 Df (not more than Df) otherwise.  The 0.45 is the code's rounding of the parabola-
  rectangle peak 0.446 fck; VERIFY against the BIS copy before release.

The two formulas do not meet at xu = Df when Df/d <= 0.2 (the outstand jumps from the 0.36 average block to
the full 0.45 fck plateau: a step of 15-20 % of the moment at that point for typical sections, from the code's
own simplification; for Df/d > 0.2 the jump is under 1 %). For moments inside that step the functions below
interpolate the concrete lever arm between the two formulas and take the force from equilibrium, so that
design and capacity are continuous, monotonic and agree with each other. Only Annex G is used here: the
polygon strain-compatibility kernel (codes/section.py) is the independent oracle in the tests.

Steel: with Annex G, a flanged section near Mu,lim can need up to about 2-3 % more tension steel than the same
moment on a rectangle bw wide designed *with* compression steel (whose lever arm d - dc is longer than the
flange's); the total steel (tension + compression) is always less, and for moments the rectangle carries as a
singly reinforced section the flanged tension steel is never more.
"""
from __future__ import annotations

from . import is456
from .is456 import FCD_FACTOR, FlexureResult, steel_stress, xu_max_ratio

OUTSTAND_FACTOR = 0.45      # Annex G-2.2: flange outstand stress, x fck (VERIFY; 0.4467 is the block's peak)
THIN_FLANGE = 0.2           # Annex G-2.2: Df/d at or below which yf = Df


# ---------------------------------------------------------------- effective width (cl 23.1.2)

def effective_flange(kind: str, bw: float, Df: float, l0: float, *, clear_left: float | None = None,
                     clear_right: float | None = None, isolated: bool = False) -> float:
    """Effective flange width bf, cl 23.1.2.

    kind "T" (slab both sides of the web) or "L" (one side). l0 is the distance between the points of zero
    moment (for a continuous beam, about 0.7 x the span; the caller decides). Continuous beams:
        T: bf = l0/6 + bw + 6 Df        L: bf = l0/12 + bw + 3 Df
    Isolated beams (the flange is the only slab):
        T: bf = l0/(l0/bw + 4) + bw     L: bf = 0.5 l0/(l0/bw + 4) + bw
    In no case more than bw plus half the sum of the clear distances to the adjacent beams: clear_left and
    clear_right are those clear distances (None for a side with no neighbouring beam, which adds nothing to
    the sum). The cap is applied to whatever distances are given, so an L beam is given the one side that
    has slab; a T beam with a neighbour on one side only is capped by that side alone (the safe reading).
    The result is never less than bw."""
    if kind not in ("T", "L"):
        raise ValueError(f"flange kind {kind!r}: expected 'T' or 'L'")
    if bw <= 0 or Df <= 0 or l0 <= 0:
        raise ValueError("effective_flange needs positive bw, Df and l0")
    for c in (clear_left, clear_right):
        if c is not None and c < 0:
            raise ValueError("clear distances to adjacent beams cannot be negative")
    if isolated:
        k = l0 / (l0 / bw + 4.0)
        bf = k + bw if kind == "T" else 0.5 * k + bw
    elif kind == "T":
        bf = l0 / 6.0 + bw + 6.0 * Df
    else:
        bf = l0 / 12.0 + bw + 3.0 * Df
    given = [c for c in (clear_left, clear_right) if c is not None]
    if given:
        bf = min(bf, bw + 0.5 * sum(given))
    return max(bf, bw)


# ---------------------------------------------------------------- Annex G-2.2 block

def _yf(xu: float, Df: float, d: float) -> float:
    if Df / d <= THIN_FLANGE:
        return Df
    return min(0.15 * xu + 0.65 * Df, Df)


def _web(xu: float, fck: float, bf: float, bw: float, Df: float, d: float) -> tuple[float, float]:
    """(concrete force, its moment about the tension steel at depth d) with the neutral axis below the flange."""
    yf = _yf(xu, Df, d)
    cw = 0.36 * fck * bw * xu
    cf = OUTSTAND_FACTOR * fck * (bf - bw) * yf
    return cw + cf, cw * (d - 0.42 * xu) + cf * (d - 0.5 * yf)


def _flange(xu: float, fck: float, bf: float, d: float) -> tuple[float, float]:
    """The same for a neutral axis inside the flange: a rectangle bf wide."""
    c = 0.36 * fck * bf * xu
    return c, c * (d - 0.42 * xu)


def _is_rectangle(bf: float, bw: float, Df: float, d: float) -> bool:
    return bf <= bw or Df >= d


def mu_lim_flanged(fck: float, fy: float, bf: float, bw: float, Df: float, d: float) -> float:
    """Limiting moment of resistance of a flanged section in sagging, Annex G-2.2.

    xu,max <= Df: the section is a rectangle bf wide. Otherwise the web and outstand terms at xu,max, with
    yf = Df for Df/d <= 0.2 and yf = 0.15 xu,max + 0.65 Df (not over Df) beyond."""
    if _is_rectangle(bf, bw, Df, d):
        return is456.mu_lim(fck, fy, max(bf, bw), d)
    xm = xu_max_ratio(fy) * d
    if xm <= Df:
        return is456.mu_lim(fck, fy, bf, d)
    return _web(xm, fck, bf, bw, Df, d)[1]


# ---------------------------------------------------------------- moment of resistance by strain compatibility

def moment_capacity_flanged(ast: float, asc: float, fck: float, fy: float, bf: float, bw: float, Df: float,
                            d: float, dc: float) -> float:
    """Sagging moment of resistance of a T or L section with tension steel ast at depth d and compression
    steel asc at dc from the top, by strain compatibility (cl 38.1, as is456.moment_capacity does for a
    rectangle: neutral axis from force equilibrium, the compression steel's stress less the concrete it
    displaces, the Annex G block above). A rectangle (bf <= bw, or Df >= d) is is456.moment_capacity."""
    if ast <= 0:
        return 0.0
    if _is_rectangle(bf, bw, Df, d):
        return is456.moment_capacity(ast, asc, fck, fy, max(bf, bw), d, dc)
    fcc = FCD_FACTOR * fck

    def steel(xu):
        est = 0.0035 * (d - xu) / xu
        esc = 0.0035 * (xu - dc) / xu
        fst = float(steel_stress(abs(est), fy)) * (1 if est >= 0 else -1)
        fsc = float(steel_stress(abs(esc), fy)) * (1 if esc >= 0 else -1)
        return ast * fst, asc * ((fsc - fcc) if esc > 0 else fsc)

    def balance(xu, inside):
        t, cs = steel(xu)
        c = (_flange(xu, fck, bf, d) if inside else _web(xu, fck, bf, bw, Df, d))[0]
        return c + cs - t

    def bisect(lo, hi, inside):
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            if balance(mid, inside) > 0:
                hi = mid
            else:
                lo = mid
        return 0.5 * (lo + hi)

    gap = False
    if balance(Df, True) >= 0:
        xu, inside = bisect(1e-3 * d, Df, True), True
    elif balance(Df, False) <= 0:
        xu, inside = bisect(Df, d, False), False
    else:
        xu, inside, gap = Df, False, True
    t, cs = steel(xu)
    if gap:
        c_need = t - cs                                       # concrete force needed at xu = Df
        c_l, m_l = _flange(Df, fck, bf, d)
        c_r, m_r = _web(Df, fck, bf, bw, Df, d)
        s = (c_need - c_l) / (c_r - c_l)
        arm = m_l / c_l + s * (m_r / c_r - m_l / c_l)
        m = c_need * arm
    else:
        m = (_flange(xu, fck, bf, d) if inside else _web(xu, fck, bf, bw, Df, d))[1]
    if asc > 0:
        m += cs * (d - dc)
    return m


# ---------------------------------------------------------------- design

def _gap_force(mu: float, c_l: float, m_l: float, c_r: float, m_r: float) -> float:
    """Concrete force T (N) at xu = Df whose blended moment is mu, c_l < T < c_r (m_l < mu <= m_r)."""
    a_l, a_r = m_l / c_l, m_r / c_r

    def m(t):
        return t * (a_l + (t - c_l) / (c_r - c_l) * (a_r - a_l))

    lo, hi = c_l, c_r
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if m(mid) < mu:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def design_flexure_flanged(mu: float, fck: float, fy: float, bf: float, bw: float, Df: float, d: float,
                           d_comp: float) -> FlexureResult:
    """Tension steel (and compression steel above the limit) for sagging moment mu (N.mm) on a T or L section.

    Neutral axis in the flange (mu up to 0.36 fck bf Df (d - 0.42 Df)): exactly is456.design_flexure with
    b = bf. Below the flange: xu from Annex G-2.2 solved by bisection, Ast = (0.36 fck bw xu +
    0.45 fck (bf - bw) yf) / (0.87 fy); in the step between the two formulas (Df/d <= 0.2) the blend
    described in the module docstring. Above the flanged Mu,lim: doubly reinforced at xu,max, as
    is456.design_flexure does. A rectangle (bf <= bw, or Df >= d, or xu,max <= Df) is design_flexure at bf.
    ``mu_lim`` of the result is the flanged limit."""
    mu = abs(mu)
    if _is_rectangle(bf, bw, Df, d):
        return is456.design_flexure(mu, fck, fy, max(bf, bw), d, d_comp)
    xm = xu_max_ratio(fy) * d
    if xm <= Df:
        return is456.design_flexure(mu, fck, fy, bf, d, d_comp)
    mlim = mu_lim_flanged(fck, fy, bf, bw, Df, d)
    c_l, m_l = _flange(Df, fck, bf, d)
    if mu <= m_l:                                             # neutral axis inside the flange
        r = is456.design_flexure(mu, fck, fy, bf, d, d_comp)
        return FlexureResult(r.ast, r.asc, r.doubly, mlim)
    c_r, m_r = _web(Df, fck, bf, bw, Df, d)
    fyd = 0.87 * fy
    if m_r > m_l and mu <= m_r:                               # in the step between the two formulas
        if c_r - c_l <= 1e-9 * c_l:                           # same force, a slightly longer arm (Df/d > 0.2):
            return FlexureResult(c_r * (1 + 1e-9) / fyd, 0.0, False, mlim)   # just past xu = Df
        return FlexureResult(_gap_force(mu, c_l, m_l, c_r, m_r) / fyd, 0.0, False, mlim)
    if mu <= mlim:
        lo, hi = Df, xm
        for _ in range(80):
            mid = 0.5 * (lo + hi)
            if _web(mid, fck, bf, bw, Df, d)[1] < mu:
                lo = mid
            else:
                hi = mid
        c = _web(0.5 * (lo + hi), fck, bf, bw, Df, d)[0]
        return FlexureResult(c / fyd, 0.0, False, mlim)
    c_lim = _web(xm, fck, bf, bw, Df, d)[0]
    esc = 0.0035 * (1 - d_comp / xm)
    fsc = float(steel_stress(esc, fy))
    fcc = FCD_FACTOR * fck
    asc = (mu - mlim) / ((fsc - fcc) * (d - d_comp))
    return FlexureResult(c_lim / fyd + asc * (fsc - fcc) / fyd, asc, True, mlim)
