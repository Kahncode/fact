# ruff: noqa: F811 - fixtures imported from read_list_env by name
"""The to-read list read in batches: what stays on it, what a failure puts off, and two readers of one repository."""

from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

import httpx
import pytest
from fact.api.mirror import to_read as listing
from fact.api.sync import read_list
from fact.api.sync.read_list import ListReader, read_repo
from fact.api.sync.service import Service, look_once
from fact.core.model_columns import utcnow
from fact.core.models import Project
from fact.core.task_mirror_models import MirroredTask, TaskToRead
from fastapi import FastAPI
from issues_env import PROJECT
from mirror_github import REPO, FakeApp, MirrorGitHub
from mirror_github_home import HomeGitHub
from mirror_rows import ask_comparison, to_read
from read_list_env import add, github, key, read, rows, settings, sync  # noqa: F401 - fixtures
from sqlalchemy import func, select, update

NEEDS_HUMAN = "fact:needs-human"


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
            await add(app, 1)

    batches = _during_the_read(monkeypatch, changed_again)
    await add(app, 1, 2)

    await read(app, github)

    assert batches == [[key(1), key(2)], [key(1)]]
    assert (await rows(app))[key(1)].title == "Changed again"
    assert await to_read(app) == set()


async def test_the_sync_service_reads_what_is_left_on_the_list_at_its_next_look(
    app: FastAPI, github: MirrorGitHub
) -> None:
    async with app.state.sessions() as session:  # no project is due
        await session.execute(update(Project).values(sync_due_at=utcnow() + timedelta(hours=1)))
        await session.commit()
    await add(app, 1)
    svc = Service(app.state, FakeApp(github), 3600, 60)  # type: ignore[arg-type]

    await look_once(svc)
    assert svc.reading is not None
    await svc.reading

    assert set(await rows(app)) == {key(1)}
    assert await to_read(app) == set()
    assert not svc.passes


async def test_two_readers_never_read_a_repository_at_once_nor_leave_what_the_other_was_told(
    app: FastAPI, github: MirrorGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def second_instance(batch: int) -> None:
        if batch == 1:
            await add(app, 2)
            assert app.state.engine.pool.checkedout() == 0  # the first holds no transaction while GitHub answers
            assert (await read(app, github)).read == 0

    batches = _during_the_read(monkeypatch, second_instance)
    await add(app, 1)

    assert (await read(app, github)).read == 2  # noqa: PLR2004 - its own issue, and the one added meanwhile

    assert batches == [[key(1)], [key(2)]]


async def test_a_failed_read_stays_on_the_list_and_waits_unless_it_is_added_again(
    app: FastAPI, github: MirrorGitHub
) -> None:
    real = github.handle
    github.handle = lambda r: httpx.Response(502, json={"message": "Bad gateway"})  # type: ignore[method-assign]  # noqa: ARG005
    await add(app, 1)
    asked = utcnow()

    assert (await read(app, github)).failed

    github.handle = real  # type: ignore[method-assign]
    assert (await read(app, github)).read == 0  # not in a tight loop
    async with app.state.sessions() as session:
        row = await session.get(TaskToRead, key(1))
        assert row is not None
        assert row.read_after >= asked + listing.RETRY
        row.read_after = asked - timedelta(seconds=1)  # its time came
        await session.commit()
    assert (await read(app, github)).read == 1
    assert await to_read(app) == set()


async def test_an_issue_that_keeps_failing_holds_no_other_back(app: FastAPI) -> None:
    await add(app, 1)
    async with app.state.sessions() as session:
        await session.execute(update(TaskToRead).values(failures=listing.ALONE_AFTER))
        await session.commit()
    await add(app, 2)

    async with app.state.sessions() as session:
        assert [item.key for item in await listing.take(session, REPO, utcnow(), 100)] == [key(2)]


async def test_an_issue_the_batch_did_not_return_is_read_alone_before_its_row_goes(
    app: FastAPI, github: MirrorGitHub
) -> None:
    await sync(app, github)
    real, missed = github.node, []

    def node(n: int) -> dict | None:
        if n == 2 and not missed:  # noqa: PLR2004 - the batch's read of #2 misses, as a flaky answer would
            missed.append(n)
            return None
        return real(n)

    github.node = node  # type: ignore[method-assign]
    await add(app, 1, 2)

    done = await read(app, github)

    assert (done.gone, missed) == ([], [2])
    assert set(await rows(app)) == {key(1), key(2)}


async def test_an_issue_the_mirror_does_not_follow_is_taken_off_unread(app: FastAPI, github: MirrorGitHub) -> None:
    async with app.state.sessions() as session:
        await listing.add(session, ["gh:other/lib#3"])
        await session.commit()

    await read_repo(ListReader(app.state.settings, app.state.sessions, FakeApp(github)), "other/lib")  # type: ignore[arg-type]

    assert (github.requests, await to_read(app)) == ([], set())


async def test_a_change_wakes_the_projects_whose_tasks_it_frees(app: FastAPI, github: MirrorGitHub) -> None:
    await sync(app, github)
    async with app.state.sessions() as session:
        waiting = MirroredTask(key="gh:acme/other#9", repo="acme/other", project="other", state="open", labels=[])
        waiting.links, waiting.blockers, waiting.waiting_on = [], [key(1)], [key(1)]
        session.add(waiting)
        await session.commit()
    github.issues[1].state, github.issues[1].reason = "closed", "completed"
    await add(app, 1)

    assert (await read(app, github)).woken == {PROJECT, "other"}


async def _without_a_config(app: FastAPI, github: MirrorGitHub) -> HomeGitHub:
    """Have the project's `.fact/project.yaml` be on GitHub, which cannot give it."""
    async with app.state.sessions() as session:
        await session.execute(update(Project).where(Project.name == PROJECT).values(path=None))
        await session.commit()
    home = HomeGitHub()
    home.issues, home.config_status = github.issues, 503
    return home


async def test_a_project_whose_config_cannot_be_read_keeps_its_rows(app: FastAPI, github: MirrorGitHub) -> None:
    await sync(app, github)
    home = await _without_a_config(app, github)
    await ask_comparison(app)
    await add(app, 1)

    report = await sync(app, home)

    row = (await rows(app))[key(1)]
    assert (row.minimal, row.project) == (False, PROJECT)
    assert (report.listed.read, report.listed.gone) == (1, [])


async def test_nothing_is_held_for_an_unsynced_repository_while_a_config_cannot_be_read(
    app: FastAPI, github: MirrorGitHub
) -> None:
    await sync(app, github)
    github.issues[1].body = "Depends on other/lib#3\n"
    home = await _without_a_config(app, github)
    await ask_comparison(app)

    report = await sync(app, home)

    assert report.held == []
    assert (await rows(app))[key(1)].depends_on == ["gh:other/lib#3"]
    assert NEEDS_HUMAN not in github.issues[1].labels


async def test_one_statement_lists_any_number_of_issues_once_each(app: FastAPI) -> None:
    numbers = range(1, listing.CHUNK + 2)
    await add(app, *numbers)
    await add(app, *numbers)

    async with app.state.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(TaskToRead)) == len(numbers)
