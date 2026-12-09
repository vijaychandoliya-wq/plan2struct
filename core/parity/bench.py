"""Time the Python engine (NumPy, SciPy SuperLU) against p2s-core on generated buildings.

    python parity/bench.py [--report reports/benchmark.md]

Both engines do the same work: assemble, factorise each stiffness set, solve every load
case, recover end forces and reactions for every element, then modal analysis. Python is
timed once per size (it is slow on the large models); Rust is the best of three runs.
"""
import json
import platform
import subprocess
import sys
import time
from pathlib import Path

import frame_json

HERE = Path(__file__).resolve().parent
CORE = HERE.parent / "target" / "release" / "p2s-core"
SIZES = [(3, 2, 4), (6, 4, 10), (10, 8, 20), (15, 12, 30)]


def main() -> None:
    report = None
    if "--report" in sys.argv:
        report = Path(sys.argv[sys.argv.index("--report") + 1])
    out = HERE / "out"
    out.mkdir(exist_ok=True)
    rows = []
    for bx, by, ns in SIZES:
        path = out / f"bench-{bx}x{by}x{ns}.json"
        subprocess.run([str(CORE), "gen-building", str(bx), str(by), str(ns), "-o", str(path)], check=True,
                       capture_output=True)
        frame, cases = frame_json.load(path)
        t = time.perf_counter()
        py = frame_json.run(frame, cases)
        py_total = (time.perf_counter() - t) * 1e3
        rs = json.loads(subprocess.run([str(CORE), "bench", str(path), "--repeat", "3"], check=True,
                                       capture_output=True, text=True).stdout)
        row = {"model": f"{bx} x {by} bays, {ns} storeys", "nodes": rs["nodes"], "elements": rs["elements"],
               "dofs": rs["dofs"], "py_static": py["timing"]["static_ms"], "py_modal": py["timing"]["modal_ms"],
               "py_total": py_total, "rs_static": rs["static_ms"], "rs_modal": rs["modal_ms"],
               "rs_total": rs["total_ms"]}
        row["speedup"] = row["py_total"] / row["rs_total"]
        rows.append(row)
        print(f"{row['model']:28} {row['dofs']:7} DOFs  Python {row['py_total']:9.1f} ms  "
              f"Rust {row['rs_total']:8.1f} ms  x{row['speedup']:.0f}", flush=True)
        path.unlink()
    if report:
        lines = [
            "# Benchmark: Python engine against p2s-core",
            "",
            f"Machine: {platform.machine()}, {platform.system()} {platform.release()}, Python "
            f"{platform.python_version()}. Each model has 4 load cases (2 gravity, 2 seismic) and one "
            "diaphragm per storey. Times are wall-clock milliseconds for assembly, factorisation, every "
            "case solve, end forces and reactions of every element, and modal analysis.",
            "",
            "| Model | Nodes | Elements | DOFs | Python static | Python modal | Rust static | Rust modal "
            "| Speed-up |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for r in rows:
            lines.append(f"| {r['model']} | {r['nodes']} | {r['elements']} | {r['dofs']} | {r['py_static']:.1f} "
                         f"| {r['py_modal']:.1f} | {r['rs_static']:.1f} | {r['rs_modal']:.1f} | "
                         f"{r['speedup']:.0f}x |")
        report.write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
