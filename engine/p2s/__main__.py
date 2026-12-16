"""Command line: python -m p2s run <project folder or project@2 JSON> [--out DIR] | serve [--port N] | schema [--check] | ifc <results.json> | plan-dxf <project.json> | pdf <folder>."""
from __future__ import annotations

import argparse
import os
import sys


def main(argv=None):
    ap = argparse.ArgumentParser(prog="p2s", description="Architectural DXF plans -> IS-code structural design (Phase 0)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="design a project: a folder (project.json + DXF sheets) or a project@2 JSON file")
    r.add_argument("folder")
    r.add_argument("--out", default=None, help="output folder (default <folder>/out, or out/ next to a JSON file)")
    r.add_argument("--max-iter", type=int, default=8)
    r.add_argument("--no-drawings", action="store_true")
    r.add_argument("--pdf", action="store_true", help="also write the drawings as one PDF (slow: about two seconds a sheet)")
    s = sub.add_parser("serve", help="start the local web app (API + viewer)")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    g = sub.add_parser("schema", help="write the project@2 JSON Schema and the viewer's TypeScript types")
    g.add_argument("--check", action="store_true", help="exit 1 if the generated files are out of date")
    i = sub.add_parser("ifc", help="export a finished design (results.json, or the folder that holds it) as an IFC model")
    i.add_argument("results", help="results.json, or the out folder of a run")
    i.add_argument("--out", default=None, help="IFC file to write (default model.ifc next to results.json)")
    i.add_argument("--schema", default="IFC4", choices=("IFC4", "IFC4X3"))
    i.add_argument("--check", action="store_true", help="validate the file against the schema and exit 1 if it has errors")
    q = sub.add_parser("pdf", help="make one PDF of the DXF drawings in a folder (a run's out folder, or its drawings folder)")
    q.add_argument("folder")
    q.add_argument("--out", default=None, help="PDF to write (default drawings.pdf in the drawings folder)")
    d = sub.add_parser("plan-dxf", help="export the sheets of a project@2 document as architectural DXF plans")
    d.add_argument("project", help="a project@2 JSON file")
    d.add_argument("--out", default=None, help="folder for the DXF files (default next to the project)")
    d.add_argument("--sheet", action="append", default=None, help="a sheet to export (default: all; repeat for several)")
    a = ap.parse_args(argv)

    if a.cmd == "run":
        from .outputs import write_all
        from .pipeline import run
        job = run(a.folder, max_iter=a.max_iter)
        out = a.out or os.path.join(os.path.dirname(a.folder) if os.path.isfile(a.folder) else a.folder, "out")
        man = write_all(job, out, drawings=not a.no_drawings, pdf=a.pdf and not a.no_drawings)
        sm = man["summary"]
        print(f"\n{'ALL MEMBERS PASS' if sm['all_pass'] else 'FAILURES: ' + str(sm['fails'])} | "
              f"T1 {sm['T1']:.2f} s | VB {sm['VB_X']:.0f} kN | drift {sm['max_drift_ratio']:.4f} | {sm['seconds']:.1f} s")
        print(f"wrote {len(man['files'])} files to {out}")
        return 0 if sm["all_pass"] else 2
    if a.cmd == "schema":
        from .doc import schema
        if a.check:
            old = schema.stale()
            for p in old:
                print(f"out of date: {p} (run python -m p2s schema)")
            return 1 if old else 0
        for p in schema.write():
            print(f"wrote {p}")
        return 0
    if a.cmd == "ifc":
        import json
        from .outputs import ifc
        if not ifc.AVAILABLE:
            print("IFC export needs IfcOpenShell: pip install ifcopenshell", file=sys.stderr)
            return 1
        src = os.path.join(a.results, "results.json") if os.path.isdir(a.results) else a.results
        with open(src) as fh:
            res = json.load(fh)
        out = a.out or os.path.join(os.path.dirname(os.path.abspath(src)), "model.ifc")
        info = ifc.write(res, out, a.schema)
        print(f"wrote {out} ({a.schema}): " + ", ".join(f"{n} {c}" for n, c in info["entities"].items()))
        if a.check:
            import ifcopenshell
            bad = ifc.validate(ifcopenshell.open(out))
            for b in bad[:20]:
                print(b.splitlines()[0], file=sys.stderr)
            print(f"validation: {len(bad)} error{'s' if len(bad) != 1 else ''}")
            return 1 if bad else 0
        return 0
    if a.cmd == "pdf":
        from .outputs import pdf
        if not pdf.AVAILABLE:
            print("PDF sheets need matplotlib: pip install matplotlib", file=sys.stderr)
            return 1
        sheets = pdf.sheets_in(a.folder)
        if not sheets:
            print(f"no DXF drawings in {a.folder}", file=sys.stderr)
            return 1
        out = a.out or os.path.join(os.path.dirname(sheets[0]), "drawings.pdf")
        info = pdf.write(sheets, out)
        print(f"wrote {info['path']} ({info['pages']} pages)")
        return 0
    if a.cmd == "plan-dxf":
        import json
        from .doc import ProjectDoc
        from .outputs import plan_dxf
        with open(a.project) as fh:
            doc = ProjectDoc.model_validate(json.load(fh))
        out = a.out or os.path.dirname(os.path.abspath(a.project))
        os.makedirs(out, exist_ok=True)
        names = a.sheet or list(doc.sheets)
        missing = [n for n in names if n not in doc.sheets]
        if missing:
            print(f"no such sheet: {', '.join(missing)}; the sheets are {', '.join(doc.sheets)}", file=sys.stderr)
            return 1
        for n in names:
            drawing, notes = plan_dxf.from_graph(doc.sheets[n], n)
            path = os.path.join(out, f"plan-{n}.dxf")
            drawing.saveas(path)
            print(f"wrote {path}" + (f" ({'; '.join(notes)})" if notes else ""))
        return 0
    if a.cmd == "serve":
        import uvicorn
        from .api import app
        uvicorn.run(app, host=a.host, port=a.port)
        return 0


if __name__ == "__main__":
    sys.exit(main())
