"""A Docker command that hangs, or that Docker itself fails, is noted for the runner's watch; a refused request is not."""

import sys
from pathlib import Path

import pytest
from fact.worker.runners import docker_cli
from fact.worker.runners.base import RunnerError
from fact.worker.runners.docker_failures import DockerFailures
from fact.worker.runners.process import spawn

HANGS = "import time; time.sleep(600)"


@pytest.fixture
def failures(monkeypatch: pytest.MonkeyPatch) -> DockerFailures:
    noted = DockerFailures()
    monkeypatch.setattr(docker_cli, "FAILURES", noted)
    return noted


def _docker_runs(monkeypatch: pytest.MonkeyPatch, script: str) -> None:
    """Have the `docker` CLI be a Python process running `script`, whatever its arguments."""

    async def fake(_argv: list[str], cwd: Path, env: dict[str, str]) -> object:
        return await spawn([sys.executable, "-c", script], cwd, env)

    monkeypatch.setattr(docker_cli, "spawn", fake)


def _exits(code: int, line: str) -> str:
    return f"print({line!r}); raise SystemExit({code})"


@pytest.mark.parametrize(
    ("command", "script", "noted"),
    [
        ("start", _exits(1, "request returned 500 Internal Server Error for API route and version"), True),
        ("start", _exits(1, "Cannot connect to the Docker daemon at unix:///var/run/docker.sock."), True),
        ("run", _exits(125, "Error response from daemon: no space left on device"), True),
        ("inspect", _exits(1, "Error response from daemon: No such container: c1"), False),
        ("run", _exits(1, "the container's own command failed"), False),
        ("run", _exits(0, "started"), False),
    ],
)
async def test_a_command_docker_fails_is_noted(
    monkeypatch: pytest.MonkeyPatch, failures: DockerFailures, command: str, script: str, *, noted: bool
) -> None:
    _docker_runs(monkeypatch, script)

    await docker_cli.docker([command, "c1"])

    assert (failures.take() is not None) is noted


async def test_a_command_that_hangs_is_noted_and_says_nothing_of_what_it_checks(
    monkeypatch: pytest.MonkeyPatch, failures: DockerFailures
) -> None:
    _docker_runs(monkeypatch, HANGS)
    monkeypatch.setattr(docker_cli.docker, "__defaults__", (0.1,))

    with pytest.raises(RunnerError, match="did not answer"):
        await docker_cli.runs(["run", "--rm"])

    assert failures.take() is not None


async def test_a_command_given_longer_is_noted_while_it_still_runs(
    monkeypatch: pytest.MonkeyPatch, failures: DockerFailures
) -> None:
    _docker_runs(monkeypatch, _exits(0, "removed"))
    monkeypatch.setattr(docker_cli, "HUNG_S", 0.0)

    code, _ = await docker_cli.docker(["rm", "--force"], docker_cli.REMOVE_TIMEOUT)

    assert code == 0
    assert "still running" in (failures.take() or "")
