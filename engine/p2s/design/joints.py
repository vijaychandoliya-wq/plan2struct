"""Beam-column joint shear, IS 13920:2016 cl 9 (units N, mm, kNm in the beam records).

The horizontal shear across a joint is the pull of the beam bars at the column faces, taken at 1.25 fy, less the
shear of the columns above and below. For sway one way the top bars of one beam and the bottom bars of the
other are in tension, for sway the other way the reverse, so both are tried. The strength is
coef x sqrt(fck) x Aej, with the coefficient set by how many faces carry a beam wide enough to confine them."""
from __future__ import annotations

from ..codes import is13920


def confined(bd, face_width: float) -> bool:
    """A beam confines the joint face it frames into when it is rigid or pinned there (not detached) and covers
    3/4 of the face's width."""
    return bd is not None and bd["b"] >= is13920.JOINT_CONFINING_WIDTH * face_width


def joint_shear(fck: float, fy: float, left, right, wj: float, bc: float, h: float, faces: int,
                at_left: str = "rigid", at_right: str = "rigid", opposite: bool = False) -> dict | None:
    """Shear demand and strength of one joint for beams along one axis.

    left / right: the beam ending at the column, and the one starting from it (beam records), or None.
    wj: column depth along the beams, bc: column breadth across them, h: storey height (mm), faces: faces confined,
    opposite: the confined faces of a two-face joint are opposite each other.
    at_left / at_right: the beam's end condition at this joint; only a rigid end can pull on the joint.
    Returns None when no beam can load the joint along this axis."""
    def pull(bd, kind, bars):
        return 0.0 if bd is None or kind != "rigid" else is13920.JOINT_BAR_STRESS * fy * bd["prov"][bars]

    top_l, bot_l = pull(left, at_left, "top_R"), pull(left, at_left, "bot")
    top_r, bot_r = pull(right, at_right, "top_L"), pull(right, at_right, "bot")
    cap_l = left["cap"]["R"] if left is not None and at_left == "rigid" else (0.0, 0.0)
    cap_r = right["cap"]["L"] if right is not None and at_right == "rigid" else (0.0, 0.0)
    # sway one way: left hogs and right sags; the other way: left sags and right hogs
    cases = (("hog left, sag right", top_l + bot_r, (cap_l[0] + cap_r[1]) * 1e6),
             ("sag left, hog right", bot_l + top_r, (cap_l[1] + cap_r[0]) * 1e6))
    name, t, mb = max(cases, key=lambda c: c[1])
    if t <= 0.0:
        return None
    v_col = is13920.CAPACITY_SHEAR_FACTOR * mb / h
    vj = t - v_col
    bb = max(bd["b"] for bd in (left, right) if bd is not None)
    bj = is13920.joint_effective_width(bc, bb, wj)
    vc = is13920.joint_shear_strength(fck, bj, wj, faces, opposite)
    return {"Vj": float(vj) / 1e3, "Vc": float(vc) / 1e3, "ratio": float(vj / vc), "ok": bool(vj <= vc), "faces": int(faces),
            "coef": is13920.joint_shear_coefficient(faces, opposite), "bj": float(bj), "wj": float(wj),
            "Aej": float(bj * wj), "bb": float(bb), "T": float(t) / 1e3, "Vcol": float(v_col) / 1e3, "sway": name}


def grow_for_joint(fck: float, fy: float, beams_at: dict, b: float, d: float, h: float, fixed: tuple = (),
                   step: float = 50.0, limit: float = 750.0):
    """Smallest rectangular column (b along X, d along Y, mm) at least as big as (b, d) for which every axis of
    the joint passes, growing the smaller dimension first (as the pipeline's other column growth does), in 50 mm steps.
    Growing a column can cost the joint a confined face (the beams must cover 3/4 of its width), so the joint
    is re-evaluated at every size. Returns None when nothing up to `limit` passes or the sizes are fixed."""
    def passes(bb_, dd_):
        sizes = {"X": (bb_, dd_), "Y": (dd_, bb_)}
        conf = {ax: tuple(confined(bd, sizes[ax][1]) for bd in pair) for ax, pair in beams_at.items()}
        faces = sum(sum(c) for c in conf.values())
        opposite = any(all(c) for c in conf.values())
        for ax, (left, right) in beams_at.items():
            wj, bc = sizes[ax]
            r = joint_shear(fck, fy, left, right, wj, bc, h, faces, "rigid", "rigid", opposite)
            if r is not None and not r["ok"]:
                return False
        return True

    nb, nd = b, d
    can_b, can_d = "b" not in fixed, "d" not in fixed
    while nb <= limit and nd <= limit:
        if passes(nb, nd):
            return nb, nd
        if can_b and nb < limit and (nb <= nd or not can_d):
            nb += step
        elif can_d and nd < limit:
            nd += step
        elif can_b and nb < limit:
            nb += step
        else:
            return None
    return None
