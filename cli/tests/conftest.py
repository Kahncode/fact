"""Shared fixtures for the CLI tests."""

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fact.core.settings import CONFIG_VAR, Settings, get_settings, reset_settings

# Test modules import shared helpers (such as `api_bridge`) by name; `--import-mode=importlib` adds no path.
if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    config = tmp_path / "fact.yaml"
    config.write_text(
        f"data_dir: {(tmp_path / 'data').as_posix()}\ntemporal:\n  address: localhost:7300\napi:\n  port: 8100\n",
        encoding="utf-8",
    )
    monkeypatch.setenv(CONFIG_VAR, str(config))
    reset_settings()
    yield get_settings()
    reset_settings()


class _NoDocker:
    """Docker as when it is not running: no CLI test touches the host's real sandboxes unless it passes its own."""

    def check(self) -> None:
        from fact.cli.sandbox_cleanup import DockerError  # noqa: PLC0415

        msg = "Docker is off in tests"
        raise DockerError(msg)


@pytest.fixture(autouse=True)
def _no_docker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("fact.cli.sandbox_cleanup.default_docker", _NoDocker)
