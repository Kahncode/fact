"""`scripts/file_lengths.py` fails on a tracked code file over 300 lines and skips the generated ones AGENTS.md exempts."""

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "file_lengths.py"


def run(root: Path) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, str(SCRIPT), "--root", str(root)]
    return subprocess.run(command, capture_output=True, text=True, check=False, timeout=30)  # noqa: S603


def repository(tmp_path: Path, files: dict[str, int]) -> Path:
    """Make a git repository tracking each file with its number of lines."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)  # noqa: S603, S607
    for name, lines in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n" * lines, encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)  # noqa: S607
    return tmp_path


def test_the_repository_has_no_code_file_over_the_limit() -> None:
    result = run(SCRIPT.parents[1])
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


@pytest.mark.parametrize("name", ["core/a.py", "web/src/a.ts", "web/src/a.tsx", "site/a.js", "web/src/a.css"])
def test_a_code_file_of_301_lines_fails_naming_it(tmp_path: Path, name: str) -> None:
    result = run(repository(tmp_path, {name: 301, "core/ok.py": 300}))
    assert result.returncode == 1
    assert result.stderr.splitlines() == [f"{name}: 301 lines (limit 300)"]


def test_generated_files_and_files_that_are_not_code_are_skipped(tmp_path: Path) -> None:
    files = {"web/src/api/schema.ts": 400, "web/src/styles/index.css": 400, "README.md": 400, "a.json": 400}
    result = run(repository(tmp_path, files))
    assert (result.returncode, result.stderr) == (0, "")


def test_an_untracked_file_is_not_checked(tmp_path: Path) -> None:
    root = repository(tmp_path, {"core/ok.py": 1})
    (root / "core/scratch.py").write_text("x\n" * 400, encoding="utf-8")
    assert run(root).returncode == 0
