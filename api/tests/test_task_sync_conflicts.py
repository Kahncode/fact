"""
A sync pass meeting another writer of the task mirror (the webhook, a hydrate).

It reads GitHub before it writes, writes again after a deadlock, and a conflict it cannot get past is left for the
next pass, never the end of the pass.
"""

import asyncio
from collections.abc import Awaitable, Callable, Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from db_conflicts import CONNECTION_FAILURE, DEADLOCK, operational
from fact.api.mirror.conflicts import ATTEMPTS
from fact.api.mirror.repos import project_repos
from fact.api.projects import ref_of
from fact.api.sync import hydrate, run
from fact.api.sync.budget import Budgets, Deadline, SyncContext
from fact.api.sync.hydrate import hydrate_due
from fact.api.sync.run import SyncReport
from fact.core.models import Project
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.settings_sections import TaskSyncSettings
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from issues_env import PROJECT, write_issues_config
from mirror_github import FakeApp, MirrorGitHub
from mirror_rows import load
from pass_env import sync_pass
from sqlalchemy import event, func, select, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

READY = "fact:ready"
READ_ALONE = 3  # the issue the batch misses, read alone after it


def key(n: int) -> str:
    return f"gh:acme/app#{n}"


@pytest.fixture
def github() -> MirrorGitHub:
    github = MirrorGitHub()
    github.add(1, READY)  # no relation: writing #1 locks no other row
    github.add(2, READY)
    return github


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    reset_settings()
    yield Settings()
    reset_settings()


def _settings(app: FastAPI) -> Settings:
    """Every row due at the hydrate phase (both ages 0), and no crawl."""
    sync = TaskSyncSettings(hydrate_max_age_seconds=0, hydrate_closed_max_age_seconds=0, crawl_pages_per_pass=0)
    return app.state.settings.model_copy(update={"task_sync": sync})


async def _sync(app: FastAPI, github: MirrorGitHub) -> SyncReport:
    return await sync_pass(_settings(app), app.state.sessions, FakeApp(github), Deadline(60))  # type: ignore[arg-type]


async def _read_at(app: FastAPI) -> dict[str, datetime | None]:
    """When the hydrate phase last wrote each row (the changes phase writes titles too, never this)."""
    async with app.state.sessions() as session:
        return {k: row.relations_synced_at for k, row in (await load(session)).items()}


async def test_the_hydrate_phase_reads_github_before_it_writes(app: FastAPI, github: MirrorGitHub) -> None:
    github.add(READ_ALONE, READY)
    await _sync(app, github)
    real = github.node
    github.node = lambda n: None if n == READ_ALONE else real(n)  # type: ignore[method-assign]
    dirty, during_writes = [False], []
    handle = github.handle

    def watched(request: Any) -> Any:  # noqa: ANN401
        during_writes.append(dirty[0])
        return handle(request)

    github.handle = watched  # type: ignore[method-assign]
    settings, fake = _settings(app), FakeApp(github)
    async with app.state.sessions() as session:
        watch = session.sync_session
        event.listen(watch, "after_flush", lambda *_: dirty.__setitem__(0, True))  # noqa: FBT003
        for done in ("after_commit", "after_rollback"):
            event.listen(watch, done, lambda *_: dirty.__setitem__(0, False))  # noqa: FBT003
        project = (await session.scalars(select(Project).where(Project.name == PROJECT))).one()
        synced, repos = await project_repos(session, settings, ref_of(project), fake)  # type: ignore[arg-type]
        ctx = SyncContext(
            session, fake, PROJECT, project.id, synced, repos, Budgets(settings.task_sync.rate_floor), Deadline(60)
        )  # type: ignore[arg-type]
        found = await hydrate_due(ctx, timedelta(0), timedelta(0))

    assert found.read == READ_ALONE  # the three rows, #3 by its single read
    assert during_writes  # GitHub was read
    assert not any(during_writes)  # never while a write of the mirror was not committed


type Save = Callable[[], Awaitable[Any]]


