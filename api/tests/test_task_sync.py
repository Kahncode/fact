"""The task sync job against a fake GitHub: the changes phase, the time box, the pass's actions, what it holds back."""

from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from fact.api.candidates import ready_tasks
from fact.api.mirror.issue import TRUSTED
from fact.api.sync.actions import PARENT_CLOSED
from fact.api.sync.budget import Deadline
from fact.api.sync.run import SyncReport
from fact.core.models import Project
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.task_mirror_models import MirroredTask, TaskCursor
from fastapi import FastAPI
from issues_env import PROJECT, write_issues_config
from mirror_github import START, FakeApp, MirrorGitHub
from mirror_github_home import HomeGitHub
from mirror_rows import ask_comparison, changed_since, load, to_read
from pass_env import sync_pass
from sqlalchemy import update

READY, PLANNED, NEEDS_HUMAN = "fact:ready", "fact:planned", "fact:needs-human"
LISTING = "/repos/acme/app/issues"


def key(n: int) -> str:
    return f"gh:acme/app#{n}"


@pytest.fixture
def github() -> MirrorGitHub:
    return MirrorGitHub()


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    reset_settings()
    yield Settings()
    reset_settings()


async def _sync(
    app: FastAPI, github: MirrorGitHub, *, seconds: float = 60, clock: Callable[[], float] | None = None
) -> SyncReport:
    deadline = Deadline(seconds, clock) if clock else Deadline(seconds)
    return await sync_pass(app.state.settings, app.state.sessions, FakeApp(github), deadline)


async def _rows(app: FastAPI) -> dict[str, MirroredTask]:
    async with app.state.sessions() as session:
        rows = await load(session)
        for row in rows.values():
            await session.refresh(row, ["body"])
        return rows


async def test_a_project_without_a_checkout_syncs_its_task_repository_from_its_home(app: FastAPI) -> None:
    github = HomeGitHub()
    github.add(1, READY)
    async with app.state.sessions() as session:
        await session.execute(update(Project).where(Project.name == PROJECT).values(path=None))
        await session.commit()

    await _sync(app, github)

    assert set(await _rows(app)) == {key(1)}


async def test_an_unchanged_repository_costs_one_304(app: FastAPI, github: MirrorGitHub) -> None:
    github.add(1, READY)
    github.add(2, "bug")  # no fact label: not mirrored
    await _sync(app, github)  # its first comparison
    await _sync(app, github)  # the changes since, for the ETag of this `since`
    github.requests.clear()

    await _sync(app, github)

    assert github.requests == [("GET", LISTING, 304)]
    assert set(await _rows(app)) == {key(1)}


@pytest.mark.parametrize(("reset", "read"), [(timedelta(hours=1), False), (timedelta(minutes=-1), True)])
async def test_a_repository_under_the_rate_floor_is_left_until_its_reset(
    app: FastAPI, github: MirrorGitHub, *, reset: timedelta, read: bool
) -> None:
    github.add(1, READY)
    github.remaining, github.reset = 10, reset  # under the default floor of 500
    await _sync(app, github)  # compares it, and learns its GraphQL budget
    await _sync(app, github)  # lists its changes, and learns the other
    github.add(2, READY, updated=50)
    await changed_since(app)
    await ask_comparison(app)
    github.requests.clear()

    report = await _sync(app, github)  # a new pass: the budgets come from the cursor

    assert bool(github.requests) is read
    assert (key(2) in await _rows(app)) is read
    assert report.changes[0].skipped is not read
    assert report.compared[0].skipped is not read


async def test_a_removed_fact_label_removes_the_row_at_the_next_changes_phase(
    app: FastAPI, github: MirrorGitHub
) -> None:
    github.add(1, READY)
    github.add(2, READY)
    await _sync(app, github)
    github.issues[2].labels = ["bug"]
    github.issues[2].updated = 50
    await changed_since(app)

    await _sync(app, github)

    assert set(await _rows(app)) == {key(1)}


async def test_an_idea_is_mirrored_and_a_scheduler_candidate_only_once_ready(
    app: FastAPI, github: MirrorGitHub
) -> None:
    github.add(1, READY)
    github.add(2, "fact:idea")
    github.add(3, "fact:idea", READY)  # labels edited on GitHub: ready wins

    await _sync(app, github)

    assert set(await _rows(app)) == {key(1), key(2), key(3)}
    async with app.state.sessions() as session:
        candidates = await ready_tasks(app.state.settings, session)
    assert [task.task_key for task in candidates.tasks] == [key(1), key(3)]
    assert set(github.issues[3].labels) == {"fact:idea", READY}  # the sync writes no label


