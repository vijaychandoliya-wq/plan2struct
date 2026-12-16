"""Bill of quantities for the RC frame (quantities only; rates are applied by the user).

Measurement conventions (IS 1200 style, simplified for Phase 0):
- columns: full storey height, top of footing to top of slab;
- beams: clear span between supports, below the slab soffit (plinth beams full depth);
- slabs: panel area between beam centre-lines times thickness;
- footings: plan area times depth; PCC M10 100 mm thick, 150 mm wider than the footing on each side;
- excavation: footing + 300 mm working space each side, from plinth level to the bottom of PCC;
- formwork: contact area; slab soffit taken over the full panel area;
- steel: from the bar bending schedule, without wastage or rolling margin.
"""
from __future__ import annotations

from collections import defaultdict

from ..design import ribs


def _grade(fck):
    return f"M{fck:.0f}"


def _solid_extra(s: dict) -> float:
    """Concrete, m3, that fills the pockets of a ribbed or waffle panel where it is solid: the head round each column of a waffle
    on columns (one head's worth per panel), and the bands over the supports of ribs that cannot carry the hogging moment alone."""
    rib = s["rib"]
    depth = (s["D"] - rib["df"]) / 1000
    void = ribs.void_fraction(rib)
    m3 = depth * void * (rib["head"] / 1000) ** 2 if s.get("flat") and rib.get("head") else 0.0
    short_x = s.get("short_along", "X") == "X"
    wx, wy = (s["x1"] - s["x0"]), (s["y1"] - s["y0"])
    for name, d in rib.get("dirs", {}).items():
        band = d.get("band")
        if not band:
            continue
        along_x = short_x if name == "x" else not short_x
        across = wy if along_x else wx
        edges = ("W", "E") if along_x else ("S", "N")
        n = sum(1 for e in edges if s.get("continuity", {}).get(e))
        m3 += n * band["length"] / 1000 * across * depth * void
    return m3


