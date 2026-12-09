"""Export the analysis model of a plan2struct sample to frame@1 JSON.

It builds the model exactly as the pipeline's first iteration does, then runs the Python
analysis with Frame.solve wrapped, so every load case the engine solves (gravity, wind,
equivalent static seismic and accidental torsion) is captured with its stiffness set.

    python parity/export_sample.py ../samples/g4-from-dxf parity/out/g4.json
"""
import sys
from pathlib import Path

from frame_json import dump
from p2s.analysis.build import build_model
from p2s.analysis.run import analyse
from p2s.project import load_project
from p2s.scheme import generate, preliminary_column_sizes


def main(folder: str, out: str) -> None:
    project = load_project(folder)
    scheme = generate(project)
    floors = sum(1 for lv in project.levels if lv.kind in ("floor", "roof"))
    preliminary_column_sizes(scheme, project, floors)
    model = build_model(project, scheme, None)
    frame = model.frame
    captured = []
    original = frame.solve

    def recording_solve(cases, lateral):
        captured.extend((c, lateral) for c in cases)
        return original(cases, lateral)

    frame.solve = recording_solve
    analyse(model)
    frame.solve = original
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    dump(frame, captured, out)
    print(f"{out}: {len(frame.xyz)} nodes, {len(frame.elements)} elements, {len(frame.diaphragms)} diaphragms, "
          f"cases {', '.join(c.name for c, _ in captured)}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
