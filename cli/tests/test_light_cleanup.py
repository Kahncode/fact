"""`fact cleanup` for the chats' sandboxes: unused shared light containers and the session folders of ended runs."""

from pathlib import Path

import pytest
from fact.cli.light_cleanup import clean_light_containers, clean_local_workspaces, reset_light_containers
from fact.cli.removal import Report
from fact.cli.sandbox_docker import DockerCli, LightContainer
from fact.core.light_sandbox import SESSION_MARKER
from fact.core.settings import Settings

STOPPED, RUNNING = "fact-light-acme.docker-0123", "fact-light-acme.docker-4567"
REBOOTED = "fact-light-acme.docker-89ab"  # stopped by a reboot, an open chat's folder in it
ENDED = {"run-ended": "run run-ended has ended"}


class FakeDocker(DockerCli):
    """The shared light containers in memory, with each running one's session folders."""

    def __init__(self) -> None:
        self.light = [
            LightContainer(STOPPED, "acme/docker", "exited"),
            LightContainer(RUNNING, "acme/docker", "running"),
            LightContainer(REBOOTED, "acme/docker", "exited"),
        ]
        self.folders = {STOPPED: ["run-ended"], RUNNING: ["run-ended", "run-open"], REBOOTED: ["run-ended", "run-open"]}

    def check(self) -> None:
        pass

    def light_containers(self) -> list[LightContainer]:
        return list(self.light)

    def sessions(self, container: str) -> list[str]:
        assert self._state(container) == "running"
        return list(self.folders[container])

    def stored_sessions(self, container: str) -> list[str]:
        assert self._state(container) != "running"
        return list(self.folders[container])

    def _state(self, name: str) -> str:
        return next(c.state for c in self.light if c.name == name)

    def end_session(self, container: str, folder: str) -> None:
        self.folders[container].remove(folder)

    def remove_light(self, name: str) -> None:
        self.light = [c for c in self.light if c.name != name]


@pytest.fixture
def leftover(settings: Settings) -> Path:
    """Make a chat's session folder on this machine, its run ended, beside a failed run's workspace and an open run's."""
    root = settings.workspaces_dir / "run-ended"
    root.mkdir(parents=True)
    (root / SESSION_MARKER).touch()
    (settings.workspaces_dir / "run-failed" / "repo").mkdir(parents=True)
    (settings.workspaces_dir / "run-open").mkdir()
    return root


def _clean(settings: Settings, docker: FakeDocker, *, dry_run: bool) -> list[str]:
    lines: list[str] = []
    report = Report(dry_run=dry_run, echo=lines.append)
    ended = {**ENDED, "run-failed": "run run-failed has ended"}
    clean_local_workspaces(settings, report, ended)
    clean_light_containers(report, docker, ended)
    return lines


def test_dry_run_lists_an_unused_shared_container_and_leftover_folders_and_removes_nothing(
    settings: Settings, leftover: Path
) -> None:
    docker = FakeDocker()

    lines = _clean(settings, docker, dry_run=True)

    stopped = f"would remove shared light container {STOPPED}: no session uses it: it is stopped and holds no open run's folder"
    assert stopped in lines
    assert f"would remove workspace {leftover}: run run-ended has ended" in lines
    assert f"would remove session folder run-ended in {RUNNING}: run run-ended has ended" in lines
    removals = [line for line in lines if line.startswith("would remove")]
    assert not any(name in line for line in removals for name in ("run-open", REBOOTED))
    assert leftover.is_dir()
    assert [c.name for c in docker.light] == [STOPPED, RUNNING, REBOOTED]
    assert docker.folders[RUNNING] == ["run-ended", "run-open"]


def test_cleanup_removes_what_nothing_uses_and_keeps_the_running_container_and_open_sessions(
    settings: Settings, leftover: Path
) -> None:
    docker = FakeDocker()

    _clean(settings, docker, dry_run=False)

    assert not leftover.exists()
    assert [p.name for p in settings.workspaces_dir.iterdir()] == ["run-open"]
    assert [c.name for c in docker.light] == [RUNNING, REBOOTED]  # REBOOTED holds an open chat's folder
    assert docker.folders[RUNNING] == ["run-open"]
    assert docker.folders[REBOOTED] == ["run-ended", "run-open"]


def test_reset_removes_every_shared_container() -> None:
    docker = FakeDocker()

    reset_light_containers(Report(dry_run=False, echo=lambda _line: None), docker)

    assert docker.light == []
