"""Deleting a project: everything fact holds of it goes at once, other projects keep theirs, open runs refuse it."""

from datetime import UTC, datetime
from http import HTTPStatus

from fact.api.events import Topic
from fact.api.onboarding import register
from fact.api.pool_pauses import effective_pauses, set_pause
from fact.core.access_models import User
from fact.core.analysis_models import AnalysisRequest
from fact.core.artifacts import STEP_LOGS, run_prefix
from fact.core.attached_files import upload_key
from fact.core.audit_models import AuditEntry
from fact.core.auth_models import ApiToken, ChatWriter
from fact.core.benchmarks import BenchmarkFill, BenchmarkPoint, BenchmarkRun, BenchmarkState, BenchmarkTask
from fact.core.chat_request_models import ChatGrant, ChatRequest
from fact.core.comparisons import Comparison, ComparisonTask
from fact.core.conversation_models import ChatRead, PendingInstruction, TaskMessage
from fact.core.day_summary_models import DaySummary, ProjectDay
from fact.core.enums import RunStatus
from fact.core.models import Notification, Project, Repository, Run, RunOutputRow, Step
from fact.core.onboarding import OnboardingChoices
from fact.core.pools import RunnerPoolSettings, keyed, pool_key
from fact.core.prepared_session_models import PreparedSession
from fact.core.runner_models import PoolPause
from fact.core.scheduler_models import PoolGrant, ProjectLock, ProjectRequest
from fact.core.score_models import RunScore, ScoringRunTarget
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask, TaskCursor
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import Select, func, select

GONE, KEPT = "remote", "fact"  # the two projects of the test factory
LONGER = f"{GONE}-b"  # a name starting with the deleted one's


async def _delete(client: AsyncClient, project: str, name: str | None = None) -> Response:
    return await client.request("DELETE", f"/api/v1/projects/{project}", json={"name": name or project})


