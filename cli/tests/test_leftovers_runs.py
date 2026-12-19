"""
A runner's own cleanup of ended runs, and of what it cannot remove yet: Docker stopped, a file still in use.

Runs: ENDED ended 8 days ago, RECENT 1 day ago, OPEN is open and UNKNOWN unknown to the API (neither is named).
"""

import contextlib
import os
import sys
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fact.cli import leftovers, version_venvs
from fact.cli.ended_workspaces import asker
from fact.cli.leftovers import Machine, Quiet
from fact.cli.sandbox_docker import Container, Volume
from fact.core.settings import Settings
from leftovers_fakes import NOW, FakeDocker, ended_api, old, record, version

ENDED, RECENT, OPEN, UNKNOWN = "e" * 32, "f" * 32, "0" * 32, "9" * 32
OLD, NEW = "1" * 40, "3" * 40
MACHINE = Machine(packaged=True, runner=True)


def _ago(days: int) -> str:
    return (datetime.fromtimestamp(NOW, UTC) - timedelta(days=days)).isoformat()


def _sweep(settings: Settings, docker: FakeDocker, http: httpx.Client) -> list[str]:
    lines: list[str] = []
    leftovers.sweep(
        settings, MACHINE, Quiet(dry_run=False, echo=lines.append), docker=docker, ask_ended=asker(http), now=NOW
    )
    return lines


def test_a_run_ended_over_7_days_ago_loses_its_workspace_and_docker_waits_until_it_runs_again(
    settings: Settings,
) -> None:
    runs = (ENDED, RECENT, OPEN, UNKNOWN)
    for run_id in runs:
        (settings.workspaces_dir / run_id).mkdir(parents=True)
    harness = Volume(f"fact-tools-harness-{OLD}", "", "harness")  # of a version no longer installed
    docker = FakeDocker(
        containers_=[Container(f"fact-run-{r}", r, "fact-sandbox/acme/box:1") for r in runs],
        volumes_=[*(Volume(f"fact-ws-{r}", r) for r in runs), harness],
        up=False,
    )
    asked: list[list[str]] = []
    handler = ended_api({ENDED: _ago(8), RECENT: _ago(1)}, asked)

    with httpx.Client(base_url="http://api", transport=httpx.MockTransport(handler)) as http:
        down = _sweep(settings, docker, http)
        folders = sorted(p.name for p in settings.workspaces_dir.iterdir())
        names = docker.volume_names
        docker.up = True  # Docker is back
        _sweep(settings, docker, http)

    assert any("Docker is not available" in line for line in down)
    assert folders == sorted([RECENT, OPEN, UNKNOWN])  # the folder went while Docker was down
    assert names == {*(f"fact-ws-{r}" for r in runs), harness.name}
    assert sorted(c.name for c in docker.containers_) == sorted(f"fact-run-{r}" for r in (RECENT, OPEN, UNKNOWN))
    assert docker.volume_names == {f"fact-ws-{r}" for r in (RECENT, OPEN, UNKNOWN)}
    assert asked[0] == sorted(runs)  # only the runs it holds a workspace of


@contextlib.contextmanager
def _in_use(folder: Path) -> Iterator[None]:
    """Hold a file of `folder` open (Windows refuses to move it then); elsewhere, make its parent read-only."""
    if sys.platform == "win32":
        with (folder / ".venv" / "held").open("w", encoding="utf-8"):
            yield
        return
    folder.parent.chmod(0o555)
    try:
        yield
    finally:
        folder.parent.chmod(0o755)


@pytest.mark.skipif(sys.platform != "win32" and os.geteuid() == 0, reason="root renames in a read-only folder")
def test_a_version_still_in_use_is_kept_logged_and_removed_at_a_later_pass(settings: Settings) -> None:
    for sha in (OLD, NEW):
        version(settings, sha, betterleaks="0.0.1", light="FROM scratch\n")
    version_venvs.set_current(settings, NEW)
    record(settings, 3, NEW, {})
    drained = old(version_venvs.version_dir(settings, OLD))
    docker = FakeDocker(up=False)

    with httpx.Client(base_url="http://api") as http:
        with _in_use(drained):
            lines = _sweep(settings, docker, http)
        assert drained.exists()
        assert any(line.startswith(f"could not remove versions/{OLD}") for line in lines)
        _sweep(settings, docker, http)

    assert not drained.exists()
