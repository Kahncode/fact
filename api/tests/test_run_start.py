"""`POST /api/v1/runs`: task read from origin, dependency refusal, workflow id numbering, and a real start."""

# ruff: noqa: F811 - fixtures imported from run_start_env by name

import json
from http import HTTPStatus

import pytest
import temporal_server
from fact.api import run_start_rows
from fact.api.run_start import FoundTask, next_run_number, run_input, safe_key, workflow_id
from fact.api.task_ref import TaskCheck
from fact.core.access_models import User
from fact.core.activity_contract import workflow_queue
from fact.core.audit_models import AuditEntry
from fact.core.enums import StartedBy
from fact.core.experiments import dump
from fact.core.hooks import HOOK_WORKFLOW, HookInput, HookOutput
from fact.core.models import Run
from fact.core.pools import RunnerPoolSettings, keyed
from fact.core.project_config import ProjectConfig
from fact.core.settings_sections import ProjectRef
from fact.core.types import RunInput, Task
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import MirrorGitHub
from routing_env import BUILD_ID
from run_start_env import Connection, FailingClient, app, settings, start, with_role  # noqa: F401 - fixtures
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from task_repo import PROJECT
from temporalio import workflow
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError, RPCStatusCode
from temporalio.worker import Worker

POOL = keyed(PROJECT, RunnerPoolSettings(name="local"))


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
            "fact": ">=0.36",
            "repositories": [{"full_name": "acme/home", "role": "backend"}],
            "step_defaults": {"agent": {"max_turns": 7}},
        }
    )
    task = TaskCheck(Task(key="gh:acme/app#1", id="1", title="t"), [])
    found = FoundTask(ProjectRef(name=PROJECT, home="acme/home"), config, task, workflow="standard")
    run = run_input(found, "run-1", POOL)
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
    response = await start(client, task_key="gh:acme/app#6", project="remote")  # GitHub serves nothing of its home
    assert response.status_code == HTTPStatus.BAD_GATEWAY
    assert "has no .fact/project.yaml" in response.json()["detail"]
    response = await start(client, task_key="gh:acme/app#6", project="broken")  # not an issue of its repository
    assert response.status_code == HTTPStatus.NOT_FOUND
    response = await client.post("/api/v1/runs", json={"task_key": "gh:acme/app#99"})
    assert response.status_code == HTTPStatus.NOT_FOUND
    assert "skipped: remote" in response.json()["detail"]


async def test_start_refused_by_temporal_keeps_the_number(app: FastAPI, client: AsyncClient) -> None:
    app.state.temporal = Connection(FailingClient(RPCError("nope", RPCStatusCode.UNAVAILABLE, b"")))
    response = await start(client, task_key="gh:acme/app#6")
    assert response.status_code == HTTPStatus.BAD_GATEWAY, response.text
    runs = (await client.get("/api/v1/runs")).json()
    assert [(r["workflow_id"], r["status"], r["outcome"]) for r in runs] == [
        ("run-gh-acme-app-6-1", "finished", "failed")
    ]


async def test_a_member_s_start_records_them_and_the_service_s_does_not(app: FastAPI, client: AsyncClient) -> None:
    app.state.temporal = Connection(FailingClient())
    async with await with_role(app, "ada", "member") as member:  # Run now is a member's (`docs/spec/access.md`)
        mine = await start(member, task_key="gh:acme/app#6")
    service = await start(client, task_key="gh:acme/app#7", override_deps=True)

    assert (mine.status_code, service.status_code) == (HTTPStatus.CREATED, HTTPStatus.CREATED), service.text
    async with app.state.sessions() as session:
        ada = await session.scalar(select(User.id).where(User.supabase_id == "ada"))
        runs = await session.execute(select(Run.id, Run.started_by_user).order_by(Run.task_key))
        assert [tuple(r) for r in runs] == [(mine.json()["run_id"], ada), (service.json()["run_id"], None)]
        entries = await session.scalars(select(AuditEntry))
        assert [(e.actor, e.via, e.action, e.subject) for e in entries] == [
            (ada, None, "run.start", mine.json()["run_id"])  # by their own role
        ]


