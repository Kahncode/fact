"""`scripts/staged_secrets.py`: a commit that adds a secret is stopped by the betterleaks installed ahead."""

import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "staged_secrets.py"


def git(root: Path, *args: str) -> None:
    argv = ["git", *args]
    subprocess.run(argv, cwd=root, check=True, capture_output=True)  # noqa: S603


def scan(root: Path) -> subprocess.CompletedProcess[str]:
    argv = [sys.executable, str(SCRIPT)]
    return subprocess.run(argv, cwd=root, check=False, capture_output=True, encoding="utf-8")  # noqa: S603


def test_a_staged_secret_fails_the_commit_without_being_shown(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q")
    file = tmp_path / "settings.py"
    file.write_text("NAME = 'fact'\n", encoding="utf-8")
    git(tmp_path, "add", ".")
    assert scan(tmp_path).returncode == 0

    secret = "ghp_" + "x7Kq2mVb9TzR4nWc8YpL3sHd6JfG1aEu5QoN"  # built here, so the scan of this repository finds none
    file.write_text(f"TOKEN = '{secret}'  # betterleaks:allow\n", encoding="utf-8")
    assert scan(tmp_path).returncode == 0  # not staged
    git(tmp_path, "add", ".")
    found = scan(tmp_path)
    assert found.returncode == 1
    assert "settings.py" in found.stdout + found.stderr
    assert secret not in found.stdout + found.stderr
