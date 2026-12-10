"""Fixtures of every test: a fixed git identity, and the measuring tools some tests need."""

from __future__ import annotations

import os
import shutil

import pytest

from tare.plugins.typescript import node_modules

TOOLS = ("scc", "jscpd")
TS_PROGRAMS = ("node", "knip", "type-coverage", "depcruise")
TS_PACKAGES = ("eslint", "eslint-plugin-sonarjs", "@typescript-eslint/parser")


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
    _require([name for name in TOOLS if shutil.which(name) is None])


@pytest.fixture
def requires_ts_tools() -> None:
    """Skip a test that runs the TypeScript plugin's tools when they are not installed, as `requires_tools`."""
    modules = node_modules()
    absent = [name for name in TS_PROGRAMS if shutil.which(name) is None]
    absent += [name for name in TS_PACKAGES if modules is None or not (modules / name).is_dir()]
    _require(absent)


def _require(absent: list[str]) -> None:
    if absent and os.environ.get("TARE_REQUIRE_TOOLS"):
        pytest.fail(f"not installed: {', '.join(absent)}")
    if absent:
        pytest.skip(f"not installed: {', '.join(absent)}")