async def test_a_pass_stops_at_its_time_box_and_the_next_goes_on_from_its_cursor(
    app: FastAPI, github: MirrorGitHub
) -> None:
    github.page_size = 2
    for n in range(1, 6):
        github.add(n, READY, updated=n)
    await _sync(app, github)
    for issue in github.issues.values():
        issue.title = "Changed"
    await changed_since(app)

    report = await _sync(app, github, seconds=2, clock=lambda: len(github.requests))  # two pages, then out of time

    assert not report.finished
    assert await to_read(app) == {key(n) for n in range(1, 5)}
    async with app.state.sessions() as session:
        since = (await session.get(TaskCursor, "acme/app")).since
    assert since is not None
    assert since.minute == 4  # noqa: PLR2004 - issue 4's `updated_at`

    assert (await _sync(app, github)).finished
    assert {row.title for row in (await _rows(app)).values()} == {"Changed"}
    assert await to_read(app) == set()


async def test_a_closed_task_is_read_by_no_pass_until_it_changes_and_comes_back_once_reopened(
    app: FastAPI, github: MirrorGitHub
) -> None:
    github.add(1, READY)
    github.add(2, READY)
    await _sync(app, github)
    github.issues[2].state, github.issues[2].updated = "closed", 10
    await changed_since(app)
    await _sync(app, github)
    assert (await _rows(app))[key(2)].state == "closed"
    real, asked = github.node, []
    github.node = lambda n: (asked.append(n), real(n))[1]

    await changed_since(app, START + timedelta(minutes=11))
    await ask_comparison(app)
    await _sync(app, github)

    assert asked == [1]
    github.issues[2].state, github.issues[2].updated = "open", 20  # its webhook is lost
    await _sync(app, github)
    assert (await _rows(app))[key(2)].state == "open"


async def test_an_undecided_trust_is_read_again_at_each_pass_until_it_is_decided(
    app: FastAPI, github: MirrorGitHub
) -> None:
    github.permission_status = 503
    github.add(1, READY)
    await _sync(app, github)
    assert (await _rows(app))[key(1)].trust is None

    github.permission_status = 200
    await _sync(app, github)

    assert (await _rows(app))[key(1)].trust == TRUSTED


async def test_a_finished_parent_without_a_work_type_is_closed(app: FastAPI, github: MirrorGitHub) -> None:
    github.add(1, READY, "type:epic")
    github.add(2, state="closed", reason="completed", parent=1)
    github.add(3, PLANNED)
    github.add(4, READY, "type:epic", parent=3)  # under a planned parent: stays open
    github.add(5, state="closed", reason="completed", parent=4)
    github.add(6, READY, "type:chore")  # a work type: it runs
    github.add(7, state="closed", reason="completed", parent=6)

    report = await _sync(app, github)

    assert report.closed_parents == [key(1)]
    assert github.comments == [(1, PARENT_CLOSED)]
    assert (github.issues[1].state, github.issues[1].reason) == ("closed", "completed")
    parent = (await _rows(app))[key(1)]
    assert parent.state == "closed"
    assert parent.closed_at is not None  # at once, before GitHub's version is mirrored


async def test_a_task_waiting_on_an_unsynced_repository_is_held_once(app: FastAPI, github: MirrorGitHub) -> None:
    github.add(1, READY, body="Depends on other/lib#3\n")

    report = await _sync(app, github)

    assert report.held == [key(1)]
    assert NEEDS_HUMAN in github.issues[1].labels
    assert [(n, "other/lib#3" in text) for n, text in github.comments] == [(1, True)]
    assert NEEDS_HUMAN in (await _rows(app))[key(1)].labels

    github.issues[1].labels.remove(NEEDS_HUMAN)  # a person released it
    github.issues[1].updated += 1
    await changed_since(app)
    assert (await _sync(app, github)).held == []
    assert len(github.comments) == 1


async def test_a_task_row_keeps_its_issues_body_and_a_minimal_row_none(app: FastAPI, github: MirrorGitHub) -> None:
    github.add(1, READY, body="Fix it.\r\n\r\nDepends on #2\r\n")
    github.add(2, body="Not a task.")  # referenced, unlabelled: a minimal row
    await _sync(app, github)
    rows = await _rows(app)
    assert (rows[key(1)].body, rows[key(2)].body) == ("Fix it.\n\nDepends on #2\n", None)

    github.issues[1].body = "Fix it better."
    github.issues[1].updated = 50
    await changed_since(app)

    await _sync(app, github)

    assert (await _rows(app))[key(1)].body == "Fix it better."
