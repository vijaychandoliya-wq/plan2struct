"""The sample building's results, field by field, against a stored copy.

Any change to a design number fails here, on either solver. When a change is meant, look at the
differences the test prints, then rewrite the fixture:

    P2S_SOLVER=rust python tests/test_golden.py --update

Fields added to results later do not fail the test (results only grow); fields that disappear or
change do. Timing and the run's date are skipped; a mode shape may flip sign between solvers.
"""
import gzip
import json
import math
import os
import re
import sys

GOLDEN = os.path.join(os.path.dirname(__file__), "fixtures", "golden", "g4-residential.results.json.gz")
SKIP = {"/generated", "/summary/seconds"}
SIGN_FREE = re.compile(r"^/model3d/modes\[\d+\]/disp$")
RTOL = 1e-4


def _close(a, b) -> bool:
    return abs(a - b) <= RTOL * max(1.0, abs(a))


def diff(want, got, path="", out=None, limit=40) -> list[str]:
    out = [] if out is None else out
    if len(out) >= limit or path in SKIP:
        return out
    if SIGN_FREE.match(path) and isinstance(want, list):
        if diff(want, got, path + "#", [], 1) and diff(_neg(want), got, path + "#", [], 1):
            out.append(f"{path}: mode shape differs, with either sign")
        return out
    if isinstance(want, dict):
        if not isinstance(got, dict):
            out.append(f"{path}: expected an object, got {type(got).__name__}")
            return out
        for k, v in want.items():
            if k not in got:
                out.append(f"{path}/{k}: missing")
            else:
                diff(v, got[k], f"{path}/{k}", out, limit)
    elif isinstance(want, list):
        if not isinstance(got, list) or len(got) != len(want):
            out.append(f"{path}: expected a list of {len(want)}, got {len(got) if isinstance(got, list) else type(got).__name__}")
            return out
        for i, (u, v) in enumerate(zip(want, got)):
            diff(u, v, f"{path}[{i}]", out, limit)
    elif isinstance(want, bool) or isinstance(got, bool) or not isinstance(want, (int, float)) or not isinstance(got, (int, float)):
        if want != got:
            out.append(f"{path}: expected {want!r}, got {got!r}")
    elif not (math.isfinite(want) and math.isfinite(got) and _close(want, got)) and want != got:
        out.append(f"{path}: expected {want!r}, got {got!r}")
    return out


def _neg(x):
    if isinstance(x, list):
        return [_neg(v) for v in x]
    return -x if isinstance(x, (int, float)) and not isinstance(x, bool) else x


def _results(job) -> dict:
    from p2s.outputs import results_json
    return json.loads(json.dumps(results_json.build(job)))


def test_sample_matches_golden(job):
    with gzip.open(GOLDEN, "rt") as fh:
        want = json.load(fh)
    got = _results(job)
    problems = diff(want, got)
    assert not problems, f"{len(problems)}+ differences on the {job.model.frame.solver} solver:\n" + "\n".join(problems)


def test_diff_catches_changes():
    want = {"a": [1.0, 2.0], "b": {"c": "x"}, "model3d": {"modes": [{"disp": [[1.0, -2.0]]}]}}
    assert diff(want, {"a": [1.0, 2.0], "b": {"c": "x", "new": 1}, "model3d": {"modes": [{"disp": [[-1.0, 2.0]]}]}}) == []
    assert diff(want, {"a": [1.0, 2.001], "b": {"c": "x"}, "model3d": {"modes": [{"disp": [[1.0, -2.0]]}]}})
    assert diff(want, {"a": [1.0], "b": {"c": "x"}, "model3d": {"modes": [{"disp": [[1.0, -2.0]]}]}})
    assert diff(want, {"a": [1.0, 2.0], "b": {}, "model3d": {"modes": [{"disp": [[1.0, -2.0]]}]}})
    assert diff(want, {"a": [1.0, 2.0], "b": {"c": "y"}, "model3d": {"modes": [{"disp": [[1.0, 2.0]]}]}})


def _update():
    sys.path.insert(0, os.path.dirname(__file__))
    from conftest import SAMPLE
    from p2s.pipeline import run
    job = run(SAMPLE, log=lambda *a: None)
    os.makedirs(os.path.dirname(GOLDEN), exist_ok=True)
    with gzip.GzipFile(GOLDEN, "wb", mtime=0) as fh:
        fh.write(json.dumps(_results(job), indent=0, sort_keys=True).encode())
    print(f"wrote {GOLDEN} ({os.path.getsize(GOLDEN) // 1024} KB, {job.model.frame.solver} solver)")


if __name__ == "__main__":
    if sys.argv[1:] != ["--update"]:
        sys.exit("usage: python tests/test_golden.py --update")
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    _update()
