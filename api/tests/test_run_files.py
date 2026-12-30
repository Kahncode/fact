"""The hosted factory deletes a run's files 30 days after it ended (`fact.api.sync.run_files`), against a local S3."""

from collections.abc import Collection
from datetime import UTC, datetime, timedelta
from http import HTTPStatus

import pytest
from fact.api.sync import run_files
from fact.api.sync.budget import Deadline
from fact.api.sync.daily import run_daily
from fact.api.sync.run_files import delete_old_files
from fact.core.artifacts import handoff_key, step_key
from fact.core.chat_files import chat_file_key
from fact.core.enums import RunOutcome, RunStatus, RunTrigger
from fact.core.models import Project, Run, RunOutputRow
from fact.core.s3_artifacts import S3ArtifactStore
from fact.core.settings_sections import S3Settings
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select, update

NOW = datetime(2026, 12, 25, 12, tzinfo=UTC)
TASK = "gh:acme/app#4"


@pytest.fixture
def store(app: FastAPI, local_s3: S3Settings) -> S3ArtifactStore:
    app.state.artifacts = S3ArtifactStore.from_settings(local_s3)
    return app.state.artifacts


def _log(run_id: str) -> str:
    return step_key(run_id, "implement", 1, "output.log")


async def _task(app: FastAPI, state: str = "open") -> int:
    async with app.state.sessions() as session:
        task = MirroredTask(key=TASK, state=state)
        session.add(task)
        await session.commit()
        return task.id


async def _run(
    app: FastAPI, run_id: str, days: float | None, *, task: int | None = None, trigger: RunTrigger = RunTrigger.MANUAL
) -> None:
    """Write a run that started 40 days ago and ended `days` ago (None: it still runs), with a log and a note."""
    async with app.state.sessions() as session:
        session.add(
            Run(
                id=run_id,
                workflow_id=f"wf-{run_id}",
                project_id=await session.scalar(select(Project.id).where(Project.name == "fact")),
                task_id=task,
                task_key=TASK if task else f"gh:acme/app#{run_id}",
                workflow_type="standard",
                trigger=trigger,
                status=RunStatus.RUNNING if days is None else RunStatus.FINISHED,
                outcome=None if days is None else RunOutcome.SUCCEEDED,
                created_at=NOW - timedelta(days=days or 40, hours=1),
                started_at=NOW - timedelta(days=40),
                ended_at=None if days is None else NOW - timedelta(days=days),
            )
        )
        await session.commit()
    for key in (_log(run_id), handoff_key(run_id)):
        app.state.artifacts.put_bytes(key, b"text")


def _left(app: FastAPI, run_id: str) -> tuple[bool, bool]:
    """Whether the run's log and its handoff note are still stored."""
    return app.state.artifacts.exists(_log(run_id)), app.state.artifacts.exists(handoff_key(run_id))


async def _clean(app: FastAPI) -> list[str]:
    return await delete_old_files(app.state, Deadline(60), NOW)


@pytest.mark.usefixtures("store")
async def test_only_the_files_of_runs_ended_over_30_days_ago_go_and_a_marked_run_is_left_alone(
    app: FastAPI, client: AsyncClient
) -> None:
    for run_id, days in (("old", 31), ("recent", 29), ("open", None)):
        await _run(app, run_id, days)
    before = (await client.get("/api/v1/runs/old")).json()

    assert await _clean(app) == ["old"]

    assert [_left(app, r) for r in ("old", "recent", "open")] == [(False, False), (True, True), (True, True)]
    response = await client.get("/api/v1/runs/old")
    assert response.status_code == HTTPStatus.OK
    changed = {"files_deleted_at": NOW.isoformat().replace("+00:00", "Z"), "handoff_ref": None}
    assert response.json() == before | changed
    assert await _clean(app) == []


