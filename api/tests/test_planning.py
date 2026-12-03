"""
New task, Plan and a session task's life: a commit closes it, a draft keeps it open, Resume planning and Discard.

Project `acme` names `plan` as its planning workflow; its pool `local` takes one run at a time. Temporal is a fake that
records each start and each cancel, and GitHub one that lists the work branch's open PRs and deletes it.
"""

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path

import httpx
import pytest
from fact.api.app import create_app
from fact.api.mirror import store
from fact.api.mirror.compute import is_ready
from fact.core.conversation_models import TaskMessage
from fact.core.enums import NotificationType
from fact.core.github import Installation, InstallationToken, github_client
from fact.core.github import app as github_app
from fact.core.models import Notification, Run, RunOutputRow
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.types import RunInput, SavedSession
from fastapi import FastAPI
from httpx import AsyncClient, Response
from run_start_env import Connection, finish, start, write_config
from sqlalchemy import select
from task_repo import NEXT, PROJECT, PROJECT_YAML, TASK_REPO, write
from temporalio.service import RPCError, RPCStatusCode

ISSUE = f"gh:{TASK_REPO}#{NEXT}"
MESSAGE = "Let people export their runs as CSV.\n\nOne file per project, from the Runs page."
PROPOSAL = {"create": [{"ref": "export", "title": "Export runs as CSV"}]}


class FakeTemporal:
    """Accept every start (or raise `refuse` while it is set), recording its workflow type and input, and every cancel."""

    def __init__(self) -> None:
        self.started: list[tuple[str, RunInput]] = []
        self.cancelled: list[tuple[str, str]] = []
        self.refuse: Exception | None = None

    async def start_workflow(self, wf_type: str, arg: RunInput, *, id: str, task_queue: str) -> None:  # noqa: A002
        del id, task_queue
        if self.refuse is not None:
            raise self.refuse
        self.started.append((wf_type, arg))

    def get_workflow_handle(self, workflow_id: str) -> FakeTemporal.Handle:
        return FakeTemporal.Handle(self, workflow_id)

    class Handle:
        """A workflow handle that records its cancel."""

        def __init__(self, fake: FakeTemporal, workflow_id: str) -> None:
            self.fake, self.workflow_id = fake, workflow_id

        async def cancel(self, *, reason: str) -> None:
            self.fake.cancelled.append((self.workflow_id, reason))


class FakeGitHub:
    """The App: answers `open_prs` for any PR list, records each branch deleted (404 for a branch in `missing`)."""

    def __init__(self) -> None:
        self.open_prs: list[dict] = []
        self.deleted: list[str] = []
        self.missing: set[str] = set()

    async def installation_token(self, repo: str) -> InstallationToken:
        del repo
        return InstallationToken("ghs_fake", datetime.now(UTC) + timedelta(hours=1), Installation(7, "acme"))

    def api_client(self, token: str) -> httpx.AsyncClient:
        return github_client(token, api_url="https://api.github.test", transport=httpx.MockTransport(self._answer))

    def _answer(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=self.open_prs)
        repo = request.url.path.removeprefix("/repos/").split("/git/")[0]
        if repo in self.missing:
            return httpx.Response(404, json={"message": "Reference does not exist"})
        self.deleted.append(request.url.path)
        return httpx.Response(204)


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    planner = PROJECT_YAML.replace("  default: standard\n", "  default: standard\n  plan: plan\n")
    write(checkout, {".fact/project.yaml": planner})
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, checkout)))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
def temporal() -> FakeTemporal:
    return FakeTemporal()


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    fake = FakeGitHub()
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: fake)
    return fake


@pytest.fixture
async def app(settings: Settings, temporal: FakeTemporal) -> AsyncIterator[FastAPI]:
    application = create_app(settings)
    async with application.router.lifespan_context(application):
        application.state.temporal = Connection(temporal)  # type: ignore[arg-type]
        yield application


async def _new_task(client: AsyncClient, message: str = MESSAGE) -> dict:
    response = await client.post(f"/api/v1/projects/{PROJECT}/planning-sessions", json={"message": message})
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()


async def _plan(client: AsyncClient, key: str) -> Response:
    return await client.post(f"/api/v1/projects/{PROJECT}/tasks/{key.replace('#', '%23')}/plan")


async def _discard(client: AsyncClient, key: str) -> Response:
    return await client.post(f"/api/v1/projects/{PROJECT}/tasks/{key.replace('#', '%23')}/draft/discard")


