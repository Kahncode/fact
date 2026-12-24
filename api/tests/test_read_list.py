"""
The to-read list read in batches: what stays on it, what a failure puts off, and two readers of one repository.

A batch meeting another writer of the mirror writes again after a deadlock, and an issue it cannot save is left for later.
"""

import asyncio
from collections.abc import Awaitable, Callable, Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from db_conflicts import CONNECTION_FAILURE, DEADLOCK, operational
from fact.api.mirror import to_read as listing
from fact.api.mirror.conflicts import ATTEMPTS
from fact.api.sync import read_list, run
from fact.api.sync.budget import Deadline
from fact.api.sync.read_list import ListRead, ListReader, read_repo
from fact.api.sync.run import SyncReport, sync_pass
from fact.core.model_columns import utcnow
from fact.core.models import Project
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.task_mirror_models import MirroredTask, TaskToRead
from fastapi import FastAPI
from issues_env import PROJECT, write_issues_config
from mirror_github import REPO, FakeApp, MirrorGitHub
from mirror_github_home import HomeGitHub
from mirror_rows import ask_comparison, load, to_read
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

READY, NEEDS_HUMAN = "fact:ready", "fact:needs-human"


def key(n: int) -> str:
    return f"gh:{REPO}#{n}"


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


async def _add(app: FastAPI, *numbers: int) -> None:
    async with app.state.sessions() as session:
        await listing.add(session, [key(n) for n in numbers])
        await session.commit()


async def _read(app: FastAPI, github: MirrorGitHub) -> ListRead:
    return await read_repo(ListReader(app.state.settings, app.state.sessions, FakeApp(github)), REPO)  # type: ignore[arg-type]


async def _sync(app: FastAPI, github: MirrorGitHub) -> SyncReport:
    return await sync_pass(app.state.settings, app.state.sessions, FakeApp(github), Deadline(60))  # type: ignore[arg-type]


async def _rows(app: FastAPI) -> dict[str, MirroredTask]:
    async with app.state.sessions() as session:
        return await load(session)


def _during_the_read(monkeypatch: pytest.MonkeyPatch, meanwhile: Callable[[int], Awaitable[None]]) -> list[list[str]]:
    """Run `meanwhile(batch)` once GitHub answered each batch, before it is saved; return the batches asked for."""
    real, batches = read_list.read_batch, []

    async def read_batch(client: httpx.AsyncClient, wanted: list[Any]) -> Any:  # noqa: ANN401
        batches.append([w.key for w in wanted])
        answer = await real(client, wanted)
        await meanwhile(len(batches))
        return answer

    monkeypatch.setattr(read_list, "read_batch", read_batch)
    return batches


