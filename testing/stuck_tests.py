"""
A stuck test names itself in the log, on Windows' xdist workers too: pytest-timeout's report goes to their stderr.

A worker's stdout is the channel to its controller, so execnet points its file descriptor 1 at the null device, and on
Windows 2 as well, leaving the log's stderr to `sys.stderr` alone. Where the timeout ends the process instead of failing
the test (its `thread` method, Windows' only one), its report was written to that stdout and lost with the process.
pytest's faulthandler (`faulthandler_timeout`) already writes to `sys.stderr` as it is when pytest configures itself, the
log's; `test_stuck_tests.py` checks both.
"""

import os
import sys
import threading
from typing import TextIO

import pytest
import pytest_timeout
from _pytest.config import create_terminal_writer

_STDERR = pytest.StashKey[TextIO]()


def pytest_configure(config: pytest.Config) -> None:
    """On an xdist worker, keep its real stderr: once a test runs, `sys.stderr` is what pytest captures."""
    if hasattr(config, "workerinput"):
        config.stash[_STDERR] = os.fdopen(os.dup(sys.stderr.fileno()), "w", encoding="utf-8", errors="backslashreplace")


def pytest_unconfigure(config: pytest.Config) -> None:
    if _STDERR in config.stash:
        config.stash[_STDERR].close()
        del config.stash[_STDERR]


@pytest.hookimpl(tryfirst=True)
def pytest_timeout_set_timer(item: pytest.Item, settings: pytest_timeout.Settings) -> bool | None:
    """Time a worker's test with `_report` where the timeout ends the process; elsewhere leave it to pytest-timeout."""
    if settings.method != "thread" or _STDERR not in item.config.stash:
        return None
    timer = threading.Timer(settings.timeout, _report, (item, settings))

    def cancel() -> None:
        timer.cancel()
        timer.join()

    item.cancel_timeout = cancel  # what pytest-timeout's own cancel calls
    timer.start()
    return True


def _report(item: pytest.Item, settings: pytest_timeout.Settings) -> None:
    """Name the test, then let pytest-timeout write every thread's stack and end the process."""
    writer = create_terminal_writer(item.config, item.config.stash[_STDERR])
    writer.line()
    writer.line(f"Timeout (>{settings.timeout}s): {item.nodeid}")
    writer.flush()
    item.config.pluginmanager.get_plugin("terminalreporter")._tw = writer  # noqa: SLF001 - where its report goes
    pytest_timeout.timeout_timer(item, settings)
