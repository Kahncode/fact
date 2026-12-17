"""Deleting a project: everything fact holds of it goes at once, other projects keep theirs, open runs refuse it."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from http import HTTPStatus

import pytest
from fact.api.events import Topic
from fact.api.project_delete import delete_schedules
from fact.core.access_models import User
from fact.core.artifacts import STEP_LOGS, run_prefix
from fact.core.audit_models import AuditEntry
from fact.core.benchmarks import BenchmarkFill, BenchmarkPoint, BenchmarkRun, BenchmarkState, BenchmarkTask
from fact.core.conversation_models import PendingInstruction, TaskMessage
from fact.core.enums import RunStatus
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.models import Notification, Project, Repository, Run, RunOutputRow, Step
from fact.core.score_models import RunScore
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask, TaskCursor
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import func, select
from structlog.testing import capture_logs

GONE, KEPT = "remote", "fact"  # the two projects the test fact.yaml lists


async def _delete(client: AsyncClient, project: str, name: str | None = None) -> Response:
    return await client.request("DELETE", f"/api/v1/projects/{project}", json={"name": name or project})


async def _seed(app: FastAPI, project: str, status: RunStatus = RunStatus.FINISHED) -> str:
    """
    Give `project` a run with its rows, a mirrored task, its cursor, an audit row and instructions.

    Its run has a step, an output, a score, a message and two notifications; one instruction it took, one is pending.
    A benchmark task, a point the run is of, a fill and the project's benchmark state.
    """
    async with app.state.sessions() as session:
        project_id = await session.scalar(select(Project.id).where(Project.name == project))
        key = f"gh:acme/{project}#1"
        run = Run(workflow_id=f"wf-{project}", project_id=project_id, task_key=key, workflow_type="std", status=status)
        user = User(supabase_id=f"u-{project}", created_at=datetime.now(UTC))
        point = BenchmarkPoint(project_id=project_id, task_key=key, config_version="c", fact_version="f")
        session.add_all([run, user, point])
        await session.flush()
        session.add_all(
            [
                BenchmarkRun(run_id=run.id, point_id=point.id),
                BenchmarkTask(project_id=project_id, task_key=f"fact:{project}/bench-1"),
                BenchmarkFill(project_id=project_id),
                BenchmarkState(project_id=project_id),
            ]
        )
        session.add_all(
            [
                Step(run_id=run.id, stage_id="implement", executor="agent"),
                RunOutputRow(run_id=run.id, key="change_set", output_type="change_set"),
                RunScore(run_id=run.id, name="quality", value=0.8, scorer="judge", scoring_run_id=run.id),
                TaskMessage(
                    project_id=project_id,
                    task_key=key,
                    run_id=run.id,
                    key="m1",
                    author_type="person",
                    author="ada",
                    source="session",
                    body="hello",
                    at=datetime.now(UTC),
                ),
                Notification(
                    run_id=run.id, project_id=project_id, notification_type="run_failed", title="t", dedupe_key=run.id
                ),
                Notification(
                    project_id=project_id, notification_type="task_held", title="t", dedupe_key=f"{project}:held"
                ),
                MirroredTask(key=key, project=project, repo=f"acme/{project}", labels=["fact:ready"]),
                TaskCursor(repo=f"acme/{project}", budgets={}),
                AuditEntry(actor=user.id, project_id=project_id, action="run.stop", subject=run.id),
                *(
                    PendingInstruction(project_id=project_id, task_key=key, author="ada", body="b", at=at, run_id=by)
                    for at, by in ((datetime.now(UTC), run.id), (datetime.now(UTC), None))
                ),
            ]
        )
        await session.commit()
        return run.id


def _files(settings: Settings, run_id: str) -> list[bool]:
    return [(settings.artifacts_dir / run_prefix(run_id)).exists(), (settings.data_dir / STEP_LOGS / run_id).exists()]


async def _counts(app: FastAPI, project: str) -> dict[str, int]:
    async with app.state.sessions() as session:
        project_id = await session.scalar(select(Project.id).where(Project.name == project))
        runs = select(Run.id).where(Run.project_id == project_id)
        queries = {
            "projects": select(func.count()).where(Project.name == project),
            "repositories": select(func.count()).where(Repository.project_id == project_id),
            "runs": select(func.count()).select_from(Run).where(Run.project_id == project_id),
            "steps": select(func.count()).where(Step.run_id.in_(runs)),
            "outputs": select(func.count()).where(RunOutputRow.run_id.in_(runs)),
            "scores": select(func.count()).where(RunScore.run_id.in_(runs)),
            "messages": select(func.count()).where(TaskMessage.run_id.in_(runs)),
            "notifications": select(func.count()).where(Notification.project_id == project_id),
            "tasks": select(func.count()).where(MirroredTask.project == project),
            "cursors": select(func.count()).where(TaskCursor.repo == f"acme/{project}"),
            "audit": select(func.count()).where(AuditEntry.project_id == project_id),
            "instructions": select(func.count()).where(PendingInstruction.project_id == project_id),
            "benchmark_runs": select(func.count()).where(BenchmarkRun.run_id.in_(runs)),
            **{
                model.__tablename__: select(func.count()).select_from(model).where(model.project_id == project_id)
                for model in (BenchmarkPoint, BenchmarkFill, BenchmarkState, BenchmarkTask)
            },
        }
        return {name: int(await session.scalar(query) or 0) for name, query in queries.items()}


async def test_a_delete_removes_the_projects_rows_and_files_and_no_others(
    app: FastAPI, client: AsyncClient, settings: Settings
) -> None:
    gone, kept = await _seed(app, GONE), await _seed(app, KEPT)
    for run_id in (gone, kept):
        app.state.artifacts.put_bytes(f"{run_prefix(run_id)}/implement/1/output.log", b"x")
        (settings.data_dir / STEP_LOGS / run_id / "implement").mkdir(parents=True)
    before = await _counts(app, KEPT)
    project_id = (await client.get(f"/api/v1/projects/{GONE}")).json()["id"]
    hints = app.state.broker.subscribe([Topic.parse(f"project:{GONE}")])

    with capture_logs() as logs:
        answer = await _delete(client, GONE)

    assert answer.status_code == HTTPStatus.NO_CONTENT, answer.text
    assert await _counts(app, GONE) == dict.fromkeys(before, 0)
    assert await _counts(app, KEPT) == before
    assert (_files(settings, gone), _files(settings, kept)) == ([False, False], [True, True])
    published = set()
    while not hints.queue.empty():
        if (hint := hints.queue.get_nowait()) is not None:
            published.add((hint.type, hint.id))
    assert {("project", str(project_id)), ("run", gone)} <= published
    assert any(e["event"] == "project_delete_schedules_failed" for e in logs)  # no Temporal: logged, not failed
    assert (await client.get(f"/api/v1/projects/{GONE}")).status_code == HTTPStatus.NOT_FOUND


async def test_a_delete_is_refused_for_a_wrong_name_an_unknown_project_an_open_run_and_factory(
    app: FastAPI, client: AsyncClient
) -> None:
    await _seed(app, GONE, RunStatus.WAITING)  # the API's start registered `_factory`

    assert (await _delete(client, GONE, "remot")).status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert (await _delete(client, "nope")).status_code == HTTPStatus.NOT_FOUND
    assert (await client.get(f"/api/v1/projects/{GONE}")).json()["open_runs"] == 1
    assert (await _delete(client, GONE)).status_code == HTTPStatus.CONFLICT
    assert (await _delete(client, FACTORY_PROJECT)).status_code == HTTPStatus.CONFLICT
    assert (await _counts(app, GONE))["runs"] == 1


@dataclass
class _Handle:
    schedule_id: str
    deleted: list[str]

    async def delete(self) -> None:
        self.deleted.append(self.schedule_id)


@dataclass
class _Listed:
    id: str


@dataclass
class _Schedules:
    """A Temporal client with Schedules: lists them, deletes one through its handle."""

    ids: list[str]
    deleted: list[str] = field(default_factory=list)

    async def list_schedules(self) -> object:
        async def listed() -> object:
            for schedule_id in self.ids:
                yield _Listed(schedule_id)

        return listed()

    def get_schedule_handle(self, schedule_id: str) -> _Handle:
        return _Handle(schedule_id, self.deleted)


@dataclass
class _Connection:
    temporal: _Schedules
    address: str = "fake"

    async def client(self, namespace: str | None = None) -> _Schedules:  # noqa: ARG002 - every namespace alike
        return self.temporal


@pytest.mark.usefixtures("client")
async def test_its_schedules_are_deleted_and_one_another_project_asks_for_is_kept(app: FastAPI) -> None:
    async with app.state.sessions() as session:  # project `remote-x`'s `nightly` has the id `remote` + `x-nightly` has
        session.add(MirroredTask(key="fact:remote-x/nightly", project="remote-x", cron="0 3 * * *", labels=[]))
        await session.commit()
    ids = ["fact-schedule-remote-weekly", "fact-schedule-remote-x-nightly", "fact-schedule-fact-weekly"]
    temporal = _Schedules(ids)

    deleted = await delete_schedules(_Connection(temporal), app.state.sessions, GONE)  # type: ignore[arg-type]

    assert deleted == temporal.deleted == ["fact-schedule-remote-weekly"]
