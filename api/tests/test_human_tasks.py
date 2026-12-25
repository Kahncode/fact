"""Human tasks (`docs/spec/planning.md`, Human tasks): never ready, held only once due, closed by Done or Drop."""

from http import HTTPStatus
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import MirrorGitHub
from mirror_rows import changed_since
from project_tasks_env import NEEDS_HUMAN, PLANNED, READY, TASKS, _mirror, settings  # noqa: F401 - fixtures

HUMAN = "type:human"
HELD = {"notification_type": "task_held", "resolved": "false"}


@pytest.fixture
def github() -> MirrorGitHub:
    github = MirrorGitHub()
    github.add(20, PLANNED)  # open: the human task it blocks waits
    github.add(21, HUMAN, NEEDS_HUMAN, READY, blocked_by=[20])  # `fact:ready` changes nothing
    github.add(22, PLANNED, state="closed", reason="not_planned", closed=1)
    github.add(23, HUMAN, NEEDS_HUMAN, blocked_by=[22])  # due: its blocker closed without completing
    github.add(24, READY, blocked_by=[25])  # waits on the human task
    github.add(25, HUMAN, NEEDS_HUMAN)  # due
    github.add(26, PLANNED)  # a parent not ready
    github.add(27, HUMAN, NEEDS_HUMAN, parent=26)
    return github


async def _tasks(client: AsyncClient) -> dict[str, dict[str, Any]]:
    return {t["key"]: t for t in (await client.get(TASKS)).json()["tasks"]}


async def _held(client: AsyncClient) -> dict[str, dict[str, Any]]:
    items = (await client.get("/api/v1/notifications", params=HELD)).json()["items"]
    return {n["task_key"]: n for n in items}


async def test_a_human_task_waits_planned_then_is_held_once_due(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub
) -> None:
    await _mirror(app, github)

    tasks, held = await _tasks(client), await _held(client)
    assert (tasks["gh:acme/app#21"]["state"], tasks["gh:acme/app#21"]["blocked_by"]) == ("planned", ["gh:acme/app#20"])
    assert tasks["gh:acme/app#21"]["queue"] == "not_ready"  # never offered, `fact:ready` or not
    assert (tasks["gh:acme/app#27"]["state"], tasks["gh:acme/app#27"]["gated_by"]) == ("planned", "gh:acme/app#26")
    assert tasks["gh:acme/app#25"]["state"] == "needs_human"
    assert set(held) == {"gh:acme/app#23", "gh:acme/app#25"}
    assert "gh:acme/app#22" in held["gh:acme/app#23"]["body"]  # says its blocker closed without being done

    github.issues[20].state, github.issues[20].reason, github.issues[20].updated = "closed", "completed", 500
    await changed_since(app)
    await _mirror(app, github)
    await _mirror(app, github)  # a second pass adds no second one

    items = (await client.get("/api/v1/notifications", params=HELD)).json()["items"]
    assert [n["task_key"] for n in items].count("gh:acme/app#21") == 1
    assert (await _tasks(client))["gh:acme/app#21"]["state"] == "needs_human"


async def test_done_closes_a_human_task_and_frees_what_it_blocked(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub
) -> None:
    await _mirror(app, github)
    assert (await _tasks(client))["gh:acme/app#24"]["queue"] == "held"

    refused = await client.post(f"{TASKS}/gh:acme/app%2325/release", json={"instructions": "Go"})
    response = await client.post(f"{TASKS}/gh:acme/app%2325/release")

    assert refused.status_code == HTTPStatus.UNPROCESSABLE_ENTITY  # no run follows: no instructions
    assert response.status_code == HTTPStatus.OK, response.text
    assert (github.issues[25].state, github.issues[25].reason) == ("closed", "completed")
    assert "gh:acme/app#25" not in await _held(client)
    assert (await _tasks(client))["gh:acme/app#24"]["queue"] == "next"
    assert (await client.get("/api/v1/runs")).json() == []  # no run of it started


async def test_a_human_task_is_never_marked_ready(client: AsyncClient, github: MirrorGitHub) -> None:
    ready = await client.post(f"{TASKS}/gh:acme/app%2325/ready")
    patched = await client.patch(f"{TASKS}/gh:acme/app%2325/labels", json={"ready": True})

    assert (ready.status_code, patched.status_code) == (HTTPStatus.CONFLICT, HTTPStatus.CONFLICT)
    assert github.issues[25].labels == [HUMAN, NEEDS_HUMAN]


async def test_drop_closes_a_held_human_task_as_not_planned(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub
) -> None:
    await _mirror(app, github)

    response = await client.post(f"{TASKS}/gh:acme/app%2325/drop")

    assert response.status_code == HTTPStatus.OK, response.text
    assert (github.issues[25].state, github.issues[25].reason) == ("closed", "not_planned")
