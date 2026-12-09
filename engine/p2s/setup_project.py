"""Set up a project when the user has no project.json.

The DXF sheets show the walls, rooms and plot, and their labels hint which sheet is the stilt, a typical
floor or the terrace. Storey heights, the number of floors, the bearing capacity and any tank are not in
the drawings, so they come from a short form. The result is the project.json the engine reads."""
from __future__ import annotations

import math
import os
import re

import ezdxf

from .ingest.dxf_plan import read_plan

ORDINAL = ["First", "Second", "Third", "Fourth", "Fifth", "Sixth", "Seventh", "Eighth", "Ninth", "Tenth"]
ZONES = ("II", "III", "IV", "V")
SOILS = (1, 2, 3)
UNIT_NAMES = {"mm": "millimetres", "cm": "centimetres", "m": "metres", "in": "inches", "ft": "feet"}
INSUNITS = {1: "in", 2: "ft", 4: "mm", 5: "cm", 6: "m"}     # the DXF header's $INSUNITS codes
FEET_INCHES = re.compile(r"\d+'\s*\d+\s*''")                 # e.g. 14'2''
MIN_WALL_TOTAL = 10.0                                        # m of wall below which a sheet is suspect
DEFAULTS = {"floors": 4, "storey": 3.0, "parapet": 1.0, "zone": "III", "soil": 2, "sbc": 150.0,
            "tank_load": 7.5}
LIMITS = {"floors": (0, 10), "storey": (2.4, 4.5), "parapet": (0.0, 2.0), "sbc": (50.0, 1000.0),
          "soil": (1, 3), "tank_load": (0.0, 30.0)}


def _role(text: str) -> str:
    """Guess which level a sheet belongs to from its labels (upper case)."""
    if "STILT" in text or "PARKING" in text:
        return "plinth"
    if "TERRACE" in text:
        return "roof"
    return "typical"


def _dxf_files(folder: str) -> dict[str, str]:
    """Sheet name (file stem) -> file name, for every DXF in folder."""
    return {os.path.splitext(fn)[0]: fn for fn in sorted(os.listdir(folder)) if fn.lower().endswith(".dxf")}


def _suggest(sheets: list[dict]) -> dict:
    first = sheets[0]["name"]

    def pick(role):
        return next((s["name"] for s in sheets if s["role"] == role), None)

    floor = pick("typical") or first
    return {"plinth_sheet": pick("plinth") or floor, "floor_sheet": floor, "roof_sheet": pick("roof") or floor}


def _guess_units(doc, texts: list[str]) -> dict:
    """The units to start from: the DXF's own setting, else feet-and-inch room sizes, else millimetres."""
    code = doc.header.get("$INSUNITS", 0)
    if code in INSUNITS:
        return {"value": INSUNITS[code], "reason": f"the DXF file says {UNIT_NAMES[INSUNITS[code]]}"}
    if any(FEET_INCHES.search(t) for t in texts):
        return {"value": "in", "reason": "the room sizes are written in feet and inches"}
    return {"value": "mm", "reason": "the DXF does not say, so millimetres is assumed"}


def inspect_sheets(folder: str) -> dict:
    """What each DXF sheet shows, the level it most likely belongs to, the drawing units and the form defaults."""
    sheets, warnings, units = [], [], None
    for name, fn in _dxf_files(folder).items():
        path = os.path.join(folder, fn)
        try:
            doc = ezdxf.readfile(path)
            texts = [(e.dxf.text if e.dxftype() == "TEXT" else e.plain_text()).strip()
                     for e in doc.modelspace() if e.dxftype() in ("TEXT", "MTEXT")]
            guess = _guess_units(doc, texts)
            plan = read_plan(path, name, units=guess["value"])
        except Exception as exc:          # any unreadable upload is reported to the user, not crashed on
            raise ValueError(f"{fn} could not be read as a DXF sheet: {exc}") from exc
        units = units or guess            # one unit setting for the project, taken from the first sheet
        total = sum(w.length for w in plan.walls)
        if not plan.walls:
            warnings.append(f"{fn}: no walls recognised. Walls must be on layer A-WALL or Walls, as paired "
                            "face lines or closed outlines.")
        elif total < MIN_WALL_TOTAL:
            warnings.append(f"{fn}: only {len(plan.walls)} walls, {total:.1f} m in all, at "
                            f"{UNIT_NAMES[guess['value']]}. Check the drawing units below.")
        sheets.append({"name": name, "file": fn, "role": _role(" ".join(texts).upper()),
                       "walls": len(plan.walls), "labels": sorted({t for t in texts if t})[:8]})
    if not sheets:
        raise ValueError("no DXF sheets were found")
    return {"sheets": sheets, "warnings": warnings, "suggested": _suggest(sheets),
            "units": {**units, "names": UNIT_NAMES},
            "defaults": DEFAULTS, "limits": {k: list(v) for k, v in LIMITS.items()},
            "zones": list(ZONES), "soils": list(SOILS)}


