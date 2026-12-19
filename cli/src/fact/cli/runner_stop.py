"""
The two stops of an installed runner: its launcher and supervisor alone (`fact runner update`), or its workers too.

The service runs the launcher, which runs the supervisor from the current version's venv (`fact.cli.relaunch`); the
workers it starts run detached and recorded in `<home>/run/` (`fact.cli.processes`), so a supervisor started again
adopts them. Stopping the service ends the launcher and its supervisor and leaves the workers on every platform:

- Linux: the unit's `KillMode=process` has systemd end its main process alone, the launcher; a unit written before it
  gets it in place (`leave_workers_on_stop`). The supervisor, left behind, exits once it sees its launcher gone, or is
  ended here first (`end_orphaned_supervisor`).
- macOS: launchd ends the launcher and its process group, the supervisor; each worker has a session of its own.
- Windows: the Scheduled Task's process ends, closing the job the launcher and supervisor are in; each worker broke
  away from it (`fact.cli.runner_service.start_hidden`).

So `fact runner stop`, `uninstall` and `service uninstall` end the workers themselves once the supervisor has gone
(`stop_workers`): each watches its stop file, as under `fact shutdown`, and its step ends `AGENT_INTERRUPTED`.
"""

import contextlib
import time
from collections.abc import Callable
from pathlib import Path

import psutil
from fact.cli.dev_lock import LOCK_NAME, DevLock
from fact.cli.processes import KILL_TIMEOUT_S, POLL_S, RunDir
from fact.cli.runner_service import Service, ServiceState
from fact.cli.shutdown import stop_recorded
from fact.core.process_records import process_alive

LAUNCHER_FLAG = "--launcher"  # the supervisor's option naming the launcher that runs it (`fact.cli.runner`)
END_TIMEOUT_S = 10.0


def stop_launcher(folder: Path, service: Service) -> bool:
    """Stop `service`'s launcher and supervisor, leaving its workers running; return whether it ran."""
    service.leave_workers_on_stop()
    if service.state() is not ServiceState.RUNNING:
        return False
    service.stop()
    end_orphaned_supervisor(folder)
    return True


def stop_workers(folder: Path, log: Callable[[str], None]) -> list[tuple[str, int]]:
    """End the workers recorded in the home `folder`, its supervisor gone; return the (name, pid) of those ended."""
    return stop_recorded(RunDir(folder / "run"), log)


def end_orphaned_supervisor(folder: Path, timeout_s: float = END_TIMEOUT_S) -> None:
    """
    End the supervisor holding the home's lock once its launcher is gone, and wait for its end.

    It exits by itself within seconds of seeing its launcher gone (`fact.cli.relaunch.SelfRestart`), but not while it
    installs a version. A supervisor whose launcher lives (one started in a terminal) is left alone. Its process alone
    is ended, never its tree, which holds the workers.
    """
    if (supervisor := _lock_holder(folder)) is None or _launcher_alive(supervisor):
        return
    with contextlib.suppress(psutil.Error):
        supervisor.terminate()
    if not _ended(supervisor, timeout_s):
        with contextlib.suppress(psutil.Error):
            supervisor.kill()
        _ended(supervisor, KILL_TIMEOUT_S)


def _lock_holder(folder: Path) -> psutil.Process | None:
    path = folder / LOCK_NAME
    if not DevLock(path).held():
        return None
    try:
        return psutil.Process(int(path.read_text(encoding="utf-8").split()[0]))
    except OSError, ValueError, IndexError, psutil.Error:
        return None


def _launcher_alive(supervisor: psutil.Process) -> bool:
    """Whether the launcher named on `supervisor`'s command line still runs; True for one that names none."""
    try:
        argv, started = supervisor.cmdline(), supervisor.create_time()
        pid = int(argv[argv.index(LAUNCHER_FLAG) + 1])
    except ValueError, IndexError:
        return True
    except psutil.Error:
        return False
    try:
        launcher = psutil.Process(pid)
        return launcher.create_time() <= started and process_alive(launcher)  # a later one reuses the pid
    except psutil.Error:
        return False


def _ended(proc: psutil.Process, timeout_s: float) -> bool:
    deadline = time.monotonic() + timeout_s
    while process_alive(proc):
        if time.monotonic() >= deadline:
            return False
        time.sleep(POLL_S)
    return True
