"""`fact cleanup` for the chats' sandboxes: unused shared light containers and the session folders of ended runs."""

from pathlib import Path

import pytest
from fact.cli.light_cleanup import clean_light_containers, clean_local_sessions, reset_light_containers
from fact.cli.removal import Report
from fact.cli.sandbox_docker import DockerCli, LightContainer
from fact.core.light_sandbox import SESSION_MARKER
from fact.core.settings import Settings

STOPPED, RUNNING = "fact-light-acme.docker-0123", "fact-light-acme.docker-4567"
ENDED = {"run-ended": "run run-ended has ended"}


class FakeDocker(DockerCli):
    """The shared light containers in memory, with each running one's session folders."""

    def __init__(self) -> None:
        self.light = [
            LightContainer(STOPPED, "acme/docker", "exited"),
            LightContainer(RUNNING, "acme/docker", "running"),
        ]
        self.folders = {RUNNING: ["run-ended", "run-open"]}

    def check(self) -> None:
        pass

    def light_containers(self) -> list[LightContainer]:
        return list(self.light)

    def sessions(self, container: str) -> list[str]:
        return list(self.folders[container])

    def end_session(self, container: str, folder: str) -> None:
        self.folders[container].remove(folder)

    def remove_light(self, name: str) -> None:
        self.light = [c for c in self.light if c.name != name]


@pytest.fixture
def leftover(settings: Settings) -> Path:
    """Make a chat's session folder on this machine, its run ended, and beside it a run's workspace no chat's."""
    root = settings.workspaces_dir / "run-ended"
    root.mkdir(parents=True)
    (root / SESSION_MARKER).touch()
    (settings.workspaces_dir / "run-other").mkdir()
    return root


def _clean(settings: Settings, docker: FakeDocker, *, dry_run: bool) -> list[str]:
    lines: list[str] = []
    report = Report(dry_run=dry_run, echo=lines.append)
    ended = {**ENDED, "run-other": "run run-other has ended"}
    clean_local_sessions(settings, report, ended)
    clean_light_containers(report, docker, ended)
    return lines


def test_dry_run_lists_an_unused_shared_container_and_leftover_folders_and_removes_nothing(
    settings: Settings, leftover: Path
) -> None:
    docker = FakeDocker()

    lines = _clean(settings, docker, dry_run=True)

    assert f"would remove shared light container {STOPPED}: no session uses it: it is stopped" in lines
    assert f"would remove session folder {leftover}: run run-ended has ended" in lines
    assert f"would remove session folder run-ended in {RUNNING}: run run-ended has ended" in lines
    assert not any("run-other" in line or "run-open" in line for line in lines)
    assert leftover.is_dir()
    assert [c.name for c in docker.light] == [STOPPED, RUNNING]
    assert docker.folders[RUNNING] == ["run-ended", "run-open"]


def test_cleanup_removes_what_nothing_uses_and_keeps_the_running_container_and_open_sessions(
    settings: Settings, leftover: Path
) -> None:
    docker = FakeDocker()

    _clean(settings, docker, dry_run=False)

    assert not leftover.exists()
    assert (settings.workspaces_dir / "run-other").is_dir()  # not a chat's: left for a person
    assert [c.name for c in docker.light] == [RUNNING]
    assert docker.folders[RUNNING] == ["run-open"]


def test_reset_removes_every_shared_container() -> None:
    docker = FakeDocker()

    reset_light_containers(Report(dry_run=False, echo=lambda _line: None), docker)

    assert docker.light == []