def _num(src: dict, key: str, what: str, lim: tuple[float, float]) -> float:
    try:
        v = float(src[key])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"{what} is missing or is not a number") from exc
    lo, hi = lim
    if not math.isfinite(v) or not lo <= v <= hi:
        raise ValueError(f"{what} must be between {lo:g} and {hi:g}")
    return v


def build_config(answers: dict, folder: str) -> dict:
    """Check the setup form answers and return the project.json content. Raises ValueError with a message."""
    files = _dxf_files(folder)
    chosen = {}
    for key, what in (("plinth_sheet", "plinth level plan"), ("floor_sheet", "typical floor plan"),
                      ("roof_sheet", "roof plan")):
        name = str(answers.get(key) or "")
        if name not in files:
            raise ValueError(f"choose the {what} from the uploaded sheets")
        chosen[key] = name

    floors = round(_num(answers, "floors", "number of typical floors", LIMITS["floors"]))
    storey = _num(answers, "storey", "storey height", LIMITS["storey"])
    parapet = _num(answers, "parapet", "parapet height", LIMITS["parapet"])
    sbc = _num(answers, "sbc", "safe bearing capacity", LIMITS["sbc"])
    soil = round(_num(answers, "soil", "soil type", LIMITS["soil"]))
    zone = str(answers.get("zone") or "")
    if zone not in ZONES:
        raise ValueError("seismic zone must be one of " + ", ".join(ZONES))
    name = " ".join(str(answers.get("name") or "").split())[:80] or "Untitled project"
    units = answers.get("units")
    if units is not None and units not in UNIT_NAMES:
        raise ValueError("drawing units must be one of " + ", ".join(UNIT_NAMES))

    levels = [{"name": "Plinth", "z": 0.0, "kind": "plinth", "sheet_above": chosen["plinth_sheet"]}]
    for i in range(floors):
        levels.append({"name": ORDINAL[i], "z": round(storey * (i + 1), 3), "kind": "floor",
                       "sheet_above": chosen["floor_sheet"]})
    levels.append({"name": "Terrace", "z": round(storey * (floors + 1), 3), "kind": "roof",
                   "sheet_above": chosen["roof_sheet"]})

    tank = None
    if answers.get("tank"):
        t = answers["tank"]
        try:
            x0, y0, x1, y1 = (float(v) for v in t["rect"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("tank rectangle needs x0, y0, x1, y1 in metres") from exc
        if not all(math.isfinite(v) for v in (x0, y0, x1, y1)) or not (x1 > x0 and y1 > y0):
            raise ValueError("tank rectangle must have x1 > x0 and y1 > y0")
        tank = {"rect": [x0, y0, x1, y1],
                "load": _num(t, "load", "tank load", LIMITS["tank_load"]),
                "level": "Terrace", "note": "entered in the setup form"}

    cfg = {
        "name": name,
        "sheets": {n: files[n] for n in sorted(set(chosen.values()))},
        "levels": levels,
        "structure_sheet": chosen["floor_sheet"],
        "parapet_height": parapet,
        "basis": {"zone": zone, "soil": soil, "sbc": sbc, "fy": 500.0,
                  "fck_column": 25.0, "fck_beam": 25.0, "fck_slab": 25.0, "fck_footing": 25.0},
        "_source": ("Written by the plan2struct setup form from the DXF sheets. Storey heights, floor count, "
                    "bearing capacity and tank were entered by the user."),
    }
    if tank:
        cfg["tank"] = tank
    if units is not None:
        cfg["units"] = units
    return cfg
