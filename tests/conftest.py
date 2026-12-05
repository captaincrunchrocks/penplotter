import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from plotter.grbl.controller import Controller  # noqa: E402
from plotter.grbl.simulator import GrblSimulator  # noqa: E402


@pytest.fixture
def sim():
    return GrblSimulator(speed=200.0, boot_delay=0.05)


@pytest.fixture
def ctrl(sim):
    c = Controller(lambda port: sim)
    c.auto_reconnect = False
    c.connect("SIM")
    yield c
    c.disconnect()


@pytest.fixture
def files():
    return ROOT / "test_files"
