"""`GET /api/v1/search`: the header's search box finds projects, open tasks and runs."""

from http import HTTPStatus
from typing import Any

from fact.core.models import MirroredTask, Run
from fastapi import FastAPI
from httpx import AsyncClient


async def _run(client: AsyncClient, task_key: str, project: str = "fact") -> str:
    fields = {"workflow_id": f"wf-{task_key}", "project": project, "task_key": task_key, "workflow_type": "task"}
    response = await client.post("/api/v1/runs", json=fields)
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()["id"]


async def _search(client: AsyncClient, q: str) -> dict[str, Any]:
    response = await client.get("/api/v1/search", params={"q": q})
    assert response.status_code == HTTPStatus.OK, response.text
    return response.json()


async def _mirror(app: FastAPI, *tasks: MirroredTask) -> None:
    async with app.state.sessions() as session:
        session.add_all(tasks)
        await session.commit()


async def test_finds_open_tasks_by_key_or_title_and_says_which_can_start(client: AsyncClient, app: FastAPI) -> None:
    await _mirror(
        app,
        MirroredTask(key="gh:acme/app#12", project="fact", title="Search box", state="open", labels=["fact:ready"]),
        MirroredTask(key="gh:acme/app#120", project="fact", title="Other", state="open", labels=["fact:planned"]),
        MirroredTask(key="gh:acme/app#121", project="fact", title="Done", state="closed", labels=["fact:ready"]),
        MirroredTask(key="gh:acme/app#122", minimal=True, state="open"),
    )
    await _run(client, "gh:acme/app#120")

    by_key = (await _search(client, "GH:ACME/APP#12"))["tasks"]
    assert [(t["key"], t["can_start"]) for t in by_key] == [("gh:acme/app#12", True), ("gh:acme/app#120", False)]
    assert [t["key"] for t in (await _search(client, "search b"))["tasks"]] == ["gh:acme/app#12"]


async def test_finds_runs_by_id_task_key_or_task_title(client: AsyncClient, app: FastAPI) -> None:
    run_id = await _run(client, "task:M1-02", project="remote")
    other = await _run(client, "task:M1-03")
    async with app.state.sessions() as session:
        task = MirroredTask(key="task:M1-03", project="fact", title="Write the docs")
        session.add(task)
        await session.flush()
        (await session.get(Run, other)).task_id = task.id
        await session.commit()

    found = (await _search(client, run_id[:8]))["runs"]
    assert [(r["id"], r["project"], r["task_key"]) for r in found] == [(run_id, "remote", "task:M1-02")]
    assert [r["id"] for r in (await _search(client, "m1-02"))["runs"]] == [run_id]
    assert [r["task_title"] for r in (await _search(client, "the docs"))["runs"]] == ["Write the docs"]


async def test_finds_projects_by_name_and_nothing_without_text(client: AsyncClient) -> None:
    assert (await _search(client, "REM"))["projects"] == [{"name": "remote"}]
    assert await _search(client, "  ") == {"projects": [], "tasks": [], "runs": []}
