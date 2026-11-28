"""
`fact dev`'s task sync: every `task_sync.dev_interval_seconds` (2 minutes), one `python -m fact.api.sync` pass.

A restarter of the supervisor loop that starts nothing it supervises: it starts the time-boxed pass
(`--max-seconds task_sync.dev_max_seconds`) once the API accepts connections (the API migrates the database), never a
second one while one runs, from the same Python as the API (the newest pin's under `--pinned`). Its output goes to
`<data_dir>/run/task-sync.log`; a pass that exits non-zero is said so. Local sync is best effort.
"""

import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import IO

from fact.cli.dev_commands import plain_env
from fact.cli.supervisor import Changes, port_open
from fact.core.settings import Settings

LOG_NAME = "task-sync.log"


def sync_argv(python: list[str], settings: Settings) -> list[str]:
    return [*python, "-m", "fact.api.sync", "--max-seconds", str(settings.task_sync.dev_max_seconds)]


class TaskSync:
    """Start a sync pass every interval once `ready()` (the API is up); one at a time."""

    def __init__(  # noqa: PLR0913
        self,
        settings: Settings,
        python: Callable[[], list[str]],
        log_dir: Path,
        log: Callable[[str], None],
        *,
        ready: Callable[[], bool] | None = None,
        clock: Callable[[], float] = time.monotonic,
        popen: Callable[..., subprocess.Popen[bytes]] = subprocess.Popen,
    ) -> None:
        self._settings, self._python, self._log, self._clock, self._popen = settings, python, log, clock, popen
        self._log_path = log_dir / LOG_NAME
        self._ready = ready or (lambda: port_open(settings.api.host, settings.api.port))
        self._next = 0.0
        self._proc: subprocess.Popen[bytes] | None = None
        self._out: IO[bytes] | None = None

    def _reap(self) -> bool:
        """Whether no pass is running (noting how the last one ended)."""
        if self._proc is None:
            return True
        code = self._proc.poll()
        if code is None:
            return False
        if code != 0:
            self._log(f"task sync exited {code}; see {self._log_path}")
        if self._out is not None:
            self._out.close()
        self._proc = self._out = None
        return True

    def __call__(self) -> Changes | None:
        if not self._reap() or self._clock() < self._next or not self._ready():
            return None
        self._next = self._clock() + self._settings.task_sync.dev_interval_seconds
        self._log_path.parent.mkdir(parents=True, exist_ok=True)
        self._out = self._log_path.open("ab")
        argv = sync_argv(self._python(), self._settings)
        try:
            self._proc = self._popen(argv, stdout=self._out, stderr=subprocess.STDOUT, env=plain_env(os.environ))
        except OSError as exc:
            self._log(f"cannot start the task sync: {exc}")
            self._out.close()
            self._out = None
        return None
