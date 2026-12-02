"""The site's token CSS is generated from the web app's `tokens.json`, and `--check` catches it going stale."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent
SCRIPT = SCRIPTS / "site_tokens.py"
TOKENS = SCRIPTS.parent / "docs" / "web" / "design" / "tokens.json"


def run(*args: str | Path) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, str(SCRIPT), *map(str, args)]
    return subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603


def test_site_tokens_are_current() -> None:
    result = run("--check")
    assert result.returncode == 0, result.stderr


def test_check_fails_once_tokens_change_and_passes_once_regenerated(tmp_path: Path) -> None:
    tokens, output = tmp_path / "tokens.json", tmp_path / "tokens.css"
    shutil.copy(TOKENS, tokens)
    paths = ("--tokens", tokens, "--output", output)
    assert run(*paths).returncode == 0
    assert run("--check", *paths).returncode == 0

    changed = json.loads(tokens.read_text(encoding="utf-8"))
    changed["color"]["brand"]["paper"]["light"] = "#ffffff"
    tokens.write_text(json.dumps(changed), encoding="utf-8")
    stale = run("--check", *paths)
    assert stale.returncode == 1
    assert "out of date" in stale.stderr

    assert run(*paths).returncode == 0
    assert run("--check", *paths).returncode == 0
    assert "--paper: #ffffff;" in output.read_text(encoding="utf-8")
