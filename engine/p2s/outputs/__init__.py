"""Deliverables: results JSON, schedules, BBS, BOQ, DXF drawings, the HTML report and the IFC model."""
from __future__ import annotations

import json
import os

from . import bbs as _bbs
from . import boq as _boq
from . import drawings as _drawings
from . import ids as _ids
from . import ifc as _ifc
from . import pdf as _pdf
from . import plan_dxf  # noqa: F401  (the architecture export: used by the API and the command line)
from . import report as _report
from . import results_json as _rj
from . import schedules as _sched


def write_all(job, out_dir: str, drawings: bool = True, pdf: bool = False) -> dict:
    """Write every deliverable for a finished pipeline job into out_dir; returns the manifest. `pdf` also makes
    drawings/drawings.pdf (slow, and large: it needs matplotlib)."""
    os.makedirs(out_dir, exist_ok=True)
    bars = _bbs.build(job)
    sched = _sched.build(job)
    qty = _boq.build(job, bars)
    extras = {
        "schedules": {"columns": sched["columns"]["types"], "beams": sched["beams"], "slabs": sched["slabs"],
                      "footings": sched["footings"]["types"],
                      **({"punching": sched["punching"]} if sched.get("punching") else {})},
        "quantities": qty,
        "bbs_summary": {"rows": len(bars.rows), "total_kg": bars.total_kg(), "by_dia": bars.by_dia(),
                        "by_type": bars.by_type()},
    }
    doc = _rj.build(job, extras)
    files = []

    def out(name):
        files.append(name)
        return os.path.join(out_dir, name)

    with open(out("results.json"), "w") as fh:
        json.dump(doc, fh, separators=(",", ":"))
    if getattr(job, "doc", None) is not None:
        # the input as a project@2 document: open it in the editor, or run it again without the DXFs
        with open(out("project.p2s.json"), "w") as fh:
            json.dump(job.doc.to_json(), fh, indent=1)
    _sched.write_csv(out("schedule-columns.csv"), sched["columns"]["rows"])
    _sched.write_csv(out("schedule-beams.csv"), sched["beams"])
    _sched.write_csv(out("schedule-slabs.csv"), sched["slabs"])
    _sched.write_csv(out("schedule-footings.csv"), sched["footings"]["rows"])
    if sched.get("punching"):
        _sched.write_csv(out("schedule-punching.csv"), sched["punching"])
    _sched.write_csv(out("bbs.csv"), bars.rows)
    _sched.write_csv(out("boq.csv"), qty["rows"])
    with open(out("report.html"), "w", encoding="utf-8") as fh:
        fh.write(_report.build(doc, sched, qty, bars))
    if drawings:
        made = _drawings.build(job, sched, os.path.join(out_dir, "drawings"))
        for p in made:
            files.append(os.path.relpath(p, out_dir))
        if pdf:
            info = _pdf.write(made, os.path.join(out_dir, "drawings", "drawings.pdf"), f"{doc['project']['name']}: structural drawings")
            files.append(os.path.join("drawings", "drawings.pdf"))
    manifest = {"files": files, "summary": doc["summary"]}
    if _ifc.AVAILABLE:                                          # optional: IfcOpenShell is not a hard dependency
        try:
            info = _ifc.write(doc, out("model.ifc"))
            manifest["ifc"] = {k: info[k] for k in ("schema", "entities", "sha256")}
            if _ids.AVAILABLE:                                  # the IDS check of the export: is what a receiver needs in it?
                s = _ids.summary(out("model.ifc"))
                manifest["ifc"]["ids"] = {k: s[k] for k in ("specifications", "passed", "failed", "checked")}
        except Exception as e:                                  # a failed export must not lose the design deliverables
            files.remove("model.ifc")
            manifest["ifc"] = {"error": f"{type(e).__name__}: {e}"}
    with open(os.path.join(out_dir, "manifest.json"), "w") as fh:
        json.dump(manifest, fh, indent=1)
    return manifest
