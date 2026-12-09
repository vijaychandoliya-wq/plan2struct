"""Command line: python -m p2s run <project folder> [--out DIR] | python -m p2s serve [--port N]."""
from __future__ import annotations

import argparse
import os
import sys


def main(argv=None):
    ap = argparse.ArgumentParser(prog="p2s", description="Architectural DXF plans -> IS-code structural design (Phase 0)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="design a project folder (project.json + DXF sheets)")
    r.add_argument("folder")
    r.add_argument("--out", default=None, help="output folder (default <folder>/out)")
    r.add_argument("--max-iter", type=int, default=8)
    r.add_argument("--no-drawings", action="store_true")
    s = sub.add_parser("serve", help="start the local web app (API + viewer)")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    a = ap.parse_args(argv)

    if a.cmd == "run":
        from .outputs import write_all
        from .pipeline import run
        job = run(a.folder, max_iter=a.max_iter)
        out = a.out or os.path.join(a.folder, "out")
        man = write_all(job, out, drawings=not a.no_drawings)
        sm = man["summary"]
        print(f"\n{'ALL MEMBERS PASS' if sm['all_pass'] else 'FAILURES: ' + str(sm['fails'])} | "
              f"T1 {sm['T1']:.2f} s | VB {sm['VB_X']:.0f} kN | drift {sm['max_drift_ratio']:.4f} | {sm['seconds']:.1f} s")
        print(f"wrote {len(man['files'])} files to {out}")
        return 0 if sm["all_pass"] else 2
    if a.cmd == "serve":
        import uvicorn
        from .api import app
        uvicorn.run(app, host=a.host, port=a.port)
        return 0


if __name__ == "__main__":
    sys.exit(main())