async def test_an_issue_added_again_while_it_is_read_is_read_once_more(
    app: FastAPI, github: MirrorGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def changed_again(batch: int) -> None:
        if batch == 1:
            github.issues[1].title = "Changed again"
            github._touch(1)  # noqa: SLF001 - GitHub's own `updated_at`
            await _add(app, 1)

    batches = _during_the_read(monkeypatch, changed_again)
    await _add(app, 1, 2)

    await _read(app, github)

    assert batches == [[key(1), key(2)], [key(1)]]
    assert (await _rows(app))[key(1)].title == "Changed again"
    assert await to_read(app) == set()


async def test_two_readers_never_read_a_repository_at_once_nor_leave_what_the_other_was_told(
    app: FastAPI, github: MirrorGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def second_instance(batch: int) -> None:
        if batch == 1:
            await _add(app, 2)
            assert app.state.engine.pool.checkedout() == 0  # the first holds no transaction while GitHub answers
            assert (await _read(app, github)).read == 0

    batches = _during_the_read(monkeypatch, second_instance)
    await _add(app, 1)

    assert (await _read(app, github)).read == 2  # noqa: PLR2004 - its own issue, and the one added meanwhile

    assert batches == [[key(1)], [key(2)]]


async def test_a_failed_read_stays_on_the_list_and_waits_unless_it_is_added_again(
    app: FastAPI, github: MirrorGitHub
) -> None:
    real = github.handle
    github.handle = lambda r: httpx.Response(502, json={"message": "Bad gateway"})  # type: ignore[method-assign]  # noqa: ARG005
    await _add(app, 1)
    asked = utcnow()

    assert (await _read(app, github)).failed

    github.handle = real  # type: ignore[method-assign]
    assert (await _read(app, github)).read == 0  # not in a tight loop
    async with app.state.sessions() as session:
        row = await session.get(TaskToRead, key(1))
        assert row is not None
        assert row.read_after >= asked + listing.RETRY
        row.read_after = asked - timedelta(seconds=1)  # its time came
        await session.commit()
    assert (await _read(app, github)).read == 1
    assert await to_read(app) == set()


async def test_an_issue_that_keeps_failing_holds_no_other_back(app: FastAPI) -> None:
    await _add(app, 1)
    async with app.state.sessions() as session:
        await session.execute(update(TaskToRead).values(failures=listing.ALONE_AFTER))
        await session.commit()
    await _add(app, 2)

    async with app.state.sessions() as session:
        assert [item.key for item in await listing.take(session, REPO, utcnow(), 100)] == [key(2)]


async def test_an_issue_the_batch_did_not_return_is_read_alone_before_its_row_goes(
    app: FastAPI, github: MirrorGitHub
) -> None:
    await _sync(app, github)
    real, missed = github.node, []

    def node(n: int) -> dict | None:
        if n == 2 and not missed:  # noqa: PLR2004 - the batch's read of #2 misses, as a flaky answer would
            missed.append(n)
            return None
        return real(n)

    github.node = node  # type: ignore[method-assign]
    await _add(app, 1, 2)

    done = await _read(app, github)

    assert (done.gone, missed) == ([], [2])
    assert set(await _rows(app)) == {key(1), key(2)}


async def test_an_issue_the_mirror_does_not_follow_is_taken_off_unread(app: FastAPI, github: MirrorGitHub) -> None:
    async with app.state.sessions() as session:
        await listing.add(session, ["gh:other/lib#3"])
        await session.commit()

    await read_repo(ListReader(app.state.settings, app.state.sessions, FakeApp(github)), "other/lib")  # type: ignore[arg-type]

    assert (github.requests, await to_read(app)) == ([], set())


async def test_a_change_wakes_the_projects_whose_tasks_it_frees(app: FastAPI, github: MirrorGitHub) -> None:
    await _sync(app, github)
    async with app.state.sessions() as session:
        waiting = MirroredTask(key="gh:acme/other#9", repo="acme/other", project="other", state="open", labels=[])
        waiting.links, waiting.blockers, waiting.waiting_on = [], [key(1)], [key(1)]
        session.add(waiting)
        await session.commit()
    github.issues[1].state, github.issues[1].reason = "closed", "completed"
    await _add(app, 1)

    assert (await _read(app, github)).woken == {PROJECT, "other"}


async def _without_a_config(app: FastAPI, github: MirrorGitHub) -> HomeGitHub:
    """Have the project's `.fact/project.yaml` be on GitHub, which cannot give it."""
    async with app.state.sessions() as session:
        await session.execute(update(Project).where(Project.name == PROJECT).values(path=None))
        await session.commit()
    home = HomeGitHub()
    home.issues, home.config_status = github.issues, 503
    return home


async def test_a_project_whose_config_cannot_be_read_keeps_its_rows(app: FastAPI, github: MirrorGitHub) -> None:
    await _sync(app, github)
    home = await _without_a_config(app, github)
    await ask_comparison(app)
    await _add(app, 1)

    report = await _sync(app, home)

    row = (await _rows(app))[key(1)]
    assert (row.minimal, row.project) == (False, PROJECT)
    assert (report.listed.read, report.listed.gone) == (1, [])


async def test_nothing_is_held_for_an_unsynced_repository_while_a_config_cannot_be_read(
    app: FastAPI, github: MirrorGitHub
) -> None:
    await _sync(app, github)
    github.issues[1].body = "Depends on other/lib#3\n"
    home = await _without_a_config(app, github)
    await ask_comparison(app)

    report = await _sync(app, home)

    assert report.held == []
    assert (await _rows(app))[key(1)].depends_on == ["gh:other/lib#3"]
    assert NEEDS_HUMAN not in github.issues[1].labels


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
    await _add(app, 1, 2)


async def test_an_issue_that_keeps_deadlocking_is_put_off_and_the_pass_goes_on(
    app: FastAPI, github: MirrorGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _sync(app, github)
    await _rename_both(app, github)

    async def deadlock(_session: AsyncSession, _call: int, save: Save) -> None:
        await save()  # its writes are made
        raise operational(DEADLOCK)

    calls = _save_failing(monkeypatch, deadlock)

    report = await _sync(app, github)

    rows = await _rows(app)
    assert (rows[key(1)].title, rows[key(2)].title) == ("Issue 1", "Changed")  # #1 rolled back each time
    assert await to_read(app) == {key(1)}
    assert len(calls) == 2 * ATTEMPTS  # with its batch, then alone; not taken again this pass
    assert report.access is not None  # the later phases ran


async def test_a_lost_connection_is_not_tried_again_and_leaves_the_batch_on_the_list(
    app: FastAPI, github: MirrorGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def lost(_session: AsyncSession, _call: int, _save: Save) -> None:
        raise operational(CONNECTION_FAILURE)

    calls = _save_failing(monkeypatch, lost)
    await _add(app, 1, 2)

    assert (await _read(app, github)).failed

    assert len(calls) == 1
    assert await to_read(app) == {key(1), key(2)}


@pytest.mark.parametrize("step", ["read_changes", "compare_repo", "read_schedules_into_mirror", "resolve_stale"])
async def test_a_deadlock_in_another_phase_does_not_end_the_pass(
    app: FastAPI, github: MirrorGitHub, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    async def deadlock(*_args: Any, **_kw: Any) -> Any:  # noqa: ANN401
        raise operational(DEADLOCK)

    monkeypatch.setattr(run, step, deadlock)
    await _add(app, 1)

    report = await _sync(app, github)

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
    await _sync(app, github)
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

    report = await _sync(app, github)

    assert (await _rows(app))[key(1)].title == "Changed"  # written on the retry
    assert len(calls) == 2  # noqa: PLR2004 - the deadlock, then the write again
    assert not report.listed.failed


async def test_one_statement_lists_any_number_of_issues_once_each(app: FastAPI) -> None:
    numbers = range(1, listing.CHUNK + 2)
    await _add(app, *numbers)
    await _add(app, *numbers)

    async with app.state.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(TaskToRead)) == len(numbers)
