"""The supervisor's cleanup restarter: a slow pass never holds its loop, and a failed one is logged and tried again."""

import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fact.cli.drained_cleanup import SWEEP_INTERVAL_S, DrainedCleanup
from fact.cli.processes import RunDir

WAIT_S = 5.0


def _cleanup(tmp_path: Path, sweep: Any, **kw: Any) -> DrainedCleanup:  # noqa: ANN401 - a stand-in pass
    workers: Any = SimpleNamespace(directory=tmp_path / "generations", drained=set(), running=set())
    return DrainedCleanup(workers=workers, run_dir=RunDir(tmp_path / "run"), sweep=sweep, log=print, **kw)


def test_a_slow_pass_runs_beside_the_supervisors_loop_one_at_a_time(tmp_path: Path) -> None:
    started, release, done = threading.Event(), threading.Event(), threading.Event()
    passes: list[int] = []

    def slow() -> None:
        passes.append(1)
        started.set()
        release.wait(WAIT_S)
        done.set()

    now = [0.0]
    cleanup = _cleanup(tmp_path, slow, clock=lambda: now[0])
    assert cleanup() is None  # returned while the pass waits
    assert started.wait(WAIT_S)
    now[0] += SWEEP_INTERVAL_S  # due again, but the first is still under way
    cleanup()
    release.set()
    assert done.wait(WAIT_S)
    assert passes == [1]


def test_a_failed_pass_is_logged_and_tried_again(tmp_path: Path, capsys: Any) -> None:  # noqa: ANN401
    calls: list[int] = []

    def failing() -> None:
        calls.append(1)
        if len(calls) == 1:
            msg = "Docker hung"
            raise OSError(msg)

    now = [0.0]
    cleanup = _cleanup(tmp_path, failing, clock=lambda: now[0], start=lambda work: work())
    cleanup()
    now[0] += SWEEP_INTERVAL_S
    cleanup()

    assert len(calls) == 2  # noqa: PLR2004 - the failed pass, then the next one
    assert "cleanup failed (OSError('Docker hung'))" in capsys.readouterr().out
