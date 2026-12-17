"""
End the servers a test process started once that process is gone, however it went.

A test server is shut down by the test that started it. A test process that is killed shuts nothing down: on Windows
pytest-timeout ends the whole process at a test's timeout, and the server lives on, holding its memory, its working
folder and the test's output pipe. So `guard` names each server to a watcher, a process of its own that waits for its
standard input to close, which the system does when the test process ends for any reason, then kills them.

What a server started is killed with it: `temporal` on PATH may be a shim that starts the real one (scoop's is).

The watcher runs while the test process is being torn down, when Windows may refuse to open a process for a moment: no
refusal stops it from killing the others, and it tries again until all are gone. What it could not end it says on the
test process's standard error.
"""

import atexit
import contextlib
import signal
import subprocess
import sys
import time
from collections.abc import Iterable, Iterator

import psutil

END_S = 10.0  # how long a killed process, or the watcher, has to end
AGAIN_S = 0.5  # how long a killed process has before it is killed again

_watcher: subprocess.Popen[str] | None = None


def _started_watcher() -> subprocess.Popen[str]:
    """Start the process's one watcher on first use; a normal exit closes it and waits for it."""
    global _watcher  # noqa: PLW0603 - one per test process
    if _watcher is None:
        _watcher = subprocess.Popen(  # noqa: S603 - this file
            [sys.executable, __file__],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            text=True,
            start_new_session=True,  # a Ctrl-C or a signal to the tests' group is not for it
        )
        atexit.register(_watcher.communicate, timeout=END_S)
    return _watcher


def guard(processes: Iterable[psutil.Process]) -> None:
    """Have `processes`, and what they start, killed once this process is gone."""
    stdin = _started_watcher().stdin
    assert stdin is not None
    for process in processes:
        with contextlib.suppress(psutil.NoSuchProcess):  # ended already
            stdin.write(f"{process.pid} {process.create_time()}\n")
    stdin.flush()


@contextlib.contextmanager
def guarding_new_children() -> Iterator[None]:
    """Guard every process the block starts, also when it fails or is canceled halfway."""
    _started_watcher()
    test_process = psutil.Process()
    before = set(test_process.children(recursive=True))
    try:
        yield
    finally:
        guard(set(test_process.children(recursive=True)) - before)


def _watch() -> None:
    """Collect the processes named on standard input until it closes, then kill them with all they started."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    guarded: set[psutil.Process] = set()
    for line in sys.stdin:
        pid, created = line.split()
        with contextlib.suppress(psutil.NoSuchProcess):
            process = psutil.Process(int(pid))
            if process.create_time() == float(created):  # not another process that took its pid
                guarded.add(process)
    for process in set(guarded):
        with contextlib.suppress(psutil.Error):
            guarded.update(process.children(recursive=True))
    this = psutil.Process()
    guarded.discard(this)
    with contextlib.suppress(psutil.Error):
        guarded -= set(this.parents())  # a venv's python.exe starts the real one: it can pass for a new child
    for problem in end(guarded):
        sys.stderr.write(f"server guard: {problem}\n")


def end(processes: Iterable[psutil.Process], timeout_s: float = END_S) -> list[str]:
    """Kill `processes`, again until they are gone or `timeout_s` passed; return why each left is still there."""
    alive, refused = list(processes), dict[int, str]()
    deadline = time.monotonic() + timeout_s
    while alive and time.monotonic() < deadline:
        for process in alive:
            try:
                process.kill()
                refused.pop(process.pid, None)
            except psutil.NoSuchProcess:
                pass
            except psutil.Error as exc:
                refused[process.pid] = str(exc)
        _, alive = psutil.wait_procs(alive, timeout=AGAIN_S)
    return [f"pid {p.pid} still runs: {refused.get(p.pid, 'killed, not gone')}" for p in alive]


if __name__ == "__main__":
    _watch()