def _save_failing(monkeypatch: pytest.MonkeyPatch, failure: Callable[[AsyncSession, int, Save], Any]) -> list[int]:
    """Have `failure(session, call, save)` make the hydrate phase's saves of #1; return its calls."""
    real, calls = hydrate.save_issues, []

    async def save_issues(session: AsyncSession, issues: Any, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        if key(1) not in [issue.key for issue in issues]:
            return await real(session, issues, *args, **kwargs)
        calls.append(1)
        return await failure(session, len(calls), lambda: real(session, issues, *args, **kwargs))

    monkeypatch.setattr(hydrate, "save_issues", save_issues)
    return calls


async def test_a_row_that_keeps_deadlocking_is_left_for_the_next_pass_and_the_pass_goes_on(
    app: FastAPI, github: MirrorGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _sync(app, github)
    before = await _read_at(app)

    async def deadlock(_session: AsyncSession, _call: int, save: Save) -> None:
        await save()  # its writes are made
        raise operational(DEADLOCK)

    calls = _save_failing(monkeypatch, deadlock)

    report = await _sync(app, github)

    after = await _read_at(app)
    assert after[key(1)] == before[key(1)]  # rolled back each time
    assert after[key(2)] != before[key(2)]  # written
    assert report.hydrated is not None
    assert report.hydrated.conflicted == {key(1)}
    assert len(calls) == 2 * ATTEMPTS  # with its batch, then alone; given up, and not taken again this pass
    assert report.access is not None  # the later phases ran


async def test_an_operational_error_that_is_not_a_deadlock_still_ends_the_pass(
    app: FastAPI, github: MirrorGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _sync(app, github)

    async def lost(_session: AsyncSession, _call: int, _save: Save) -> None:
        raise operational(CONNECTION_FAILURE)

    calls = _save_failing(monkeypatch, lost)

    with pytest.raises(OperationalError):
        await _sync(app, github)
    assert len(calls) == 1  # not tried again


@pytest.mark.parametrize("step", ["read_changes", "crawl_repo", "read_schedules_into_mirror", "resolve_stale"])
async def test_a_deadlock_in_another_phase_does_not_end_the_pass(
    app: FastAPI, github: MirrorGitHub, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    async def deadlock(*_args: Any, **_kw: Any) -> Any:  # noqa: ANN401
        raise operational(DEADLOCK)

    monkeypatch.setattr(run, step, deadlock)

    report = await _sync(app, github)

    assert report.hydrated is not None
    assert report.access is not None  # the phases after it ran


async def _until_waiting(other: AsyncSession, pid: int) -> None:
    """Return once backend `pid` waits on a lock; Postgres signals nothing, so this asks it, under its own timeout."""
    blocked = text("SELECT cardinality(pg_blocking_pids(:pid))")
    async with asyncio.timeout(5):
        while not await other.scalar(blocked, {"pid": pid}):  # noqa: ASYNC110 - the server's state, not an event
            await asyncio.sleep(0.01)


async def _deadlock_timeout(session: AsyncSession, value: str) -> None:
    """Set when this transaction's wait for a lock runs Postgres's deadlock check (once, that long after it began)."""
    await session.execute(text(f"SET LOCAL deadlock_timeout = '{value}'"))


def _touch(n: int) -> Any:  # noqa: ANN401
    return (
        update(MirroredTask)
        .where(MirroredTask.key == key(n))
        .values(synced_at=func.now())
        .execution_options(synchronize_session=False)
    )


@pytest.mark.usefixtures("postgres_only")
async def test_on_postgres_a_deadlock_with_a_writer_in_the_opposite_order_is_written_on_a_retry(
    app: FastAPI, github: MirrorGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _sync(app, github)
    before = await _read_at(app)

    async def opposite_order(session: AsyncSession, call: int, save: Save) -> Any:  # noqa: ANN401
        """
        Hold #1 for the sync and #2 for the webhook, then have each want the other's: Postgres ends the sync's.

        The outcome is forced, not raced for: Postgres checks a waiter for a deadlock once, `deadlock_timeout` after
        its wait began. The webhook waits first and checks only after a minute, so the sync, which waits once the
        webhook does and checks at once, is the one that finds the cycle and is cancelled.
        """
        if call > 1:
            return await save()
        await session.execute(_touch(1))
        async with app.state.sessions() as webhook:
            await _deadlock_timeout(webhook, "1min")
            await webhook.execute(_touch(2))
            pid = await webhook.scalar(text("SELECT pg_backend_pid()"))
            webhook_waits = asyncio.ensure_future(webhook.execute(_touch(1)))
            await _until_waiting(session, pid)
            await _deadlock_timeout(session, "10ms")
            failed = (await asyncio.gather(save(), return_exceptions=True))[0]  # it locks #1 and #2
            assert isinstance(failed, OperationalError)
            await session.rollback()  # the webhook gets #1 and commits
            async with asyncio.timeout(5):
                await webhook_waits
            await webhook.commit()
        raise failed

    calls = _save_failing(monkeypatch, opposite_order)

    report = await _sync(app, github)

    assert (await _read_at(app))[key(1)] != before[key(1)]  # written on the retry
    assert len(calls) == 2  # noqa: PLR2004 - the deadlock, then the write again
    assert report.hydrated is not None
    assert report.hydrated.conflicted == set()
    assert report.access is not None  # the later phases ran
