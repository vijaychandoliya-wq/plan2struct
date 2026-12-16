"""Beam roles (phase F2): plinth, spandrel, tie, floor.

The user can say what a beam is; otherwise it is read from where it stands. A beam on the plinth level is a plinth
beam. A floor beam that edges the floor plate (a slab panel on one side and nothing on the other) or that carries a
balcony slab is a spandrel: its torsion is real, not incidental. Everything else is a floor beam. A tie is only
ever asked for: it carries no slab, so it has no flange."""
from __future__ import annotations

TOL = 0.01


def panel_sides(bm, panels) -> set:
    """Sides ("lo", "hi") of a beam that have a panel of any kind (slab, cantilever, stair, lift) against them at its
    midpoint; lo is the side of smaller coordinate across the beam."""
    mx, my = (bm.x1 + bm.x2) / 2, (bm.y1 + bm.y2) / 2
    out = set()
    for p in panels:
        if bm.horizontal:
            if not (p.x0 - TOL <= mx <= p.x1 + TOL):
                continue
            if abs(p.y0 - bm.y1) < TOL:
                out.add("hi")
            elif abs(p.y1 - bm.y1) < TOL:
                out.add("lo")
        else:
            if not (p.y0 - TOL <= my <= p.y1 + TOL):
                continue
            if abs(p.x0 - bm.x1) < TOL:
                out.add("hi")
            elif abs(p.x1 - bm.x1) < TOL:
                out.add("lo")
    return out


def resolve(bm, panels, hung: bool = False) -> tuple[str, str]:
    """(role, why) of a beam: what it was set to, or what its position says. `hung`: the analysis hangs a balcony
    slab's moment on this beam (it has no back-span to take it), whichever beam of the line it is."""
    want = getattr(bm, "role", "auto")
    if want in ("tie", "spandrel", "plinth"):
        return want, "set by the user"
    if bm.group == "plinth":
        return "plinth", "on the plinth level"
    if hung or any(p.kind == "cantilever" and p.support_beam == bm.id for p in panels):
        return "spandrel", "carries a balcony slab"
    if len(panel_sides(bm, panels)) == 1:
        return "spandrel", "edges the floor plate"
    return "floor", "inside the floor plate"
