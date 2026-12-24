"""The task sync job against a fake GitHub: the changes phase, the hydrate phase, the time box and the pass's actions."""

from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from fact.api.candidates import ready_tasks
from fact.api.mirror.compute import load
from fact.api.sync import hydrate
from fact.api.sync.actions import PARENT_CLOSED
from fact.api.sync.budget import Deadline
from fact.api.sync.run import SyncReport, sync_pass
from fact.core.models import Project
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.settings_sections import TaskSyncSettings
from fact.core.task_mirror_models import MirroredTask, TaskCursor
from fastapi import FastAPI
from issues_env import PROJECT, write_issues_config
from mirror_github import FakeApp, MirrorGitHub
from mirror_github_home import HomeGitHub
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
    app: FastAPI,
    github: MirrorGitHub,
    *,
    max_age: float = 600,
    seconds: float = 60,
    clock: Callable[[], float] | None = None,
) -> SyncReport:
    """One pass; `max_age` 0 makes the hydrate phase re-read every row not closed."""
    settings = app.state.settings.model_copy(
        update={"task_sync": TaskSyncSettings(hydrate_max_age_seconds=max_age, crawl_pages_per_pass=0)}
    )
    deadline = Deadline(seconds, clock) if clock else Deadline(seconds)
    return await sync_pass(settings, app.state.sessions, FakeApp(github), deadline)  # type: ignore[arg-type]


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
    await _sync(app, github)  # reads it whole
    await _sync(app, github)  # the boundary issue again, for the ETag of this `since`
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
    await _sync(app, github)  # reads it, and learns both budgets
    github.add(2, READY, updated=50)
    github.requests.clear()

    report = await _sync(app, github, max_age=0)  # a new pass: the budgets come from the cursor

    assert bool(github.requests) is read
    assert (key(2) in await _rows(app)) is read
    assert report.changes[0].skipped is not read
    assert report.hydrated is not None
    assert ("acme/app" in report.hydrated.skipped) is not read


async def test_a_repository_failing_in_the_hydrate_phase_is_left_for_a_later_pass(
    app: FastAPI, github: MirrorGitHub
) -> None:
    github.add(1, READY)
    await _sync(app, github)
    real = github.handle

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/graphql":  # its token may not read it
            return httpx.Response(403, json={"message": "Resource not accessible by integration"})
        return real(request)

    github.handle = handle  # type: ignore[method-assign]

    report = await _sync(app, github, max_age=0)

    assert report.hydrated is not None
    assert report.hydrated.skipped == {"acme/app"}


async def test_a_blocked_by_link_reaches_the_mirror_in_the_hydrate_phase(app: FastAPI, github: MirrorGitHub) -> None:
    github.add(1, READY)
    github.add(2, READY)
    await _sync(app, github)
    github.issues[1].blocked_by = [2]  # GitHub does not bump `updated_at` for it

    await _sync(app, github, max_age=0)

    row = (await _rows(app))[key(1)]
    assert (row.blockers, row.waiting_on) == ([key(2)], [key(2)])


async def test_a_deleted_issue_leaves_the_mirror_in_the_hydrate_phase(app: FastAPI, github: MirrorGitHub) -> None:
    github.add(1, READY)
    github.add(2, READY)
    await _sync(app, github)
    del github.issues[2]

    await _sync(app, github, max_age=0)

    assert set(await _rows(app)) == {key(1)}


async def test_a_removed_fact_label_removes_the_row_in_the_changes_phase(app: FastAPI, github: MirrorGitHub) -> None:
    github.add(1, READY)
    github.add(2, READY)
    await _sync(app, github)
    github.issues[2].labels = ["bug"]
    github.issues[2].updated = 50
    github.requests.clear()

    await _sync(app, github)

    assert set(await _rows(app)) == {key(1)}
    assert github.paths("POST", "/graphql") == []  # the changes phase alone


async def test_an_idea_is_mirrored_and_never_a_scheduler_candidate(app: FastAPI, github: MirrorGitHub) -> None:
    github.add(1, READY)
    github.add(2, "fact:idea")
    github.add(3, "fact:idea", READY)  # still an idea, whatever else it carries

    await _sync(app, github)

    assert set(await _rows(app)) == {key(1), key(2), key(3)}
    async with app.state.sessions() as session:
        candidates = await ready_tasks(app.state.settings, session)
    assert [task.task_key for task in candidates.tasks] == [key(1)]


async def test_a_blocker_takes_the_priority_of_the_ready_task_it_blocks(app: FastAPI, github: MirrorGitHub) -> None:
    github.add(1, READY)
    github.add(2, READY, "priority:urgent", blocked_by=[1])
    github.add(3, READY, "priority:low")

    await _sync(app, github)

    rows = await _rows(app)
    assert [(rows[key(n)].priority, rows[key(n)].effective_priority) for n in (1, 2, 3)] == [
        ("medium", "urgent"),
        ("urgent", "urgent"),
        ("low", "low"),
    ]
    assert rows[key(2)].waiting_on == [key(1)]


async def test_a_pass_stops_at_its_time_box_and_the_next_goes_on_from_its_cursor(
    app: FastAPI, github: MirrorGitHub
) -> None:
    github.page_size = 2
    for n in range(1, 6):
        github.add(n, READY, updated=n)

    report = await _sync(app, github, seconds=2, clock=lambda: len(github.requests))  # two pages, then out of time

    assert not report.finished
    assert set(await _rows(app)) == {key(n) for n in range(1, 5)}
    async with app.state.sessions() as session:
        since = (await session.get(TaskCursor, "acme/app")).since
    assert since is not None
    assert since.minute == 4  # noqa: PLR2004 - issue 4's `updated_at`
    github.requests.clear()

    assert (await _sync(app, github)).finished
    first = github.requests[0]
    assert first[:2] == ("GET", LISTING)
    assert set(await _rows(app)) == {key(n) for n in range(1, 6)}


async def test_the_hydrate_phase_goes_on_from_the_oldest_rows(
    app: FastAPI, github: MirrorGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(hydrate, "BATCH", 2)
    for n in range(1, 6):
        github.add(n, READY, updated=n)
    asked: list[list[str]] = []
    real = github.node

    def node(n: int) -> dict | None:
        if not asked or len(asked[-1]) == 2:  # noqa: PLR2004 - the batch size above
            asked.append([])
        asked[-1].append(key(n))
        return real(n)

    github.node = node  # type: ignore[method-assign]

    # the listing, then two batches of relations, then out of time (the permission lookups not counted)
    reads = lambda: len([r for r in github.requests if "/collaborators/" not in r[1]])  # noqa: E731
    report = await _sync(app, github, seconds=3, clock=reads)
    assert not report.finished
    assert [k for batch in asked for k in batch] == [key(n) for n in range(1, 5)]
    asked.clear()

    await _sync(app, github)

    assert asked[0] == [key(5)]  # never read: first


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
    assert (await _rows(app))[key(1)].state == "closed"


async def test_a_task_waiting_on_an_unsynced_repository_is_held_once(app: FastAPI, github: MirrorGitHub) -> None:
    github.add(1, READY, body="Depends on other/lib#3\n")

    report = await _sync(app, github)

    assert report.held == [key(1)]
    assert NEEDS_HUMAN in github.issues[1].labels
    assert [(n, "other/lib#3" in text) for n, text in github.comments] == [(1, True)]
    assert NEEDS_HUMAN in (await _rows(app))[key(1)].labels

    github.issues[1].labels.remove(NEEDS_HUMAN)  # a person released it
    github.issues[1].updated += 1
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

    await _sync(app, github)

    assert (await _rows(app))[key(1)].body == "Fix it better."
