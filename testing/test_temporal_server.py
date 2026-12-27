"""Which Temporal server the shared helpers start."""

import os
from pathlib import Path

import pytest
import temporal_server
import temporal_test_server
from fact.core import temporal_cli
from temporalio.testing import WorkflowEnvironment

TESTING = Path(__file__).resolve().parent


@pytest.fixture
def clis(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """Where each CLI would be, none of them there yet: the image's, the one in `~/.fact/tools/`, the one on PATH."""
    on_path = tmp_path / "bin" / ("temporal.exe" if os.name == "nt" else "temporal")
    monkeypatch.setattr(temporal_server, "DEV_SERVER", tmp_path / "opt" / "temporal")
    monkeypatch.setattr(temporal_server, "TOOLS", tmp_path / "tools")
    monkeypatch.setenv("PATH", str(on_path.parent))
    return {
        "image": temporal_server.DEV_SERVER,
        "tools": temporal_cli.installed_path(temporal_server.TOOLS),
        "path": on_path,
    }


def test_the_dev_server_is_the_images_else_the_pinned_one_else_the_one_on_path(clis: dict[str, Path]) -> None:
    for place in ("path", "tools", "image"):  # each wins over the ones before it
        clis[place].parent.mkdir(parents=True)
        clis[place].write_bytes(b"")
        clis[place].chmod(0o755)
        assert Path(temporal_server.dev_server()) == clis[place]


async def test_without_a_cli_a_test_fails_saying_how_to_install_it(
    clis: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert not any(path.exists() for path in clis.values())
    monkeypatch.setattr(WorkflowEnvironment, "start_local", None)  # never reached: it would download one
    with pytest.raises(RuntimeError, match=r"scripts/install_tools\.py"):
        await temporal_server.start_local()


def test_the_time_skipping_server_is_the_images_else_the_pinned_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(temporal_server, "TEST_SERVER", tmp_path / "opt" / "temporal-test-server")
    monkeypatch.setattr(temporal_server, "TOOLS", tmp_path / "tools")
    for place in (temporal_test_server.installed_path(temporal_server.TOOLS), temporal_server.TEST_SERVER):
        place.parent.mkdir(parents=True)
        place.write_bytes(b"")
        assert Path(temporal_server.test_server()) == place


async def test_without_a_time_skipping_server_a_test_fails_saying_how_to_install_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(temporal_server, "TEST_SERVER", tmp_path / "opt" / "temporal-test-server")
    monkeypatch.setattr(temporal_server, "TOOLS", tmp_path / "tools")
    monkeypatch.setattr(WorkflowEnvironment, "start_time_skipping", None)  # never reached: it would download one
    with pytest.raises(RuntimeError, match=r"scripts/install_tools\.py"):
        await temporal_server.start_time_skipping()


def test_the_sandbox_image_holds_the_pinned_servers() -> None:
    """Its Dockerfile cannot import the pins: the image's whole build context is its own folder."""
    dockerfile = (TESTING.parent / ".fact" / "sandboxes" / "python" / "Dockerfile").read_text(encoding="utf-8")
    assert f"ARG TEMPORAL_CLI_VERSION={temporal_cli.VERSION}\n" in dockerfile
    assert f"ARG TEMPORAL_TEST_SERVER_VERSION={temporal_test_server.VERSION}\n" in dockerfile
