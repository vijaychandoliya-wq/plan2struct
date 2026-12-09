import os
import sys

import pytest

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(ENGINE)
SAMPLE = os.path.join(ROOT, "samples", "g4-residential")
sys.path.insert(0, ENGINE)


@pytest.fixture(scope="session")
def job():
    from p2s.pipeline import run
    return run(SAMPLE, log=lambda *a: None)