async def test_new_task_creates_a_session_task_and_starts_its_planning_run_past_the_pools_cap(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    assert (await start(client, task_key=ISSUE)).status_code == HTTPStatus.CREATED  # the pool's one slot

    new = await _new_task(client)

    assert new["key"] == f"fact:{PROJECT}/plan-1"
    assert new["run"]["workflow_type"] == "plan"
    wf_type, spec = temporal.started[-1]
    assert (wf_type, spec.task.key, spec.task.body) == ("plan", new["key"], MESSAGE)
    async with app.state.sessions() as session:
        row = await store.find(session, new["key"])
        assert row is not None
        assert (row.body, row.title, row.state) == (MESSAGE, "Let people export their runs as CSV.", "open")
        assert not is_ready(row)  # a session task never queues
        run = await session.get(Run, new["run"]["run_id"])
        assert run is not None
        assert run.trigger == "plan"
    assert (await _new_task(client))["key"] == f"fact:{PROJECT}/plan-2"
    refused = await start(client, task_key=new["key"])  # Run now: a session task runs nothing but its planning
    assert refused.status_code == HTTPStatus.CONFLICT


async def test_plan_starts_the_planning_workflow_and_is_refused_while_the_task_has_a_run(
    client: AsyncClient, temporal: FakeTemporal
) -> None:
    first = await _plan(client, ISSUE)

    assert first.status_code == HTTPStatus.CREATED, first.text
    assert temporal.started[-1][0] == "plan"
    again = await _plan(client, ISSUE)
    assert again.status_code == HTTPStatus.CONFLICT
    assert "already has an active run" in again.json()["detail"]


async def _output(app: FastAPI, run_id: str, key: str, data: dict) -> None:
    async with app.state.sessions() as session:
        session.add(RunOutputRow(run_id=run_id, key=key, output_type=key, data=data))
        await session.commit()


async def _row(app: FastAPI, key: str) -> tuple[str, str | None, str | None]:
    async with app.state.sessions() as session:
        row = await store.find(session, key)
        assert row is not None
        return row.state, row.close_reason, row.body


async def test_a_stopped_session_keeps_its_draft_and_resume_planning_restores_its_agent_session(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    stopped = await _new_task(client)
    run_id = stopped["run"]["run_id"]
    saved = {"run_id": run_id, "stage_id": "plan", "session_id": "s-1"}
    await _output(app, run_id, "proposal", PROPOSAL)
    await _output(app, run_id, "session", saved)
    async with app.state.sessions() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        session.add(  # the idle stop's `draft_saved`
            Notification(
                project_id=run.project_id,
                run_id=run_id,
                notification_type=NotificationType.DRAFT_SAVED,
                severity="info",
                title="Draft plan saved",
                dedupe_key=f"{run_id}:draft_saved",
            )
        )
        await session.commit()
    await finish(client, run_id, "stopped")
    assert (await _row(app, stopped["key"]))[:2] == ("open", None)  # it holds a draft
    listed = (await client.get(f"/api/v1/projects/{PROJECT}/tasks")).json()
    assert stopped["key"] in [t["key"] for t in listed]

    resumed = await _plan(client, stopped["key"])  # Resume planning

    assert resumed.status_code == HTTPStatus.CREATED, resumed.text
    assert resumed.json()["key"] == stopped["key"]
    spec = temporal.started[-1][1]
    assert (spec.task.key, spec.proposal) == (stopped["key"], PROPOSAL)
    assert spec.resumed_session == SavedSession.model_validate(saved)
    async with app.state.sessions() as session:
        notification = await session.scalar(select(Notification).where(Notification.run_id == run_id))
        assert notification is not None
        assert notification.resolved_at is not None  # resumed: the draft no longer waits


async def test_continue_on_a_committed_session_starts_a_new_one_with_its_conversation_and_keys(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    committed = await _new_task(client)
    run_id = committed["run"]["run_id"]
    await _output(app, run_id, "proposal", PROPOSAL)
    await _output(app, run_id, "tasks", {"created": {"export": f"gh:{TASK_REPO}#40"}, "edited": []})
    async with app.state.sessions() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        message = {"project_id": run.project_id, "task_key": run.task_key, "run_id": run_id, "source": "session"}
        at = datetime.now(UTC)
        session.add(
            TaskMessage(key="m1", author_type="agent", author="Plan", body="One task: export.", at=at, **message)
        )
        await session.commit()
    await finish(client, run_id, "succeeded")
    before = await _row(app, committed["key"])

    followed = await _plan(client, committed["key"])

    assert followed.status_code == HTTPStatus.CREATED, followed.text
    key = followed.json()["key"]
    assert key == f"fact:{PROJECT}/plan-2"
    assert await _row(app, committed["key"]) == before == ("closed", "completed", MESSAGE)  # left as it was
    state, _, body = await _row(app, key)
    assert state == "open"
    assert body is not None
    assert all(part in body for part in (committed["key"], f"gh:{TASK_REPO}#40", MESSAGE, "One task: export."))
    spec = temporal.started[-1][1]
    assert (spec.task.key, spec.proposal) == (key, None)  # a committed proposal is not carried over


async def test_a_closed_session_task_is_listed_only_by_the_closed_status(
    client: AsyncClient, github: FakeGitHub
) -> None:
    del github
    ended = await _new_task(client)
    await finish(client, ended["run"]["run_id"], "stopped")
    assert (await _discard(client, ended["key"])).status_code == HTTPStatus.OK
    tasks = f"/api/v1/projects/{PROJECT}/tasks"

    closed = (await client.get(tasks, params={"scope": "closed"})).json()
    by_status = (await client.get(tasks, params={"scope": "closed", "state": "closed"})).json()

    assert ended["key"] not in [t["key"] for t in closed]
    assert ended["key"] in [t["key"] for t in by_status]


@pytest.mark.parametrize(
    "error",
    [RPCError("down", RPCStatusCode.UNAVAILABLE, b""), RuntimeError("boom")],
    ids=["temporal-refuses", "unexpected"],
)
async def test_a_failed_start_leaves_nothing_new(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, github: FakeGitHub, error: Exception
) -> None:
    del github
    dropped = await _new_task(client)
    await finish(client, dropped["run"]["run_id"], "stopped")
    assert (await _discard(client, dropped["key"])).status_code == HTTPStatus.OK
    temporal.refuse = error

    failed_new = await client.post(f"/api/v1/projects/{PROJECT}/planning-sessions", json={"message": MESSAGE})
    failed_continue = await _plan(client, dropped["key"])

    assert failed_new.status_code >= HTTPStatus.INTERNAL_SERVER_ERROR
    assert failed_continue.status_code >= HTTPStatus.INTERNAL_SERVER_ERROR
    async with app.state.sessions() as session:
        failed = await store.find(session, f"fact:{PROJECT}/plan-2")  # its failed start's run is kept, so is the row
        assert failed is not None
        assert (failed.state, failed.close_reason) == ("closed", "dropped")
        row = await store.find(session, dropped["key"])
        assert row is not None
        assert (row.state, row.close_reason) == ("closed", "dropped")  # closed again with its old reason
    temporal.refuse = None
    assert (await _new_task(client))["key"] == f"fact:{PROJECT}/plan-3"  # plan-2's failed run keeps its number


async def test_discard_cancels_the_open_run_deletes_the_work_branch_and_plan_starts_afresh(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, github: FakeGitHub
) -> None:
    draft = await _new_task(client)
    run_id = draft["run"]["run_id"]
    await _output(app, run_id, "proposal", PROPOSAL)
    github.missing.add("acme/app")  # pushed only where a checkpoint wrote: elsewhere the branch is not there

    discarded = await _discard(client, draft["key"])

    assert discarded.status_code == HTTPStatus.OK, discarded.text
    assert discarded.json()["cancelled"] is True
    assert temporal.cancelled == [(draft["run"]["workflow_id"], "discarded")]
    assert github.deleted == [f"/repos/acme/home/git/refs/heads/fact/fact-{PROJECT}-plan-1"]
    assert (await _row(app, draft["key"]))[:2] == ("closed", "dropped")
    await finish(client, run_id, "stopped")  # the cancelled run records its end
    again = await _discard(client, draft["key"])
    assert again.status_code == HTTPStatus.CONFLICT  # discarded already
    afresh = await _plan(client, draft["key"])  # Plan on it: no proposal, no session, no handoff
    assert afresh.status_code == HTTPStatus.CREATED, afresh.text
    spec = temporal.started[-1][1]
    assert (spec.proposal, spec.resumed_session, spec.handoff_ref) == (None, None, None)


async def test_discard_is_refused_without_a_draft_and_while_the_work_branch_has_an_open_pr(
    app: FastAPI, client: AsyncClient, github: FakeGitHub
) -> None:
    assert (await _discard(client, ISSUE)).status_code == HTTPStatus.CONFLICT  # no run at all
    committed = await _new_task(client)
    await finish(client, committed["run"]["run_id"], "succeeded")
    assert (await _discard(client, committed["key"])).status_code == HTTPStatus.CONFLICT  # it committed
    stopped = await _new_task(client)
    await finish(client, stopped["run"]["run_id"], "stopped")
    github.open_prs = [{"html_url": "https://github.com/acme/home/pull/3"}]

    refused = await _discard(client, stopped["key"])

    assert refused.status_code == HTTPStatus.CONFLICT
    assert "pull/3" in refused.json()["detail"]
    assert github.deleted == []
    assert (await _row(app, stopped["key"]))[:2] == ("open", None)
