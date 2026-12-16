"""`scripts/process_liveness.py` fails on any process liveness call but `process_alive`, naming each `path:line`."""

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "process_liveness.py"
RULE = "use fact.core.process_records.process_alive"
# built at runtime, so this file never holds a call the check refuses
CALLS = [
    "proc." + "is_running()",
    "psutil.pid_" + "exists(pid)",
    "proc.status() == psutil.STATUS_" + "ZOMBIE",
    "os.kill(proc.pid, " + "0)",
    "os.kill(int(pid), " + "0)",
]


def run(root: Path) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, str(SCRIPT), "--root", str(root)]
    return subprocess.run(command, capture_output=True, text=True, check=False, timeout=30)  # noqa: S603


def repository(tmp_path: Path, files: dict[str, str]) -> Path:
    """Make a git repository tracking each file with its text."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)  # noqa: S603, S607
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)  # noqa: S607
    return tmp_path


def test_the_repository_calls_only_process_alive() -> None:
    result = run(SCRIPT.parents[1])
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


@pytest.mark.parametrize("call", CALLS)
def test_a_liveness_call_fails_naming_its_path_and_line(tmp_path: Path, call: str) -> None:
    files = {"cli/tests/test_a.py": f"import os\n\n\nassert {call}\n", "core/ok.py": "x = 1\n"}
    result = run(repository(tmp_path, files))
    assert result.returncode == 1
    assert result.stderr.splitlines() == [f"cli/tests/test_a.py:4: {RULE}"]


def test_process_records_and_other_calls_are_not_flagged(tmp_path: Path) -> None:
    files = {
        "core/src/fact/core/process_records.py": "\n".join(CALLS),
        "cli/a.py": "os.kill(pid, signal.SIGTERM)\nprocess_alive(proc)\nproc.wait(timeout=10)\n",
        "web/a.py": CALLS[0],  # not a Python package of fact
    }
    result = run(repository(tmp_path, files))
    assert (result.returncode, result.stderr) == (0, "")