async def _seed(app: FastAPI, project: str, status: RunStatus = RunStatus.FINISHED) -> str:
    """
    Give `project` a run with its rows, a mirrored task, its cursor, an audit row and instructions.

    Its run has a step, an output, a score, a message and two notifications; one instruction it took, one is pending.
    A benchmark task, a point the run is of, a fill, a comparison and the project's benchmark state; an analysis asked for;
    a day's Insights.
    """
    async with app.state.sessions() as session:
        project_id = await session.scalar(select(Project.id).where(Project.name == project))
        key = f"gh:acme/{project}#1"
        run = Run(workflow_id=f"wf-{project}", project_id=project_id, task_key=key, workflow_type="std", status=status)
        user = User(supabase_id=f"u-{project}", created_at=datetime.now(UTC))
        point = BenchmarkPoint(project_id=project_id, task_key=key, config_version="c", fact_version="f")
        versions = {"config_version": "c", "fact_version": "f"}
        compared = Comparison(project_id=project_id, experiment="always", runs_each=1, **versions)
        session.add_all([run, user, point, compared])
        now = datetime.now(UTC)
        computed = {"project_id": project_id, "day": now.date(), "settled": True, "computed_at": now, "definitions": 1}
        await session.flush()
        session.add_all(
            [
                BenchmarkRun(run_id=run.id, point_id=point.id, comparison_id=compared.id),
                ComparisonTask(comparison_id=compared.id, task_key=key),
                BenchmarkTask(project_id=project_id, task_key=f"fact:{project}/bench-1"),
                BenchmarkFill(project_id=project_id),
                BenchmarkState(project_id=project_id),
                DaySummary(**computed, workflow_type="task", manifest_shape="", sums={}, run_values={}, moves=[]),
                ProjectDay(**computed, actions_opened=0, actions_resolved=0, actions_outstanding=0),
                AnalysisRequest(project_id=project_id, experiment="always", run_id=run.id),
                ScoringRunTarget(scoring_run_id=run.id, run_id=run.id),
            ]
        )
        session.add_all(
            [
                Step(run_id=run.id, stage_id="implement", executor="agent"),
                ChatWriter(run_id=run.id, user_id=user.id),
                ApiToken(
                    user_id=user.id,
                    run_id=run.id,
                    name="Chat",
                    token_hash=run.id,
                    write=False,
                    admin=False,
                    created_at=datetime.now(UTC),
                    expires_at=datetime.now(UTC),
                ),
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
        asks = {"project_id": project_id, "chat_run_id": run.id, "user_id": user.id}
        call = {"level": "easy", "state": "done", "route": "r", "call_hash": "h", "call": {}, "words": {}}
        at = datetime.now(UTC)
        session.add(ChatRequest(**asks, **call, run_id=run.id, about_id=project_id, starts_run=False, created_at=at))
        session.add(ChatGrant(**asks, route="r", granted_at=at))
        session.add_all(_by_name(project, user.id))
        await session.commit()
        return run.id


def _by_name(project: str, user_id: int) -> list[object]:
    """Return a row of `project` in each table that names it, its pool or its task without a foreign key."""
    pool, at = pool_key(project, "local"), datetime.now(UTC)
    return [
        PoolPause(pool=pool, paused_until=at, reason="r", set_by="fact", set_at=at),
        PoolGrant(pool=pool, granted_at=at),
        ProjectLock(project=project, holder="h", expires_at=at),
        ProjectRequest(project=project),
        PreparedSession(run_id=f"prepared-{project}", project=project, user_id=user_id, workflow="chat", created_at=at),
        ChatRead(user_id=user_id, task_key=f"gh:acme/{project}#1", read_at=at),
    ]


async def _upload(client: AsyncClient, project: str) -> str:
    """Attach a file no message sends; return its key."""
    answer = await client.post(f"/api/v1/projects/{project}/chat/files", params={"name": "a.png"}, content=b"x")
    return upload_key(answer.json()["id"], "a.png")


def _files(settings: Settings, run_id: str) -> list[bool]:
    return [(settings.artifacts_dir / run_prefix(run_id)).exists(), (settings.data_dir / STEP_LOGS / run_id).exists()]


def _name_counts(project: str) -> dict[str, Select[tuple[int]]]:
    pools = {
        model.__tablename__: select(func.count()).where(model.pool.startswith(f"{project}/", autoescape=True))
        for model in (PoolPause, PoolGrant)
    }
    named = {
        model.__tablename__: select(func.count()).select_from(model).where(model.project == project)
        for model in (ProjectLock, ProjectRequest, PreparedSession)
    }
    reads = select(func.count()).where(ChatRead.task_key == f"gh:acme/{project}#1")
    return {**pools, **named, "chat_reads": reads}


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
            "chat_writers": select(func.count()).where(ChatWriter.run_id.in_(runs)),
            "api_tokens": select(func.count()).where(ApiToken.run_id.in_(runs)),
            "scoring_run_targets": select(func.count()).where(ScoringRunTarget.run_id.in_(runs)),
            **_name_counts(project),
            **{
                model.__tablename__: select(func.count()).select_from(model).where(model.project_id == project_id)
                for model in (
                    ChatRequest,
                    ChatGrant,
                    AnalysisRequest,
                    Comparison,
                    BenchmarkPoint,
                    BenchmarkFill,
                    BenchmarkState,
                    BenchmarkTask,
                    DaySummary,
                    ProjectDay,
                )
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
    uploads = [await _upload(client, project) for project in (GONE, KEPT)]
    async with app.state.sessions() as session:  # a third project's, which no foreign key ties to a project row
        session.add_all(_by_name(LONGER, await session.scalar(select(func.min(User.id)))))
        await session.commit()
    before, longer = await _counts(app, KEPT), await _counts(app, LONGER)
    async with app.state.sessions() as session:  # an unlabelled issue, kept in the mirror for the run alone
        unlabelled = MirroredTask(key="gh:acme/lib#9", repo="acme/lib", minimal=True, labels=[])
        session.add(unlabelled)
        await session.flush()
        (await session.get_one(Run, gone)).task_id = unlabelled.id
        await session.commit()
    project_id = (await client.get(f"/api/v1/projects/{GONE}")).json()["id"]
    hints = app.state.broker.subscribe([Topic.parse(f"project:{GONE}")])

    answer = await _delete(client, GONE)

    assert answer.status_code == HTTPStatus.NO_CONTENT, answer.text
    assert await _counts(app, GONE) == dict.fromkeys(before, 0)
    assert await _counts(app, KEPT) == before
    assert await _counts(app, LONGER) == longer
    async with app.state.sessions() as session:
        assert await session.scalar(select(MirroredTask.id).where(MirroredTask.minimal.is_(True))) is None
    assert [app.state.artifacts.exists(each) for each in uploads] == [False, True]
    assert (_files(settings, gone), _files(settings, kept)) == ([False, False], [True, True])
    published = set()
    while not hints.queue.empty():
        if (hint := hints.queue.get_nowait()) is not None:
            published.add((hint.type, hint.id))
    assert {("project", str(project_id)), ("run", gone)} <= published
    assert (await client.get(f"/api/v1/projects/{GONE}")).status_code == HTTPStatus.NOT_FOUND


async def test_a_project_created_again_does_not_start_with_its_old_pools_paused(
    app: FastAPI, client: AsyncClient, settings: Settings
) -> None:
    pool = keyed(GONE, RunnerPoolSettings(name="local"))
    async with app.state.sessions() as session:
        await set_pause(session, pool.name, None, "r", "person ada", only_later=False)

    assert (await _delete(client, GONE)).status_code == HTTPStatus.NO_CONTENT
    async with app.state.sessions() as session:
        await register(session, settings, GONE, f"Kahncode/{GONE}", "main", choices=OnboardingChoices())
        await session.commit()

    assert (await client.get(f"/api/v1/projects/{GONE}")).status_code == HTTPStatus.OK
    async with app.state.sessions() as session:
        assert await effective_pauses([pool], session) == {}


async def test_a_delete_is_refused_for_a_wrong_name_an_unknown_project_and_an_open_run(
    app: FastAPI, client: AsyncClient
) -> None:
    await _seed(app, GONE, RunStatus.WAITING)

    assert (await _delete(client, GONE, "remot")).status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert (await _delete(client, "nope")).status_code == HTTPStatus.NOT_FOUND
    assert (await client.get(f"/api/v1/projects/{GONE}")).json()["open_runs"] == 1
    assert (await _delete(client, GONE)).status_code == HTTPStatus.CONFLICT
    assert (await _counts(app, GONE))["runs"] == 1
