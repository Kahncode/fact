"""The runner's two stops, against real processes: the launcher's alone for an update, the workers too for `stop`."""

# ruff: noqa: F811 - the tests take the fixtures imported from runner_home_fakes by name

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fact.cli import processes
from fact.cli.dev_lock import LOCK_NAME
from fact.cli.main import app
from fact.cli.processes import Child, ChildSpec, RunDir
from fact.cli.runner_stop import stop_launcher
from runner_home_fakes import (
    FakeService,
    home,  # noqa: F401 - fixture
    service,  # noqa: F401 - fixture
)
from typer.testing import CliRunner

# Exits once its stop file appears, as a worker does.
WORKER = [
    sys.executable,
    "-c",
    (
        "import os, pathlib, time\nstop = pathlib.Path(os.environ['FACT_STOP_FILE'])\n"
        "while not stop.exists(): time.sleep(0.05)\n"
    ),
]
# Holds the home's lock, as a supervisor does, with its launcher's pid on its command line.
SUPERVISOR = (
    "import sys, time\nfrom pathlib import Path\nfrom fact.cli.dev_lock import DevLock\n"
    "lock = DevLock(Path(sys.argv[1]))\nlock.acquire()\nprint('ready', flush=True)\ntime.sleep(60)\n"
)
WAIT_S = 20


@pytest.fixture
def folder(home: Path) -> Path:
    home.mkdir(parents=True)
    return home


@pytest.fixture
def worker(folder: Path) -> Iterator[Child]:
    child = processes.start(ChildSpec("worker-1-abcabcabcabc-runner", WORKER), RunDir(folder / "run"))
    try:
        yield child
    finally:
        if child.proc is not None and not child.exited():
            processes.kill_tree(child.proc)
        assert child.popen is not None
        child.popen.wait(timeout=WAIT_S)


def _supervisor(folder: Path, launcher: int) -> subprocess.Popen[str]:
    argv = [sys.executable, "-c", SUPERVISOR, str(folder / LOCK_NAME), "--launcher", str(launcher)]
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, text=True)  # noqa: S603 - this interpreter, fixed arguments
    assert proc.stdout is not None
    assert proc.stdout.readline().strip() == "ready"
    return proc


def _ended_pid() -> int:
    """Return the pid of a process that has ended, as a stopped service's launcher has."""
    with subprocess.Popen([sys.executable, "-c", "pass"]) as ended:
        ended.wait(timeout=WAIT_S)
    return ended.pid


@pytest.mark.parametrize("launcher_gone", [True, False])
def test_stopping_for_an_update_ends_an_orphaned_supervisor_and_leaves_every_worker(
    folder: Path, service: FakeService, worker: Child, *, launcher_gone: bool
) -> None:
    service.is_installed = service.is_running = True
    supervisor = _supervisor(folder, _ended_pid() if launcher_gone else os.getpid())
    try:
        assert stop_launcher(folder, service) is True

        if launcher_gone:  # the stopped service's: ended, as the next supervisor needs the lock
            assert supervisor.wait(timeout=WAIT_S) is not None
        else:  # started in a terminal: left to it
            assert supervisor.poll() is None
        assert service.calls == ["stop"]
        assert not worker.exited()  # the next supervisor adopts it
        assert worker.name in RunDir(folder / "run").records()
    finally:
        supervisor.kill()
        supervisor.wait(timeout=WAIT_S)
        assert supervisor.stdout is not None
        supervisor.stdout.close()


def test_runner_stop_ends_the_workers_the_service_leaves(folder: Path, service: FakeService, worker: Child) -> None:
    service.is_installed = service.is_running = True

    result = CliRunner().invoke(app, ["runner", "stop"])

    assert result.exit_code == 0, result.output
    assert service.calls == ["stop"]
    assert worker.popen is not None
    assert worker.popen.wait(timeout=WAIT_S) == 0  # by its stop file: its step ends interrupted, to resume later
    assert RunDir(folder / "run").records() == {}
