"""Setup shared by the harness's tests."""

import sys
from pathlib import Path

import pytest

# Test modules import shared helpers (`claude_results`) by name; `--import-mode=importlib` adds no path.
if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))


@pytest.fixture(autouse=True)
def _own_claude_config_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Give each test a Claude Code config dir of its own, never the machine's (a fact run's sandbox sets one).

    The sessions are kept in it and a resume looks for them in all its folders: in a shared one a test resumed what
    another had saved, and failed when it ran first.
    """
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-config"))
