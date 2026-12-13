"""`POST /api/v1/runs`: task read from origin, dependency refusal, workflow id numbering, and a real start."""

import json
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path

import pytest
import temporal_server
from fact.api.app import create_app
from fact.api.auth.session import COOKIE, Identity
from fact.api.dry_start import DryStart
from fact.api.routers.run_start import RunStart, start_task
from fact.api.run_start import FoundTask, next_run_number, run_input, safe_key, workflow_id
from fact.api.task_ref import TaskCheck
from fact.core.access_models import User
from fact.core.activity_contract import workflow_queue
from fact.core.artifacts import handoff_key
from fact.core.enums import StartedBy
from fact.core.experiments import dump
from fact.core.hooks import HOOK_WORKFLOW, HookInput, HookOutput
from fact.core.models import AuditEntry, Run
from fact.core.project_config import ProjectConfig
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.settings_sections import ProjectRef
from fact.core.types import RunInput, Task
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from routing_env import BUILD_ID
from run_start_env import Connection, FailingClient, finish, start, write_config
from sqlalchemy import select
from task_repo import PROJECT
from temporalio import workflow
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError, RPCStatusCode
from temporalio.worker import Worker


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, checkout)))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def app(settings: Settings) -> AsyncIterator[FastAPI]:
    application = create_app(settings)
    async with application.router.lifespan_context(application):
        application.state.temporal = Connection(None)
        yield application


@workflow.defn(name="standard", sandboxed=False)
class StubStandard:
    @workflow.run
    async def run(self, run_input: RunInput) -> RunInput:
        return run_input


@workflow.defn(name=HOOK_WORKFLOW, sandboxed=False)
class StubHook:
    """The project's `fact.hook`: its `route` sends every task to `standard`."""

    @workflow.run
    async def run(self, spec: HookInput) -> HookOutput:
        assert spec.hook == "route"
        return HookOutput(result=json.dumps("standard"), build_id=BUILD_ID)


def test_step_limits_come_from_the_project() -> None:
    config = ProjectConfig.model_validate(
        {
            "name": PROJECT,
            "fact": "~0.22",
            "repositories": [{"full_name": "acme/home", "role": "backend"}],
            "step_defaults": {"agent": {"max_turns": 7}},
        }
    )
    task = TaskCheck(Task(key="gh:acme/app#1", id="1", title="t"), [])
    found = FoundTask(ProjectRef(name=PROJECT, home="acme/home"), config, task, workflow="standard")
    run = run_input(found, "run-1")
    assert run.step_defaults == config.step_defaults


def test_workflow_id_safe_form() -> None:
    assert safe_key("gh:acme/app#6") == "gh-acme-app-6"
    assert safe_key("ENG/12 x") == "ENG-12-x"
    assert workflow_id("gh:acme/app#6", 3) == "run-gh-acme-app-6-3"


async def test_next_run_number_skips_used_numbers(app: FastAPI, client: AsyncClient) -> None:
    for wid in ("run-gh-acme-app-6-1", "run-gh-acme-app-6-5", "run-gh-acme-app-6-x", "run-gh-acme-app-60-9"):
        body = {"workflow_id": wid, "project": PROJECT, "task_key": "gh:acme/app#6", "workflow_type": "standard"}
        assert (await client.post("/api/v1/run-records", json=body)).status_code == HTTPStatus.CREATED
    async with app.state.sessions() as session:
        assert await next_run_number(session, "gh:acme/app#6") == 6  # noqa: PLR2004
        assert await next_run_number(session, "gh:acme/app#7") == 1


async def test_refuses_unfinished_dependencies(client: AsyncClient) -> None:
    response = await start(client, task_key="gh:acme/app#7")
    assert response.status_code == HTTPStatus.CONFLICT, response.text
    assert response.json()["detail"]["missing_deps"] == ["gh:acme/app#6"]
    assert (await client.get("/api/v1/runs")).json() == []


