# ruff: noqa: F811 - fixtures imported from read_list_env by name
"""
A batch of the to-read list meeting another writer of the task mirror, or a database that fails.

It writes again after a deadlock, and an issue it cannot save is put off, never the end of the pass.
"""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

import pytest
from db_conflicts import CONNECTION_FAILURE, DEADLOCK, operational
from fact.api.mirror.conflicts import ATTEMPTS
from fact.api.sync import read_list, run
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from mirror_github import MirrorGitHub
from mirror_rows import to_read
from read_list_env import add, github, key, read, rows, settings, sync  # noqa: F401 - fixtures
from sqlalchemy import func, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

type Save = Callable[[], Awaitable[Any]]


def _save_failing(monkeypatch: pytest.MonkeyPatch, failure: Callable[[AsyncSession, int, Save], Any]) -> list[int]:
    """Have `failure(session, call, save)` make the reader's saves of #1; return its calls."""
    real, calls = read_list.save_issues, []

    async def save_issues(session: AsyncSession, issues: Any, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        if key(1) not in [issue.key for issue in issues]:
            return await real(session, issues, *args, **kwargs)
        calls.append(1)
        return await failure(session, len(calls), lambda: real(session, issues, *args, **kwargs))

    monkeypatch.setattr(read_list, "save_issues", save_issues)
    return calls


async def _rename_both(app: FastAPI, github: MirrorGitHub) -> None:
    for n in (1, 2):
        github.issues[n].title = "Changed"
        github._touch(n)  # noqa: SLF001 - GitHub's own `updated_at`
    await add(app, 1, 2)


async def test_an_issue_that_keeps_deadlocking_is_put_off_and_the_pass_goes_on(
    app: FastAPI, github: MirrorGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    await sync(app, github)
    await _rename_both(app, github)

    async def deadlock(_session: AsyncSession, _call: int, save: Save) -> None:
        await save()  # its writes are made
        raise operational(DEADLOCK)

    calls = _save_failing(monkeypatch, deadlock)

    report = await sync(app, github)

    found = await rows(app)
    assert (found[key(1)].title, found[key(2)].title) == ("Issue 1", "Changed")  # #1 rolled back each time
    assert await to_read(app) == {key(1)}
    assert len(calls) == 2 * ATTEMPTS  # with its batch, then alone; not taken again this pass
    assert report.access is not None  # the later phases ran


async def test_a_lost_connection_is_not_tried_again_and_leaves_the_batch_on_the_list(
    app: FastAPI, github: MirrorGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def lost(_session: AsyncSession, _call: int, _save: Save) -> None:
        raise operational(CONNECTION_FAILURE)

    calls = _save_failing(monkeypatch, lost)
    await add(app, 1, 2)

    assert (await read(app, github)).failed

    assert len(calls) == 1
    assert await to_read(app) == {key(1), key(2)}


@pytest.mark.parametrize("step", ["read_changes", "compare_repo", "read_schedules_into_mirror", "resolve_stale"])
async def test_a_deadlock_in_another_phase_does_not_end_the_pass(
    app: FastAPI, github: MirrorGitHub, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    async def deadlock(*_args: Any, **_kw: Any) -> Any:  # noqa: ANN401
        raise operational(DEADLOCK)

    monkeypatch.setattr(run, step, deadlock)
    await add(app, 1)

    report = await sync(app, github)

    assert report.listed.read == 1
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
        .values(synced_at=func.now() - timedelta(minutes=1))
        .execution_options(synchronize_session=False)
    )


@pytest.mark.usefixtures("postgres_only")
async def test_on_postgres_a_deadlock_with_a_writer_in_the_opposite_order_is_written_on_a_retry(
    app: FastAPI, github: MirrorGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    await sync(app, github)
    await _rename_both(app, github)

    async def opposite_order(session: AsyncSession, call: int, save: Save) -> Any:  # noqa: ANN401
        """
        Hold #1 for the reader and #2 for a hydrate, then have each want the other's: Postgres ends the reader's.

        The outcome is forced, not raced for: Postgres checks a waiter for a deadlock once, `deadlock_timeout` after
        its wait began. The hydrate waits first and checks only after a minute, so the reader, which waits once the
        hydrate does and checks at once, is the one that finds the cycle and is cancelled.
        """
        if call > 1:
            return await save()
        await session.execute(_touch(1))
        async with app.state.sessions() as other:
            await _deadlock_timeout(other, "1min")
            await other.execute(_touch(2))
            pid = await other.scalar(text("SELECT pg_backend_pid()"))
            other_waits = asyncio.ensure_future(other.execute(_touch(1)))
            await _until_waiting(session, pid)
            await _deadlock_timeout(session, "10ms")
            failed = (await asyncio.gather(save(), return_exceptions=True))[0]  # it locks #1 and #2
            assert isinstance(failed, OperationalError)
            await session.rollback()  # the hydrate gets #1 and commits
            async with asyncio.timeout(5):
                await other_waits
            await other.commit()
        raise failed

    calls = _save_failing(monkeypatch, opposite_order)

    report = await sync(app, github)

    assert (await rows(app))[key(1)].title == "Changed"  # written on the retry
    assert len(calls) == 2  # noqa: PLR2004 - the deadlock, then the write again
    assert not report.listed.failed
