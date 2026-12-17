"""`scripts/release_downloads.py` refuses a release download outside the shared install step (dependencies guide)."""

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "release_downloads.py"
URL = "https://github.com/acme/tool/releases/download/v1.0/tool.tar.gz"


def run(root: Path, *files: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, str(SCRIPT), "--root", str(root), *files]
    return subprocess.run(command, capture_output=True, text=True, check=False, timeout=30)  # noqa: S603


def test_the_repository_downloads_no_release_of_its_own() -> None:
    result = run(SCRIPT.parents[1])
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("name", "text"),
    [
        (".github/workflows/ci.yaml", f"jobs:\n  test:\n    steps:\n      - run: python -c 'x' {URL}\n"),
        (
            ".github/workflows/ci.yaml",
            "jobs:\n  test:\n    steps:\n      - run: curl -fsSL -o tool.tgz https://x.dev/t\n",
        ),
        (".github/actions/tools/action.yml", "runs:\n  steps:\n    - run: Invoke-WebRequest https://x.dev/t\n"),
        ("testing/conftest.py", f'urllib.request.urlopen("{URL}")\n'),
        ("scripts/fetch_tool.py", f'TOOL = "{URL}"\n'),
    ],
    ids=["workflow-url", "workflow-curl", "action-powershell", "test", "script"],
)
def test_a_release_download_outside_the_install_step_fails(tmp_path: Path, name: str, text: str) -> None:
    root = tmp_path / "répo with space"
    (root / name).parent.mkdir(parents=True)
    (root / name).write_text(text, encoding="utf-8")
    result = run(root, name)
    assert result.returncode == 1
    assert f"{name}:" in result.stderr
    assert "docs/guides/dependencies.md" in result.stderr


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("core/src/fact/core/betterleaks.py", f'RELEASE_URL = "{URL}"\n'),
        ("docker/api.Dockerfile", f"RUN curl --retry 5 {URL}\n"),
        ("README.md", f"Download it from {URL}.\n"),
        (".github/workflows/ci.yaml", "      # no curl here, only a comment\n      - run: uv sync\n"),
    ],
    ids=["a-pin", "a-dockerfile", "prose", "a-workflow-comment"],
)
def test_the_pins_the_dockerfiles_and_prose_pass(tmp_path: Path, name: str, text: str) -> None:
    (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / name).write_text(text, encoding="utf-8")
    assert run(tmp_path, name).returncode == 0
