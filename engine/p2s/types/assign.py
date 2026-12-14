"""Which type each member gets, where the choice came from, and why.

A member takes the type the user gave it in the structure editor; otherwise the project default of its
family, except where geometry decides: a cantilever panel is a cantilever slab.

A member whose type cannot be designed yet is still analysed, with its loads and stiffness, and sized by
the designed type of its family; its result is marked "flagged" and says so, so nothing is presented as a
design that is not one.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

from .registry import DEFAULTS, REGISTRY, check_defaults


@dataclass(frozen=True)
class Assignment:
    type: str
    source: str      # user | default | auto
    reason: str

    def to_json(self) -> dict:
        d = asdict(self)
        return {"type": d["type"], "type_label": REGISTRY[d["type"]].label,
                "type_source": d["source"], "type_reason": d["reason"]}


AUTO_REASON = {
    "footing": ("fdn.isolated.pad", "isolated pad by default; pads that overlap or stand under 0.3 m apart become a combined "
                                    "footing, and a pad over the plot line a strap or combined footing, each decision with "
                                    "its reason (piles are never chosen automatically)"),
    "slab": ("slab.auto", "RC slab panel: two-way by IS 456 Annex D when ly/lx <= 2, otherwise one-way"),
}
CANTILEVER = Assignment("slab.cantilever", "auto", "cantilever panel (balcony or projection)")


def resolve(defaults: dict | None) -> dict[str, Assignment]:
    """Family -> the type its members take."""
    d = check_defaults(defaults or DEFAULTS)
    out = {}
    for family, key in d.items():
        if key == "auto":
            if family in AUTO_REASON:
                k, why = AUTO_REASON[family]
                out[family] = Assignment(k, "auto", why)
            else:
                k = DEFAULTS[family]
                out[family] = Assignment(k, "auto", f"{REGISTRY[k].label}: the only {family} type designed so far")
        else:
            out[family] = Assignment(key, "default", "project default")
    return out


def for_panel(kind: str, families: dict[str, Assignment]) -> Assignment | None:
    """A slab panel's type: cantilevers by geometry, slab panels by the project choice; stair and lift
    openings are not slabs."""
    if kind == "cantilever":
        return CANTILEVER
    if kind == "slab":
        return families["slab"]
    return None


USER_REASON = "set in the structure editor"


def for_member(family: str, spec_type: str, families: dict[str, Assignment], kind: str = "slab") -> Assignment | None:
    """A member's type: the user's, else its family's (slab panels by geometry)."""
    if spec_type and spec_type != "default":
        return Assignment(spec_type, "user", USER_REASON)
    return for_panel(kind, families) if family == "slab" else families[family]


def not_designed(a: Assignment, sized_by: Assignment) -> dict | None:
    """The check row a flagged member carries, or None when its type is designed."""
    t = REGISTRY[a.type]
    if t.status == "designed":
        return None
    when = f" (phase {t.phase})" if t.phase else ""
    return {"ok": False, "warn": True,
            "text": f"{t.label} is {t.status}{when}: not designed; its loads are carried; the figures shown are for "
                    f"{REGISTRY[sized_by.type].label}, for reference"}


def designers(families: dict[str, Assignment]) -> dict[str, object]:
    """Family -> the design function that sizes and checks every member of that family."""
    return {family: REGISTRY[a.type].designer_fn() for family, a in families.items()}