async def test_unknown_task_and_project(client: AsyncClient) -> None:
    response = await start(client, task_key="gh:acme/app#9")  # no such issue
    assert response.status_code == HTTPStatus.NOT_FOUND, response.text
    response = await start(client, task_key="gh:acme/app#6", project="nope")
    assert response.status_code == HTTPStatus.NOT_FOUND
    response = await start(client, task_key="gh:acme/app#6", project="remote")  # no checkout: its home, on GitHub
    assert response.status_code == HTTPStatus.BAD_GATEWAY
    assert "has no .fact/project.yaml" in response.json()["detail"]
    response = await start(client, task_key="gh:acme/app#6", project="broken")  # not an issue of its repository
    assert response.status_code == HTTPStatus.NOT_FOUND
    response = await client.post("/api/v1/runs", json={"task_key": "gh:acme/app#99"})
    assert response.status_code == HTTPStatus.NOT_FOUND
    assert "skipped: remote" in response.json()["detail"]


async def test_start_refused_by_temporal_keeps_the_number(app: FastAPI, client: AsyncClient) -> None:
    app.state.temporal = Connection(FailingClient(RPCError("nope", RPCStatusCode.UNAVAILABLE, b"")))  # type: ignore[arg-type]
    response = await start(client, task_key="gh:acme/app#6")
    assert response.status_code == HTTPStatus.BAD_GATEWAY, response.text
    runs = (await client.get("/api/v1/runs")).json()
    assert [(r["workflow_id"], r["status"], r["outcome"]) for r in runs] == [
        ("run-gh-acme-app-6-1", "finished", "failed")
    ]


async def test_a_person_s_start_records_them_and_the_service_s_does_not(app: FastAPI, client: AsyncClient) -> None:
    app.state.temporal = Connection(FailingClient())  # type: ignore[arg-type]
    async with app.state.sessions() as session, session.begin():
        ada = User(supabase_id="ada", factory_admin=True, created_at=datetime.now(UTC))
        session.add(ada)
    cookie = app.state.auth.sessions.issue(Identity(user_id=ada.id))
    headers = {"Cookie": f"{COOKIE}={cookie}", "Origin": "http://test"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=headers) as person:
        mine = await start(person, task_key="gh:acme/app#6")
    service = await start(client, task_key="gh:acme/app#7", override_deps=True)

    assert (mine.status_code, service.status_code) == (HTTPStatus.CREATED, HTTPStatus.CREATED), service.text
    async with app.state.sessions() as session:
        runs = await session.execute(select(Run.id, Run.started_by_user).order_by(Run.task_key))
        assert [tuple(r) for r in runs] == [(mine.json()["run_id"], ada.id), (service.json()["run_id"], None)]
        entries = await session.scalars(select(AuditEntry))
        assert [(e.actor, e.via, e.action, e.subject) for e in entries] == [
            (ada.id, "factory_admin", "run.start", mine.json()["run_id"])
        ]


async def test_id_taken_in_temporal_moves_to_the_next(app: FastAPI, client: AsyncClient) -> None:
    fake = FailingClient(WorkflowAlreadyStartedError("run-gh-acme-app-6-1", "standard"))
    app.state.temporal = Connection(fake)  # type: ignore[arg-type]
    response = await start(client, task_key="gh:acme/app#6")
    assert response.status_code == HTTPStatus.CREATED, response.text
    assert fake.ids == ["run-gh-acme-app-6-1", "run-gh-acme-app-6-2"]
    assert response.json()["workflow_id"] == "run-gh-acme-app-6-2"


async def test_the_next_run_gets_the_last_runs_handoff_note(app: FastAPI, client: AsyncClient) -> None:
    fake = FailingClient()
    app.state.temporal = Connection(fake)  # type: ignore[arg-type]
    first = (await start(client, task_key="gh:acme/app#6")).json()
    assert fake.inputs[0].handoff_ref is None
    update = {"status": "finished", "outcome": "needs_human", "started_at": "2026-11-01T00:00:00Z"}
    await client.patch(f"/api/v1/runs/{first['run_id']}", json=update)
    app.state.artifacts.put_bytes(handoff_key(first["run_id"]), b"## Handoff\n")

    again = await start(client, task_key="gh:acme/app#6")
    assert again.status_code == HTTPStatus.CREATED, again.text
    assert fake.inputs[1].handoff_ref == handoff_key(first["run_id"])
    assert fake.inputs[1].repos[0].branch == fake.inputs[0].repos[0].branch  # the same branch, so the same PR


