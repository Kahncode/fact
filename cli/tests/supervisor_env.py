"""Shared by the supervisor's tests: a run folder, a child that sleeps and one that stops on its stop file."""

import sys
from pathlib import Path

import pytest
from fact.cli.processes import ChildSpec, RunDir

SLEEPER = [sys.executable, "-c", "import time; print('up', flush=True); time.sleep(60)"]
# Exits 0 once its stop file appears, as the API and the worker do.
GRACEFUL = [
    sys.executable,
    "-c",
    (
        "import os, pathlib, time\n"
        "stop = pathlib.Path(os.environ['FACT_STOP_FILE'])\n"
        "print('ready', flush=True)\n"
        "while not stop.exists(): time.sleep(0.05)\n"
        "print('stopped gracefully', flush=True)\n"
    ),
]


def sleeper(name: str) -> ChildSpec:
    return ChildSpec(name, SLEEPER, graceful=False)  # killed, so the tests never wait for a graceful stop


@pytest.fixture
def run_dir(tmp_path: Path) -> RunDir:
    return RunDir(tmp_path / "run")
