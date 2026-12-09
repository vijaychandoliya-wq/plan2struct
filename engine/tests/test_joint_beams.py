"""JointBeams (the indexed joint lookup design_columns uses) matches joint_beam_moments."""
import random
from types import SimpleNamespace as NS

from p2s.design.columns import JOINT_TOL, JointBeams, joint_beam_moments


def test_matches_the_scan_on_the_sample(job):
    model, beams = job.model, job.beams
    joints = JointBeams(model, beams)
    n = 0
    for c in model.scheme.columns:
        for li in range(len(model.levels)):
            assert joints.moments(li, c) == joint_beam_moments(model, beams, li, c), (li, c.id)
            n += 1
    assert n > 50
    assert any(v > 0 for c in model.scheme.columns for v in joints.moments(1, c).values())


def test_matches_the_scan_at_the_tolerance_edge():
    rng = random.Random(7)
    levels = [NS(name=n) for n in ("PL", "L1", "L2")]
    model = NS(levels=levels)
    grid = [-3.0, -0.005, 0.0, 0.004999, 3.0, 4.2]

    def near(v):                                     # on, just inside or just outside the tolerance
        return v + rng.choice([0.0, 0.0099, -0.0099, 0.0101, -0.0101, JOINT_TOL, -JOINT_TOL, 1e-12])

    beams = {}
    for i in range(400):
        x1, y1 = near(rng.choice(grid)), near(rng.choice(grid))
        if rng.random() < 0.5:
            x2, y2 = x1 + rng.choice([0.0, 0.003, 3.0, 4.2]), y1          # horizontal (along X)
        else:
            x2, y2 = x1, y1 + rng.choice([0.0, 0.003, 3.0, 4.2])          # along Y
        beams[f"{rng.choice(levels).name}:B{i}"] = {
            "x1": x1, "y1": y1, "x2": x2, "y2": y2,
            "cap": {"L": [rng.random(), rng.random()], "R": [rng.random(), rng.random()]}}
    joints = JointBeams(model, beams)
    for _ in range(600):
        col = NS(x=near(rng.choice(grid + [7.2, 6.0])), y=near(rng.choice(grid + [7.2, 6.0])))
        li = rng.randrange(len(levels))
        assert joints.moments(li, col) == joint_beam_moments(model, beams, li, col)


def test_later_beam_wins_as_in_the_scan():
    model = NS(levels=[NS(name="L1")])
    beams = {"L1:a": {"x1": 0.0, "y1": 0.0, "x2": 4.0, "y2": 0.0, "cap": {"L": [1, 2], "R": [3, 4]}},
             "L1:b": {"x1": 0.002, "y1": 0.0, "x2": 5.0, "y2": 0.0, "cap": {"L": [10, 20], "R": [30, 40]}}}
    col = NS(x=0.0, y=0.0)
    assert JointBeams(model, beams).moments(0, col) == joint_beam_moments(model, beams, 0, col) == {"X": 20, "Y": 0.0}