async def test_a_start_without_handoff_gets_no_older_runs_note(app: FastAPI, client: AsyncClient) -> None:
    fake = FailingClient()
    app.state.temporal = Connection(fake)  # type: ignore[arg-type]
    first = (await start(client, task_key="gh:acme/app#6")).json()
    update = {"status": "finished", "outcome": "stopped", "started_at": "2026-11-01T00:00:00Z"}
    await client.patch(f"/api/v1/runs/{first['run_id']}", json=update)
    app.state.artifacts.put_bytes(handoff_key(first["run_id"]), b"## Handoff\n")
    second = (await start(client, task_key="gh:acme/app#6")).json()
    await client.patch(f"/api/v1/runs/{second['run_id']}", json=update)  # terminated: it wrote no note

    again = await start(client, task_key="gh:acme/app#6", handoff=False)
    assert again.status_code == HTTPStatus.CREATED, again.text
    assert fake.inputs[2].handoff_ref is None  # the first run's note predates the second's pushed work


async def test_temporal_down_is_503(client: AsyncClient) -> None:
    response = await start(client, task_key="gh:acme/app#6")
    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE, response.text


async def test_start_runs_the_project_workflow(app: FastAPI, client: AsyncClient) -> None:
    env_cm = await temporal_server.start_time_skipping(data_converter=pydantic_data_converter)
    async with (
        env_cm as env,
        Worker(env.client, task_queue=workflow_queue(PROJECT), workflows=[StubStandard, StubHook]),
    ):
        app.state.temporal = connection = Connection(env.client)
        first = await client.post("/api/v1/runs", json={"task_key": "gh:acme/app#6"})  # project found by key
        assert first.status_code == HTTPStatus.CREATED, first.text
        started = first.json()
        settings = app.state.settings
        app.state.settings = settings.model_copy(update={"ui": settings.ui.model_copy(update={"url": None})})
        forced = await start(client, task_key="gh:acme/app#7", override_deps=True)  # no `ui.url`: no run link
        app.state.settings = settings
        assert forced.status_code == HTTPStatus.CREATED, forced.text
        got: RunInput = await env.client.get_workflow_handle(started["workflow_id"], result_type=RunInput).result()
        unlinked = env.client.get_workflow_handle(forced.json()["workflow_id"], result_type=RunInput)
        assert (await unlinked.result()).run_url == ""

    assert started["workflow_id"] == "run-gh-acme-app-6-1"
    assert started["workflow_type"] == "standard"
    assert started["project"] == PROJECT
    assert connection.namespaces == ["fact-acme", "fact-acme"]  # each start in its project's own namespace
    assert "temporal_url" not in started
    assert got.run_id == started["run_id"]
    assert got.task.key == "gh:acme/app#6"
    assert got.complexity == "complex"
    assert got.home_repo == "acme/home"
    assert got.run_url == f"http://fact.test/projects/{PROJECT}/runs/{started['run_id']}"  # its page in fact's UI
    assert got.started_by == StartedBy.PERSON
    assert [(r.full_name, r.branch) for r in got.repos] == [("acme/home", "fact/gh-6")]
    run = (await client.get(f"/api/v1/runs/{started['run_id']}")).json()
    assert (run["status"], run["workflow_id"], run["task_key"]) == ("queued", "run-gh-acme-app-6-1", "gh:acme/app#6")
    assert run["started_by"] == "person"
    always = {"always": {"variant": "on", "payload": {"key": "value"}}}  # `rare` gave the default: absent
    assert dump(got.experiments) == always
    async with app.state.sessions() as session:
        assert (await session.get(Run, started["run_id"])).experiments == always  # type: ignore[union-attr]


