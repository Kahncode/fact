"""
`fact cleanup` while the factory is off: it starts Temporal itself to tell which old versions runs are pinned to.

Needs the `temporal` CLI (dev server): the time-skipping test server has no Worker Deployment Versioning.
"""

import asyncio
import shutil
import subprocess
from contextlib import AsyncExitStack
from pathlib import Path

import pytest
import temporal_server
from fact.cli.cleanup import run_cleanup
from fact.cli.dev import run_dir
from fact.cli.dev_lock import LOCK_NAME, DevLock
from fact.cli.removal import Report
from fact.core import generations
from fact.core.generations import Generation
from fact.core.settings import Settings
from fact.core.temporal_namespaces import project_namespace
from versioned_workflow import make_current, pinned, until, worker

DRAINED, PINNED, CURRENT = (
    Generation(f"{n}-{str(n) * 12}", str(n) * 40, {"fact": str(n) * 40}, {"fact": f"config{n}"}) for n in (1, 2, 3)
)


async def _run_pinned_to_an_old_version(settings: Settings) -> None:
    """Leave a `temporal.db` with an open workflow pinned to `PINNED`, `CURRENT` the current version."""
    env_cm = await temporal_server.start_local(
        namespace=project_namespace(settings.temporal, "fact"),
        dev_server_extra_args=["--db-filename", str(settings.temporal_db_path)],
    )
    async with env_cm as env, AsyncExitStack() as stack:
        [(queue, old)], [(_, new)] = PINNED.versions(), CURRENT.versions()
        await stack.enter_async_context(worker(env.client, queue, old))
        await make_current(env.client, queue, old)
        handle = await env.client.start_workflow("waiter", id="run", task_queue=queue)
        await until(lambda: pinned(handle))
        await stack.enter_async_context(worker(env.client, queue, new))
        await make_current(env.client, queue, new)


@pytest.fixture
def source(tmp_path: Path) -> Path:
    repo = tmp_path / "source"
    subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)  # noqa: S603, S607
    return repo


@pytest.fixture
def stopped(settings: Settings) -> Settings:
    """Make a stopped factory's data folder: its three generations, each with its project pin."""
    for generation in (DRAINED, PINNED, CURRENT):
        generations.write(generations.generations_dir(settings.data_dir), generation)
        (settings.pinned_dir / "projects" / "fact" / generation.projects["fact"]).mkdir(parents=True)
    return settings


def _kept(settings: Settings) -> list[str]:
    return [g.id for g in generations.all_generations(generations.generations_dir(settings.data_dir))]


def _files(settings: Settings) -> dict[Path, int]:
    return {p: p.stat().st_mtime_ns for p in settings.data_dir.rglob("*")}


def test_a_stopped_factory_s_drained_versions_go_and_one_with_an_open_run_stays(
    stopped: Settings, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asyncio.run(_run_pinned_to_an_old_version(stopped))
    server = temporal_server.dev_server()
    monkeypatch.setattr(shutil, "which", lambda _name: server)
    before = _files(stopped)

    said: list[str] = []  # what cleanup says, so a failure shows why it kept or removed each
    dry = Report(dry_run=True, echo=said.append)
    run_cleanup(stopped, dry, None, repo=source)

    assert f"generation record {DRAINED.id}" in dry.removed, said
    assert f"generation record {PINNED.id}" not in dry.removed
    assert _files(stopped) == before

    report = Report(dry_run=False, echo=said.append)
    run_cleanup(stopped, report, None, repo=source)

    assert report.failures == 0, said
    assert _kept(stopped) == [PINNED.id, CURRENT.id], said
    assert {p.name for p in (stopped.pinned_dir / "projects" / "fact").iterdir()} == {"2" * 40, "3" * 40}
    assert run_dir(stopped).records() == {}  # its server has ended
    assert not DevLock(stopped.data_dir / LOCK_NAME).held()


def test_every_old_version_stays_when_temporal_cannot_be_started(
    stopped: Settings, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stopped.temporal_db_path.touch()
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    lines: list[str] = []

    run_cleanup(stopped, Report(dry_run=False, echo=lines.append), None, repo=source)

    assert _kept(stopped) == [DRAINED.id, PINNED.id, CURRENT.id]
    assert any("`temporal` is not on PATH" in line for line in lines)
