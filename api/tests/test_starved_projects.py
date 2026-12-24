"""Which projects the list says are starved (`fact.api.starved`): nothing to start, and nothing else says why."""

from typing import Any

import pytest
from fact.core.enums import NotificationSeverity
from fact.core.model_columns import utcnow
from fact.core.models import Notification, Project
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from httpx import AsyncClient
from scheduler_env import add_run, connect_runner
from sqlalchemy import select, update

KEY = "gh:acme/app#1"
ERROR, WARNING, INFO = NotificationSeverity.ERROR, NotificationSeverity.WARNING, NotificationSeverity.INFO
ENDED = "2026-11-29T10:00:00Z"  # a finished run counts once it started or ended
DOCKER = "machine_refused:fact:m1:docker"


async def _starved(client: AsyncClient) -> bool:
    return {p["name"]: p["starved"] for p in (await client.get("/api/v1/projects")).json()}["fact"]


async def _add(app: FastAPI, *rows: object) -> None:
    async with app.state.sessions() as session:
        session.add_all(rows)
        await session.commit()


async def _problem(app: FastAPI, notification_type: str, key: str, severity: str, **fields: Any) -> None:  # noqa: ANN401
    """Add an open Inbox item of project `fact`, or of none with `project_id=None`."""
    async with app.state.sessions() as session:
        owner = await session.scalar(select(Project.id).where(Project.name == "fact"))
        values = {"project_id": owner, "title": key, "dedupe_key": key} | fields
        session.add(Notification(notification_type=notification_type, severity=severity, **values))
        await session.commit()


def _task(key: str = KEY, **fields: Any) -> MirroredTask:  # noqa: ANN401
    values = {"project": "fact", "title": key, "state": "open", "labels": ["fact:ready"], "trust": "trusted"}
    return MirroredTask(key=key, **(values | fields))


async def test_a_project_with_nothing_to_start_is_starved_until_a_run_goes(client: AsyncClient) -> None:
    assert await _starved(client)

    await add_run(client, 1, KEY, project="fact", status="running")

    assert not await _starved(client)


@pytest.mark.parametrize(
    ("notification_type", "starved"), [("gate_waiting", True), ("prs_ready", True), ("step_notice", False)]
)
async def test_only_a_run_waiting_on_a_person_leaves_its_project_starved(
    client: AsyncClient, notification_type: str, *, starved: bool
) -> None:
    await add_run(client, 1, KEY, project="fact", status="running")
    (run,) = (await client.get("/api/v1/runs")).json()
    body = {"run_id": run["id"], "notification_type": notification_type, "title": "t", "dedupe_key": "k"}
    await client.post("/api/v1/notifications", json=body)

    assert await _starved(client) is starved


@pytest.mark.parametrize("values", [{"paused": True}, {"status": "onboarding"}])
async def test_a_project_paused_or_onboarding_is_not_starved(
    app: FastAPI, client: AsyncClient, values: dict[str, object]
) -> None:
    async with app.state.sessions() as session:
        await session.execute(update(Project).where(Project.name == "fact").values(**values))
        await session.commit()

    assert not await _starved(client)


async def test_a_task_next_up_is_not_starved(app: FastAPI, client: AsyncClient) -> None:
    await _add(app, _task())

    assert not await _starved(client)


@pytest.mark.parametrize(
    "held",
    [
        {"labels": ["fact:ready", "fact:needs-human"]},
        {"waiting_on": ["gh:acme/app#2"]},
        {"gated_by": "gh:acme/app#3"},
        {"labels": ["fact:planned"]},
    ],
    ids=["needs-you", "waiting-on-other-tasks", "parent-not-ready", "not-ready"],
)
async def test_a_queue_of_held_tasks_alone_is_starved(
    app: FastAPI, client: AsyncClient, held: dict[str, object]
) -> None:
    await _add(app, _task(**held))

    assert await _starved(client)


async def test_a_task_at_the_failure_cap_is_not_next_up(app: FastAPI, client: AsyncClient) -> None:
    await _add(app, _task())
    for n in range(app.state.settings.concurrency.max_failed_runs):
        await add_run(client, n, KEY, "scheduler", project="fact", status="finished", outcome="failed", ended_at=ENDED)

    assert await _starved(client)


@pytest.mark.parametrize(
    ("notification_type", "key", "severity", "starved"),
    [
        ("no_runner", "no_runner:fact", ERROR, False),
        ("pool_paused", "pool_paused:fact:fact/docker:pool_misconfigured", ERROR, False),
        ("pool_paused", "pool_paused:fact:fact/docker:pool_reserve", WARNING, False),
        ("pool_paused", "pool_paused:fact:fact/docker:pool_paused", INFO, False),
        ("budget_reached", "budget_reached:fact", WARNING, False),
        ("project_paused", "project_paused:fact", INFO, False),
        ("error", "config_unreadable:fact", ERROR, False),
        ("error", "version_refused:fact:abc:", ERROR, False),
        ("error", "version_refused:fact:abc:", WARNING, True),
        ("default_branch_red", "default_branch_red:fact:acme/app", WARNING, True),
        ("budget_warning", "budget_warning:fact:2026-12-24", WARNING, True),
    ],
)
async def test_a_problem_that_holds_runs_says_why_and_one_that_does_not_leaves_the_project_starved(  # noqa: PLR0913, PLR0917
    app: FastAPI,
    client: AsyncClient,
    notification_type: str,
    key: str,
    severity: str,
    starved: bool,  # noqa: FBT001
) -> None:
    await _problem(app, notification_type, key, severity)

    assert await _starved(client) is starved


async def test_a_resolved_problem_holds_nothing(app: FastAPI, client: AsyncClient) -> None:
    await _problem(app, "no_runner", "no_runner:fact", ERROR, resolved_at=utcnow())

    assert await _starved(client)


@pytest.mark.parametrize(("named", "starved"), [("fact", False), ("remote", True)])
async def test_a_factory_refusal_holds_the_project_it_names(
    app: FastAPI, client: AsyncClient, named: str, *, starved: bool
) -> None:
    refusal = {"class": "factory", "project": named}
    await _problem(app, "error", "factory_refused:range:x", ERROR, project_id=None, refusal=refusal)

    assert await _starved(client) is starved


async def test_a_runners_problem_holds_runs_until_another_runner_of_the_project_works(
    app: FastAPI, client: AsyncClient
) -> None:
    await _problem(app, "runner_problem", DOCKER, WARNING)  # the severity every one is stored with
    await connect_runner(app.state, "fact/docker", machine="m1")
    await connect_runner(app.state, "remote/docker", machine="m2")
    assert not await _starved(client)

    await connect_runner(app.state, "fact/docker", machine="m2")

    assert await _starved(client)
