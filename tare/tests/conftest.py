"""Fixtures of every test: a fixed git identity, and the measuring tools some tests need."""

from __future__ import annotations

import os
import shutil

import pytest

TOOLS = ("scc", "jscpd")


@pytest.fixture(autouse=True)
def git_identity(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """Commit with a fixed identity, none of the machine's git config (signing, hooks) applying."""
    config = tmp_path_factory.mktemp("gitconfig") / "config"
    config.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "tare")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "tare@example.com")


@pytest.fixture
def requires_tools() -> None:
    """Skip a test that runs scc and jscpd when they are not installed; CI sets TARE_REQUIRE_TOOLS so it fails."""
    absent = [name for name in TOOLS if shutil.which(name) is None]
    if absent and os.environ.get("TARE_REQUIRE_TOOLS"):
        pytest.fail(f"not on PATH: {', '.join(absent)}")
    if absent:
        pytest.skip(f"not on PATH: {', '.join(absent)}")