def test_a_run_that_got_only_defaults_has_no_experiments() -> None:
    rare = {"variants": {"on": {"probability": 1e-12}}}
    config = ProjectConfig.model_validate(
        {
            "name": PROJECT,
            "fact": "~0.22",
            "repositories": [{"full_name": "acme/home", "role": "backend"}],
            "experiments": {"rare": rare},
        }
    )
    task = TaskCheck(Task(key="gh:acme/app#1", id="1", title="t"), [])
    found = FoundTask(ProjectRef(name=PROJECT, home="acme/home"), config, task, workflow="standard")
    assert run_input(found, "r1").experiments == {}


async def test_start_refused_while_the_task_has_an_active_run(app: FastAPI, client: AsyncClient) -> None:
    app.state.temporal = Connection(FailingClient())  # type: ignore[arg-type]
    first = (await start(client, task_key="gh:acme/app#6")).json()
    for state in ("queued", "running", "waiting"):
        await client.patch(f"/api/v1/runs/{first['run_id']}", json={"status": state})
        again = await start(client, task_key="gh:acme/app#6")
        assert again.status_code == HTTPStatus.CONFLICT, again.text
        assert first["run_id"] in again.json()["detail"]
    assert len((await client.get("/api/v1/runs")).json()) == 1


async def test_start_after_every_earlier_run_ended(app: FastAPI, client: AsyncClient) -> None:
    fake = FailingClient(RPCError("down", RPCStatusCode.UNAVAILABLE, b""))
    app.state.temporal = Connection(fake)  # type: ignore[arg-type]
    assert (await start(client, task_key="gh:acme/app#6")).status_code == HTTPStatus.BAD_GATEWAY  # failed start
    first = (await start(client, task_key="gh:acme/app#6")).json()
    await finish(client, first["run_id"], "failed")
    second = (await start(client, task_key="gh:acme/app#6")).json()
    await finish(client, second["run_id"])
    again = await start(client, task_key="gh:acme/app#6")
    assert again.status_code == HTTPStatus.CREATED, again.text
    assert again.json()["workflow_id"] == "run-gh-acme-app-6-4"


async def test_a_later_run_of_the_task_resolves_the_earlier_runs_failure_and_hold(
    app: FastAPI, client: AsyncClient
) -> None:
    app.state.temporal = Connection(FailingClient())  # type: ignore[arg-type]
    first = (await start(client, task_key="gh:acme/app#6")).json()["run_id"]
    other = (await start(client, task_key="gh:acme/app#7", override_deps=True)).json()["run_id"]
    for run_id in (first, other):
        body = {
            "run_id": run_id,
            "notification_type": "run_failed",
            "title": "failed",
            "dedupe_key": f"{run_id}:run_failed",
        }
        await client.post("/api/v1/notifications", json=body)
        await finish(client, run_id, "failed")
    held = {"run_id": first, "notification_type": "task_held", "title": "held", "dedupe_key": f"{first}:held"}
    await client.post("/api/v1/notifications", json=held)

    assert (await start(client, task_key="gh:acme/app#6")).status_code == HTTPStatus.CREATED

    inbox = (await client.get("/api/v1/notifications")).json()["items"]
    assert [n["run_id"] for n in inbox] == [other]  # another task's failure still applies


async def test_a_dry_start_leaves_the_tasks_notifications_alone(app: FastAPI, client: AsyncClient) -> None:
    fake = FailingClient()
    app.state.temporal = Connection(fake)  # type: ignore[arg-type]
    first = (await start(client, task_key="gh:acme/app#6")).json()["run_id"]
    failed = {"run_id": first, "notification_type": "run_failed", "title": "failed", "dedupe_key": f"{first}:failed"}
    await client.post("/api/v1/notifications", json=failed)
    await finish(client, first, "failed")

    async with app.state.sessions() as session:
        dry = DryStart(base_sha={"acme/app": "a" * 40, "acme/home": "b" * 40})
        started = await start_task(app.state, RunStart(task_key="gh:acme/app#6", project=PROJECT), session, dry=dry)

    assert fake.inputs[-1].dry
    async with app.state.sessions() as session:
        assert (await session.get(Run, started.run_id)).dry  # type: ignore[union-attr]
    inbox = (await client.get("/api/v1/notifications")).json()["items"]
    assert [n["run_id"] for n in inbox] == [first]  # a dry run asks no one, and answers no one either
