"""`GET /api/v1/search`: the header's search box finds projects, open tasks and runs."""

from datetime import UTC, datetime
from http import HTTPStatus
from typing import Any

from fact.core.models import Run
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from httpx import AsyncClient


async def _run(client: AsyncClient, task_key: str, project: str = "fact") -> str:
    fields = {"workflow_id": f"wf-{task_key}", "project": project, "task_key": task_key, "workflow_type": "task"}
    response = await client.post("/api/v1/run-records", json=fields)
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()["id"]


async def _search(client: AsyncClient, q: str) -> dict[str, Any]:
    response = await client.get("/api/v1/search", params={"q": q})
    assert response.status_code == HTTPStatus.OK, response.text
    return response.json()


async def _mirror(app: FastAPI, *tasks: MirroredTask) -> None:
    """Write the rows, each issue's text trusted (maintainers wrote it) unless the row says otherwise."""
    for task in tasks:
        task.trust = task.trust or "trusted"
    async with app.state.sessions() as session:
        session.add_all(tasks)
        await session.commit()


async def test_ranks_number_and_key_first_then_title_prefix_then_open_before_closed(
    client: AsyncClient, app: FastAPI
) -> None:
    def day(n: int) -> datetime:
        return datetime(2026, 11, n, tzinfo=UTC)

    await _mirror(
        app,
        MirroredTask(key="gh:acme/app#12", project="fact", title="Search box", state="open", labels=["fact:ready"]),
        MirroredTask(key="gh:acme/app#120", project="fact", title="Box search", state="open", updated_at=day(3)),
        MirroredTask(key="gh:acme/app#121", project="fact", title="Search the box", state="closed", updated_at=day(9)),
        MirroredTask(key="gh:acme/app#122", project="fact", title="Old box search", state="open", updated_at=day(1)),
        MirroredTask(key="gh:other/lib#12", project="remote", title="Elsewhere", state="closed"),
        MirroredTask(key="gh:acme/app#123", minimal=True, state="open"),
        MirroredTask(
            key="gh:acme/app#124",
            project="fact",
            title="Box search idea",
            state="open",
            labels=["fact:idea", "fact:ready"],
        ),
    )
    await _run(client, "gh:acme/app#120")

    # a number finds that issue in every project, first; the other keys holding it after
    by_number = [(t["key"], t["state"]) for t in (await _search(client, "#12"))["tasks"]]
    assert by_number[:2] == [("gh:acme/app#12", "ready"), ("gh:other/lib#12", "closed")]
    assert [t["key"] for t in (await _search(client, "12"))["tasks"]][:2] == ["gh:acme/app#12", "gh:other/lib#12"]

    # `project` keeps one project's alone
    ours = await client.get("/api/v1/search", params={"q": "12", "project": "fact"})
    assert {t["project"] for t in ours.json()["tasks"]} == {"fact"}

    # title words in any order: title prefix first, then the others open before closed, newest update first
    found = (await _search(client, "box SEARCH"))["tasks"]
    assert [(t["key"], t["state"], t["can_start"]) for t in found] == [
        ("gh:acme/app#120", "running", False),
        ("gh:acme/app#124", "idea", False),  # an idea never starts, whatever else it carries
        ("gh:acme/app#122", "planned", False),
        ("gh:acme/app#12", "ready", True),
        ("gh:acme/app#121", "closed", False),
    ]


async def test_a_sub_issue_under_a_parent_not_ready_is_blocked_as_on_the_tasks_page(
    client: AsyncClient, app: FastAPI
) -> None:
    await _mirror(
        app,
        MirroredTask(key="gh:acme/app#1", project="fact", title="Epic", state="open", labels=["fact:ready"]),
        MirroredTask(key="gh:acme/app#2", project="fact", title="Part", state="open", parent="gh:acme/app#1"),
        MirroredTask(
            key="gh:acme/app#3",
            project="fact",
            title="Leaf",
            state="open",
            labels=["fact:ready"],
            parent="gh:acme/app#2",
        ),
        MirroredTask(
            key="gh:acme/app#4",
            project="fact",
            title="Twig",
            state="open",
            labels=["fact:ready"],
            parent="gh:acme/app#1",
        ),
    )

    # #3's parent #2 lacks fact:ready, so the gate blocks it; #4's whole chain is ready
    found = {t["key"]: (t["state"], t["can_start"]) for t in (await _search(client, "#3"))["tasks"]}
    assert found["gh:acme/app#3"] == ("blocked", False)
    found = {t["key"]: (t["state"], t["can_start"]) for t in (await _search(client, "#4"))["tasks"]}
    assert found["gh:acme/app#4"] == ("ready", True)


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
