"""A stuck test's name and stacks reach the log from an xdist worker (`stuck_tests.py`)."""

import os
import subprocess
import sys
from pathlib import Path

STUCK = "import threading\n\n\ndef test_never_ends():\n    threading.Event().wait()\n"
LIMIT_S = 50.0  # of the run, which its own 1 s timeout ends


def test_a_stuck_test_on_a_worker_whose_timeout_ends_it_prints_its_name_and_stack(tmp_path: Path) -> None:
    (tmp_path / "test_stuck.py").write_text(STUCK, encoding="utf-8")
    (tmp_path / "pytest.ini").write_text("[pytest]\nfaulthandler_timeout = 0.01\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env["PYTHONPATH"] = str(Path(__file__).parent)
    argv = [sys.executable, "-m", "pytest", "-n1", "-p", "stuck_tests", "--timeout=1", "--timeout-method=thread"]

    run = subprocess.run(  # noqa: S603 - this interpreter, fixed arguments
        argv, cwd=tmp_path, env=env, capture_output=True, timeout=LIMIT_S, check=False
    )

    log = run.stderr.decode("utf-8", "replace")
    dumped, _, report = log.partition("test_stuck.py::test_never_ends")  # faulthandler's stacks, then the timeout's
    assert "in test_never_ends" in dumped
    assert "in test_never_ends" in report
