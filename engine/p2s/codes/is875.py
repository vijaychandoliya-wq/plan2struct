"""IS 875 Parts 1-3 and 5 values used for load generation. Units: kN, m. VERIFY marks
transcribed values that must be checked against purchased BIS copies.
"""
from __future__ import annotations

import numpy as np

EDITIONS = "IS 875 Part 1:1987, Part 2:1987, Part 3:2015 + Amd 1, Part 5:1987"

UNIT_WEIGHT = {                  # kN/m3, Part 1 (VERIFY); masonry includes plaster allowance
    "rcc": 25.0,
    "brick": 20.0,
    "aac": 7.0,
}

# Part 2 Table 1, residential buildings (VERIFY). Keys are occupancy tags from room names.
IMPOSED = {
    "room": 2.0, "kitchen": 2.0, "toilet": 2.0, "lobby": 3.0, "stair": 3.0,
    "balcony": 3.0, "roof": 1.5, "shop": 4.0, "office": 2.5, "lift_machine": 5.0,
    "parking": 2.5, "lift": 0.0,
}

ROOM_KEYWORDS = [            # first match wins; maps OCR'd room names to occupancy tags
    ("balcony", "balcony"), ("sit out", "balcony"), ("toilet", "toilet"), ("bath", "toilet"),
    ("wc", "toilet"), ("kitchen", "kitchen"), ("lobby", "lobby"), ("passage", "lobby"),
    ("corridor", "lobby"), ("stair", "stair"), ("lift machine", "lift_machine"), ("machine room", "lift_machine"),
    ("lift", "lift"), ("shop", "shop"),
    ("office", "office"), ("terrace", "roof"), ("parking", "parking"), ("stilt", "parking"),
]


def occupancy_of(name: str) -> str:
    n = name.lower()
    for key, tag in ROOM_KEYWORDS:
        if key in n:
            return tag
    return "room"


# Part 3:2015 Table 2, k2 for terrain categories 1-4 at heights 10,15,20,30,50 m (VERIFY)
_K2_H = [10, 15, 20, 30, 50]
_K2 = {1: [1.05, 1.09, 1.12, 1.15, 1.20], 2: [1.00, 1.05, 1.07, 1.12, 1.17],
       3: [0.91, 0.97, 1.01, 1.06, 1.12], 4: [0.80, 0.80, 0.80, 0.97, 1.10]}
KD = 0.90       # wind directionality factor, cl 7.2.1 (VERIFY)
KC = 0.90       # combination factor for framed buildings, cl 7.3.3.13 (VERIFY)


def k2(height: float, terrain: int) -> float:
    return float(np.interp(max(height, 10.0), _K2_H, _K2[terrain]))


def ka(area: float) -> float:
    """Area averaging factor, cl 7.2.2: 1.0 at <=10 m2, 0.9 at 25 m2, 0.8 at >=100 m2."""
    return float(np.interp(area, [10, 25, 100], [1.0, 0.9, 0.8]))


def design_pressure(vb: float, height: float, terrain: int, area: float,
                    k1: float = 1.0, k3: float = 1.0, k4: float = 1.0) -> float:
    """pd in kN/m2: Vz = Vb k1 k2 k3 k4 (cl 6.3), pz = 0.6 Vz^2 (cl 7.2), pd = Kd Ka Kc pz >= 0.7 pz."""
    vz = vb * k1 * k2(height, terrain) * k3 * k4
    pz = 0.6 * vz * vz / 1000.0
    return max(KD * ka(area) * KC * pz, 0.7 * pz)
