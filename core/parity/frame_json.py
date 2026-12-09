"""Run the Python engine on a plan2struct/frame@1 file and report its results in the layout
of p2s-core's results file. Reading and writing the schema lives in the engine
(p2s.analysis.frame_io); `load` and `dump` are re-exported here for the parity scripts.
"""
from __future__ import annotations

import time

import numpy as np

from p2s.analysis.frame3d import Frame, LoadCase

from p2s.analysis.frame_io import SCHEMA, dump, load  # noqa: F401  (re-exported)


def run(frame: Frame, cases: list[tuple[LoadCase, bool]]) -> dict:
    """Python results in the layout of p2s-core's results file, with timings."""
    t0 = time.perf_counter()
    out = {"cases": [], "modal": None}
    for lateral in (False, True):
        group = [c for c, lat in cases if lat == lateral]
        if not group:
            continue
        sol = frame.solve(group, lateral)
        for c in group:
            u = sol[c.name]
            ef = [frame.end_forces(u, e, lateral, c).tolist() for e in range(len(frame.elements))]
            R = frame.reactions(u, c, lateral)
            out["cases"].append({"name": c.name, "displacements": u.reshape(-1, 6).tolist(), "end_forces": ef,
                                 "reactions": {str(n): v.tolist() for n, v in R.items()}})
    t1 = time.perf_counter()
    if frame.diaphragms and all(d.mass > 0 for d in frame.diaphragms):
        w, phi, m = frame.modal()
        nd = len(frame.diaphragms)
        tot = [sum(m[c::3]) for c in range(3)]
        gamma = [[float(sum(m[3 * k + c] * phi[3 * k + c, j] for k in range(nd))) for c in range(3)]
                 for j in range(len(w))]
        out["modal"] = {"omega": w.tolist(), "period": (2 * np.pi / w).tolist(),
                        "mass_ratio": [[g[c] ** 2 / tot[c] for c in range(3)] for g in gamma]}
    t2 = time.perf_counter()
    out["timing"] = {"static_ms": (t1 - t0) * 1e3, "modal_ms": (t2 - t1) * 1e3}
    return out