def build(job, bbs) -> dict:
    basis = job.project.basis
    z = {lv.name: lv.z for lv in job.project.levels}
    order = [lv.name for lv in job.project.levels]
    t = job.model.slab_t
    conc = defaultdict(float)      # (item, grade) -> m3
    form = defaultdict(float)      # item -> m2
    blocks = defaultdict(float)    # unit weight of a permanent filler block (kN/m3) -> m3 of blocks
    other = []

    # footings, PCC, excavation
    exc = pcc = 0.0
    foot_conc = 0.0
    piling = defaultdict(float)    # bored pile diameter (mm) -> length (m)
    for f in job.footings:
        D = f["D"] / 1000
        q = f.get("quantities")
        if q and q.get("piles"):       # the piles of a pile cap: concrete and length by diameter
            pg = f["detail"]["piles"]
            conc[("Piles", _grade(pg.get("fck", basis.fck_footing)))] += q["pile_concrete"]
            piling[pg["D"]] += q["pile_length"]
        if q:       # combined, trapezoidal and strap footings: from their own plan shapes
            conc[("Footings", _grade(basis.fck_footing))] += q["concrete"]
            form["Footings (sides)"] += q["formwork"]
            pcc += q["pcc_area"] * 0.1
            exc += q["excavation_area"] * (basis.foundation_depth + q.get("depth", f["D"]) / 1000 + 0.1)
            foot_conc += q["concrete"]
        else:
            conc[("Footings", _grade(basis.fck_footing))] += f["Bx"] * f["By"] * D
            form["Footings (sides)"] += 2 * (f["Bx"] + f["By"]) * D
            pcc += (f["Bx"] + 0.3) * (f["By"] + 0.3) * 0.1
            exc += (f["Bx"] + 0.6) * (f["By"] + 0.6) * (basis.foundation_depth + D + 0.1)
            foot_conc += f["Bx"] * f["By"] * D

    # columns (deepest beam at the top of each storey taken off the formwork height)
    beam_depth = defaultdict(float)
    for bd in job.beams.values():
        for x, y in ((bd["x1"], bd["y1"]), (bd["x2"], bd["y2"])):
            beam_depth[(bd["level"], round(x, 3), round(y, 3))] = max(
                beam_depth[(bd["level"], round(x, 3), round(y, 3))], bd["D"] / 1000)
    col_xy = {c.id: (round(c.x, 3), round(c.y, 3)) for c in job.scheme.columns}
    for cd in job.columns.values():
        top = order[order.index(cd["level"]) + 1]
        h = z[top] - z[cd["level"]]
        b, d = cd["b"] / 1000, cd["d"] / 1000
        conc[("Columns", _grade(basis.fck_column))] += b * d * h
        form["Columns"] += 2 * (b + d) * max(h - beam_depth.get((top, *col_xy[cd["id"]]), 0.0), 0.0)

    # beams
    for bd in job.beams.values():
        b, D, Lc = bd["b"] / 1000, bd["D"] / 1000, bd["Lc"] / 1000
        ts = t.get(bd["level"], 0.0)
        drop = max(D - ts, 0.0)
        item = "Plinth beams" if bd["group"] == "plinth" else "Floor beams (below slab)"
        conc[(item, _grade(basis.fck_beam))] += b * drop * Lc
        form[item] += (b + 2 * drop) * Lc

    # slabs
    for s in job.slabs:
        if s["kind"] not in ("slab", "cantilever"):
            continue
        area = (s["x1"] - s["x0"]) * (s["y1"] - s["y0"])
        item = "Balcony cantilever slabs" if s["kind"] == "cantilever" else "Floor and roof slabs"
        rib = s.get("rib")
        if rib:                                       # topping and ribs, not a solid slab; the pockets are forms or blocks
            depth = (s["D"] - rib["df"]) / 1000
            conc[(item, _grade(basis.fck_slab))] += area * ribs.equiv_depth(rib, s["D"]) / 1000 + _solid_extra(s)
            form[item + " (soffit)"] += area
            form["Rib sides"] += area * depth * (2.0 if rib["kind"] == "oneway" else 4.0) * 1000 / rib["s"]
            if rib["kind"] == "oneway" and rib.get("block", 0) > 0:
                blocks[rib["block"]] += area * depth * ribs.void_fraction(rib) - _solid_extra(s)
        else:
            conc[(item, _grade(basis.fck_slab))] += area * s["D"] / 1000
            form[item + " (soffit)"] += area
        drop = (s.get("flat") or {}).get("drop", 0.0)
        if drop:                                     # four quarter drops of a sixth of the span each way: a ninth of the panel
            conc[("Drop panels", _grade(basis.fck_slab))] += area / 9.0 * drop / 1000
            form["Drop panels (soffit)"] += area / 9.0

    rows = []
    n = 0

    def add(section, item, unit, qty, note=""):
        nonlocal n
        n += 1
        rows.append({"no": n, "section": section, "item": item, "unit": unit, "qty": round(float(qty), 2), "note": note})

    add("Earthwork", "Excavation for footings in ordinary soil", "m3", exc,
        "depth from plinth level; adjust for natural ground level")
    add("Concrete", "PCC M10 (1:3:6) below footings, 100 mm", "m3", pcc)
    for (item, grade), v in sorted(conc.items(), key=lambda kv: ["Footings", "Piles", "Columns", "Plinth beams",
                                                               "Floor beams (below slab)", "Floor and roof slabs", "Drop panels",
                                                               "Balcony cantilever slabs"].index(kv[0][0])):
        add("Concrete", f"RCC {grade} in {item.lower()}", "m3", v)
    steel_types = bbs.by_type()
    for dia, length in sorted(piling.items()):
        add("Piling", f"Bored cast in-situ piles, {dia:.0f} mm diameter: boring, concreting and cut-off", "m", length,
            "length below the pile cap; the concrete is in the RCC items")
    for typ in ("Footing", "Pile", "Column", "Beam", "Slab"):
        if typ in steel_types:
            kg = sum(steel_types[typ].values())
            add("Reinforcement", f"Fe{basis.fy:.0f}D TMT bars in {typ.lower()}s", "kg", kg,
                ", ".join(f"{d} mm {w:.0f} kg" for d, w in steel_types[typ].items()))
    for unit_wt, v in sorted(blocks.items()):
        add("Slab fillers", f"Hollow filler blocks between the ribs, about {unit_wt:g} kN/m3 (crushing strength at least 14 N/mm2 on the net section, IS 456 cl 30.6)",
            "m3", v, "net volume of the pockets; the blocks stay in the slab")
    for item, v in sorted(form.items()):
        add("Formwork", f"Centering and shuttering: {item.lower()}", "m2", v)
    backfill = exc - pcc - foot_conc
    add("Earthwork", "Backfilling around footings with excavated soil", "m3", max(backfill, 0.0),
        "excavation less PCC and footings; column stubs ignored")

    total_conc = sum(conc.values())
    total_steel = bbs.total_kg()
    plan_area = 0.0
    for s in job.slabs:
        if s["kind"] in ("slab", "cantilever"):
            plan_area += (s["x1"] - s["x0"]) * (s["y1"] - s["y0"])
    return {
        "rows": rows,
        "concrete_m3": round(float(total_conc), 2),
        "steel_kg": round(total_steel, 1),
        "steel_by_dia": bbs.by_dia(),
        "steel_by_type": steel_types,
        "kg_per_m3": round(float(total_steel / total_conc), 1) if total_conc else None,
        "slab_area_m2": round(plan_area, 1),
        "steel_kg_per_m2": round(total_steel / plan_area, 1) if plan_area else None,
        "concrete_m3_per_m2": round(float(total_conc / plan_area), 3) if plan_area else None,
        "conventions": __doc__.strip().splitlines()[2:],
    }