@pytest.mark.usefixtures("store")
async def test_a_chats_files_go_with_their_run_and_its_conversation_says_so(app: FastAPI, client: AsyncClient) -> None:
    await _run(app, "old", 31)
    file = {"id": "a1", "name": "page.html", "media_type": "text/html", "size": 4}
    app.state.artifacts.put_bytes(chat_file_key("old", "a1", "page.html"), b"page")
    said = {"author_type": "agent", "author": "Plan", "source": "session", "body": "Look.", "at": NOW.isoformat()}
    url = "/api/v1/runs/old/messages/m1"
    await client.put(url, json={**said, "files": [file]})
    assert (await client.get(f"{url}/files/a1")).content == b"page"

    await _clean(app)

    assert (await client.get(f"{url}/files/a1")).status_code == HTTPStatus.NOT_FOUND
    (message,) = (await client.get("/api/v1/runs/old/conversation")).json()
    assert (message["body"], message["files_deleted"], len(message["files"])) == ("Look.", True, 1)


@pytest.mark.usefixtures("store")
async def test_a_batch_takes_the_oldest_runs_first_up_to_its_bound(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run_files, "RUNS_PER_BATCH", 2)
    for run_id, days in (("b", 32), ("c", 31), ("a", 33)):
        await _run(app, run_id, days)

    assert [await _clean(app), await _clean(app)] == [["a", "b"], ["c"]]


@pytest.mark.usefixtures("store")
async def test_the_days_work_deletes_every_batch_a_paused_projects_too(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run_files, "RUNS_PER_BATCH", 1)
    for run_id, days in (("a", 33), ("b", 32)):
        await _run(app, run_id, days)
    async with app.state.sessions() as session:
        await session.execute(update(Project).values(paused=True))
        await session.commit()

    await run_daily(app.state, NOW)

    assert [_left(app, r) for r in ("a", "b")] == [(False, False), (False, False)]


async def test_a_failed_delete_leaves_its_run_unmarked_and_the_next_ones_are_cleaned(
    app: FastAPI, store: S3ArtifactStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _run(app, "broken", 32)
    await _run(app, "fine", 31)
    delete = store.delete_prefix

    def failing(prefix: str, keep: Collection[str] = ()) -> None:
        if prefix == "runs/broken":
            raise OSError(prefix)
        delete(prefix, keep)

    monkeypatch.setattr(store, "delete_prefix", failing)
    assert await _clean(app) == ["fine"]
    monkeypatch.undo()
    assert await _clean(app) == ["broken"]


@pytest.mark.usefixtures("store")
async def test_the_note_an_open_tasks_next_run_reads_stays_until_a_later_run_ends(app: FastAPI) -> None:
    task = await _task(app)
    await _run(app, "first", 33, task=task)
    await _run(app, "second", 32, task=task)
    await _run(app, "planning", 31, task=task, trigger=RunTrigger.PLAN)

    await _clean(app)
    # a run reads the planning run's note, a planning run the note of the last run that was none
    assert [_left(app, r) for r in ("first", "second", "planning")] == [(False, False), (False, True), (False, True)]

    await _run(app, "third", 1, task=task)
    await _clean(app)
    assert [_left(app, r) for r in ("second", "planning", "third")] == [(False, False), (False, False), (True, True)]


@pytest.mark.usefixtures("store")
async def test_a_kept_note_goes_once_its_task_closes_or_its_draft_is_discarded(app: FastAPI) -> None:
    task = await _task(app)
    await _run(app, "work", 32, task=task)
    await _run(app, "draft", 31, task=task, trigger=RunTrigger.PLAN)
    await _clean(app)

    async with app.state.sessions() as session:
        session.add(RunOutputRow(run_id="draft", key="proposal", output_type="proposal", state="discarded", data={}))
        await session.commit()
    await _clean(app)
    assert [_left(app, r)[1] for r in ("work", "draft")] == [True, False]

    async with app.state.sessions() as session:
        await session.execute(update(MirroredTask).where(MirroredTask.id == task).values(state="closed"))
        await session.commit()
    await _clean(app)
    assert _left(app, "work") == (False, False)


async def test_a_factory_with_the_local_store_deletes_nothing(app: FastAPI) -> None:
    await _run(app, "old", 31)

    assert await _clean(app) == []
    assert _left(app, "old") == (True, True)
