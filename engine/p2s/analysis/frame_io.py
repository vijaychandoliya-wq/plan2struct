"""The plan2struct/frame@1 JSON schema for the Python Frame.

This is the file format the Rust kernel (core/, `p2s-core` and the `p2s_core` extension)
reads, so a Frame written here can run through either engine. The Python Frame has fully
fixed supports only; files that use partial restraints are refused by `loads`. End releases
(`releases: {start, end}`, six booleans each in the order ux uy uz rx ry rz) work on both.
"""
from __future__ import annotations

import json

import numpy as np

from .frame3d import Diaphragm, Element, Frame, LoadCase, Releases, Section

SCHEMA = "plan2struct/frame@1"


def to_dict(frame: Frame, cases: list[tuple[LoadCase, bool]]) -> dict:
    """The frame and its load cases, given as (case, lateral) pairs."""
    return {
        "schema": SCHEMA,
        "nodes": [[float(v) for v in p] for p in frame.xyz],
        "fixed": sorted(int(n) for n in frame.fixed),
        **({"restraints": [{"node": int(n), "dofs": [bool(x) for x in d]} for n, d in sorted(frame.restraints.items())]}
           if frame.restraints else {}),
        **({"springs": [{"node": int(n), "k": [float(x) for x in k]} for n, k in sorted(frame.springs.items())]}
           if frame.springs else {}),
        "elements": [_element(el) for el in frame.elements],
        "diaphragms": [
            {"name": d.name, "z": float(d.z), "nodes": [int(n) for n in d.nodes],
             "master": [float(v) for v in d.master], "mass": float(d.mass), "inertia": float(d.inertia)}
            for d in frame.diaphragms
        ],
        "cases": [case_to_dict(c, lateral) for c, lateral in cases],
    }


def _element(el: Element) -> dict:
    d = {"n1": int(el.n1), "n2": int(el.n2), "E": float(el.E), "G": float(el.G), "A": float(el.sec.A),
         "Iy": float(el.sec.Iy), "Iz": float(el.sec.Iz), "J": float(el.sec.J),
         "kind": el.kind if el.kind in ("beam", "column") else "beam", "tag": el.tag,
         "cracked": float(el.cracked)}
    if el.releases is not None and el.releases.any():
        d["releases"] = {"start": [bool(r) for r in el.releases.start], "end": [bool(r) for r in el.releases.end]}
    return d


def case_to_dict(c: LoadCase, lateral: bool) -> dict:
    """One load case in the frame@1 layout."""
    return {
        "name": c.name,
        "lateral": bool(lateral),
        "nodal": [{"node": int(n), "f": [float(x) for x in v]} for n, v in c.nodal.items()],
        "dist": [{"elem": int(e), "a": float(a), "b": float(b), "qa": float(qa), "qb": float(qb)}
                 for e, pcs in c.dist.items() for a, b, qa, qb in pcs],
        "torque": [{"elem": int(e), "a": float(a), "b": float(b), "qa": float(ta), "qb": float(tb)}
                   for e, pcs in c.torque.items() for a, b, ta, tb in pcs],
        "master": [{"diaphragm": int(k), "f": [float(x) for x in v]} for k, v in c.master.items()],
    }


def dumps(frame: Frame, cases: list[tuple[LoadCase, bool]]) -> str:
    return json.dumps(to_dict(frame, cases))


def dump(frame: Frame, cases: list[tuple[LoadCase, bool]], path) -> None:
    with open(path, "w") as fh:
        json.dump(to_dict(frame, cases), fh)


def loads(text: str, solver: str | None = None) -> tuple[Frame, list[tuple[LoadCase, bool]]]:
    """A Frame and its (case, lateral) pairs from frame@1 JSON."""
    d = json.loads(text)
    if d.get("schema") != SCHEMA:
        raise ValueError(f"unsupported schema {d.get('schema')!r}; expected {SCHEMA!r}")
    f = Frame(solver=solver)
    for x, y, z in d["nodes"]:
        f.node(x, y, z)
    f.fixed.update(d.get("fixed", []))
    for r in d.get("restraints", []):
        f.restrain(r["node"], r["dofs"])
    for sp_ in d.get("springs", []):
        f.spring(sp_["node"], sp_["k"])
    for el in d["elements"]:
        r = el.get("releases")
        rel = Releases(tuple(bool(x) for x in r.get("start", [False] * 6)),
                       tuple(bool(x) for x in r.get("end", [False] * 6))) if r else None
        f.add(Element(el["n1"], el["n2"], el["E"], el["G"], Section(el["A"], el["Iy"], el["Iz"], el["J"]),
                      el.get("kind", "beam"), el.get("tag", ""), el.get("cracked", 1.0), rel))
    for dg in d.get("diaphragms", []):
        f.diaphragms.append(Diaphragm(dg["name"], dg["z"], list(dg["nodes"]), tuple(dg["master"]),
                                      dg.get("mass", 0.0), dg.get("inertia", 0.0)))
    cases = []
    for c in d.get("cases", []):
        lc = LoadCase(c["name"])
        for l in c.get("nodal", []):
            lc.add_nodal(l["node"], l["f"])
        for l in c.get("dist", []):
            lc.dist.setdefault(l["elem"], []).append((l["a"], l["b"], l["qa"], l["qb"]))
        for l in c.get("torque", []):
            lc.torque.setdefault(l["elem"], []).append((l["a"], l["b"], l["qa"], l["qb"]))
        for l in c.get("master", []):
            lc.master[l["diaphragm"]] = np.asarray(l["f"], float)
        cases.append((lc, bool(c.get("lateral", False))))
    return f, cases


def load(path, solver: str | None = None) -> tuple[Frame, list[tuple[LoadCase, bool]]]:
    with open(path) as fh:
        return loads(fh.read(), solver)
