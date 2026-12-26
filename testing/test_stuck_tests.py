"""A stuck test's name and stacks reach the log from an xdist worker (`stuck_tests.py`)."""

import os
import subprocess
import sys
from pathlib import Path

# faulthandler's timeout would dump at a moment of the clock's choosing, so the test dumps, to where that timeout writes
STUCK = """
import faulthandler
import threading

from _pytest.faulthandler import fault_handler_stderr_fd_key


def test_never_ends(pytestconfig):
    faulthandler.dump_traceback(file=pytestconfig.stash[fault_handler_stderr_fd_key])
    threading.Event().wait()
"""
# The timeout counts from the test's call: a slow setup is never what its report shows
INI = "[pytest]\ntimeout = 1\ntimeout_method = thread\ntimeout_func_only = true\n"
LIMIT_S = 50.0  # of the run, which its own 1 s timeout ends


def test_a_stuck_test_on_a_worker_whose_timeout_ends_it_prints_its_name_and_stack(tmp_path: Path) -> None:
    (tmp_path / "test_stuck.py").write_text(STUCK, encoding="utf-8")
    (tmp_path / "pytest.ini").write_text(INI, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env["PYTHONPATH"] = str(Path(__file__).parent)
    argv = [sys.executable, "-m", "pytest", "-n1", "-p", "stuck_tests"]

    run = subprocess.run(  # noqa: S603 - this interpreter, fixed arguments
        argv, cwd=tmp_path, env=env, capture_output=True, timeout=LIMIT_S, check=False
    )

    log = run.stderr.decode("utf-8", "replace")
    dumped, _, report = log.partition("test_stuck.py::test_never_ends")  # faulthandler's stacks, then the timeout's
    assert "in test_never_ends" in dumped
    assert "in test_never_ends" in report
