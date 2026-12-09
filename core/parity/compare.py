"""Run one frame@1 model through the Python engine and p2s-core, and compare every result.

    python parity/compare.py parity/out/g4.json [more.json ...]

Displacements, end forces and reactions are compared case by case, as the largest
difference divided by the largest magnitude in that case. Periods are compared one by one.
Mass ratios are compared per group of modes whose periods coincide, since modes with equal
periods are not unique. Exits 1 if any comparison exceeds TOL.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

import frame_json

TOL = 1e-8
CORE = Path(__file__).resolve().parents[1] / "target" / "release" / "p2s-core"


def rel(a, b) -> float:
    a, b = np.asarray(a, float), np.asarray(b, float)
    scale = max(np.abs(b).max(initial=0.0), 1e-300)
    return float(np.abs(a - b).max(initial=0.0) / scale)


def rust(path: str) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "r.json"
        subprocess.run([str(CORE), "run", path, "-o", str(out)], check=True, capture_output=True)
        return json.loads(out.read_text())


def compare(path: str) -> bool:
    frame, cases = frame_json.load(path)
    py = frame_json.run(frame, cases)
    rs = rust(path)
    rows = []
    by_name = {c["name"]: c for c in rs["cases"]}
    for pc in py["cases"]:
        rc = by_name[pc["name"]]
        fixed = sorted(int(n) for n in pc["reactions"])
        rows.append((pc["name"], "displacements", rel(rc["displacements"], pc["displacements"])))
        rows.append((pc["name"], "end forces", rel(rc["end_forces"], pc["end_forces"])))
        rows.append((pc["name"], "reactions", rel([rc["reactions"][str(n)] for n in fixed],
                                                  [pc["reactions"][str(n)] for n in fixed])))
    if py["modal"]:
        pw, rw = np.array(py["modal"]["period"]), np.array(rs["modal"]["period"])
        order_p, order_r = np.argsort(-pw), np.argsort(-rw)
        rows.append(("modal", "periods", rel(rw[order_r], pw[order_p])))
        pm, rm = np.array(py["modal"]["mass_ratio"])[order_p], np.array(rs["modal"]["mass_ratio"])[order_r]
        groups, start = [], 0
        ps = pw[order_p]
        for i in range(1, len(ps) + 1):
            if i == len(ps) or abs(ps[i] - ps[start]) > 1e-6 * ps[start]:
                groups.append((start, i))
                start = i
        gp = np.array([pm[a:b].sum(0) for a, b in groups])
        gr = np.array([rm[a:b].sum(0) for a, b in groups])
        rows.append(("modal", "mass ratios", float(np.abs(gp - gr).max())))
    ok = all(err <= TOL for _, _, err in rows)
    print(f"\n{path}: {len(frame.xyz)} nodes, {len(frame.elements)} elements, {len(cases)} cases")
    for case, what, err in rows:
        print(f"  {case:8} {what:14} {err:9.2e}  {'ok' if err <= TOL else 'DIFFERS'}")
    t = rs["timing"]
    print(f"  time: Python static {py['timing']['static_ms']:.1f} ms, modal {py['timing']['modal_ms']:.1f} ms; "
          f"Rust static {t['static_ms']:.1f} ms, modal {t['modal_ms']:.1f} ms")
    return ok


if __name__ == "__main__":
    results = [compare(p) for p in sys.argv[1:]]
    print(f"\n{sum(results)} of {len(results)} models match within {TOL:g}")
    sys.exit(0 if all(results) else 1)