async def test_id_taken_in_temporal_moves_to_the_next(app: FastAPI, client: AsyncClient) -> None:
    fake = FailingClient(WorkflowAlreadyStartedError("run-gh-acme-app-6-1", "standard"))
    app.state.temporal = Connection(fake)
    response = await start(client, task_key="gh:acme/app#6")
    assert response.status_code == HTTPStatus.CREATED, response.text
    assert fake.ids == ["run-gh-acme-app-6-1", "run-gh-acme-app-6-2"]
    assert response.json()["workflow_id"] == "run-gh-acme-app-6-2"


async def test_a_start_whose_every_id_is_taken_in_temporal_is_refused_and_frees_the_task(
    app: FastAPI, client: AsyncClient
) -> None:
    ids = [f"run-gh-acme-app-6-{n}" for n in (1, 2, 3)]
    fake = FailingClient(*(WorkflowAlreadyStartedError(each, "standard") for each in ids))
    app.state.temporal = Connection(fake)

    refused = await start(client, task_key="gh:acme/app#6")

    assert (refused.status_code, fake.ids) == (HTTPStatus.CONFLICT, ids), refused.text
    again = await start(client, task_key="gh:acme/app#6")  # no run is left open: the task starts again
    assert (again.status_code, again.json().get("workflow_id")) == (HTTPStatus.CREATED, "run-gh-acme-app-6-4")


async def test_a_number_another_project_s_start_takes_first_moves_to_the_next(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.state.temporal = Connection(FailingClient())
    other = {"workflow_id": "run-gh-acme-app-6-1", "project": "broken", "task_key": "gh:acme/app#6"}
    created = await client.post("/api/v1/run-records", json={**other, "workflow_type": "standard"})
    assert created.status_code == HTTPStatus.CREATED, created.text
    read: list[int] = []

    async def read_too_early(session: AsyncSession, task_key: str) -> int:
        read.append(await next_run_number(session, task_key) if read else 1)  # first as before the other's insert
        return read[-1]

    monkeypatch.setattr(run_start_rows, "next_run_number", read_too_early)
    response = await start(client, task_key="gh:acme/app#6")

    assert response.status_code == HTTPStatus.CREATED, response.text
    assert (read, response.json()["workflow_id"]) == ([1, 2], "run-gh-acme-app-6-2")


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
    assert got.declared_experiments == ["always", "rare"]  # each records an exposure once workflow code reads it
    async with app.state.sessions() as session:
        assert (await session.get(Run, started["run_id"])).experiments == always


def test_a_run_that_got_only_defaults_has_no_experiments() -> None:
    rare = {"variants": {"on": {"probability": 1e-12}}}
    config = ProjectConfig.model_validate(
        {
            "name": PROJECT,
            "fact": ">=0.36",
            "repositories": [{"full_name": "acme/home", "role": "backend"}],
            "experiments": {"rare": rare},
        }
    )
    task = TaskCheck(Task(key="gh:acme/app#1", id="1", title="t"), [])
    found = FoundTask(ProjectRef(name=PROJECT, home="acme/home"), config, task, workflow="standard")
    assert run_input(found, "r1", POOL).experiments == {}


async def test_refuses_a_human_task_even_marked_ready(client: AsyncClient, acme_github: MirrorGitHub) -> None:
    acme_github.add(8, "fact:ready", "type:human", "fact:needs-human")

    response = await start(client, task_key="gh:acme/app#8")

    assert response.status_code == HTTPStatus.CONFLICT, response.text
    assert "fact:needs-human" in acme_github.issues[8].labels  # refused before its hold is lifted
    assert (await client.get("/api/v1/runs")).json() == []
