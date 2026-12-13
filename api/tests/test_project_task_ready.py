"""Mark ready and Release on a task (`fact.api.routers.project_task_ready`)."""

# ruff: noqa: F811 - fixtures imported from project_tasks_env by name
from fact.api.mirror.compute import load
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import MirrorGitHub
from project_tasks_env import NEEDS_HUMAN, PLANNED, READY, TASKS, _mirror, github, settings  # noqa: F401 - fixtures


async def test_mark_ready_adds_the_label_and_mirrors_it(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub
) -> None:
    response = await client.post(f"{TASKS}/gh:acme/app%234/ready")

    assert response.status_code == 200  # noqa: PLR2004
    assert READY in github.issues[4].labels
    assert PLANNED not in github.issues[4].labels  # a planned task becomes a ready one
    assert response.json()["state"] == "ready"
    assert response.json()["labels"] == [READY]
    async with app.state.sessions() as session:
        assert READY in (await load(session))["gh:acme/app#4"].labels
    assert (await client.post(f"{TASKS}/gh:acme/app%232/ready")).status_code == 409  # noqa: PLR2004 - closed


async def test_mark_ready_refuses_an_idea(client: AsyncClient, github: MirrorGitHub) -> None:
    labels = list(github.issues[12].labels)

    response = await client.post(f"{TASKS}/gh:acme/app%2312/ready")

    assert response.status_code == 409  # noqa: PLR2004
    assert github.issues[12].labels == labels


async def test_release_removes_the_hold_and_resolves_its_notification(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub
) -> None:
    await _mirror(app, github)  # #5 is first seen held: it gets its run-less `task_held`
    held = {"notification_type": "task_held", "resolved": "false"}
    assert [n["task_key"] for n in (await client.get("/api/v1/notifications", params=held)).json()["items"]] == [
        "gh:acme/app#5"
    ]

    response = await client.post(f"{TASKS}/gh:acme/app%235/release")

    assert response.status_code == 200  # noqa: PLR2004
    assert NEEDS_HUMAN not in github.issues[5].labels
    assert response.json()["state"] == "ready"
    assert (await client.get("/api/v1/notifications", params=held)).json()["items"] == []
    assert (await client.post(f"{TASKS}/gh:acme/app%232/release")).status_code == 409  # noqa: PLR2004 - closed
