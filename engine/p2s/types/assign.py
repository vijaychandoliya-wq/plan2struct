"""Which type each member gets, where the choice came from, and why.

Today every member of a family takes the project default, except where geometry decides: a cantilever
panel is always a cantilever slab. Per-member choices arrive with the structure editor (phase C).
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
    "footing": ("fdn.isolated.pad", "isolated pad: the only footing type designed so far; pads that overlap a "
                                    "neighbour or cross the plot line are flagged for a combined or strap footing"),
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


def designers(families: dict[str, Assignment]) -> dict[str, object]:
    """Family -> the design function that sizes and checks every member of that family."""
    return {family: REGISTRY[a.type].designer_fn() for family, a in families.items()}
