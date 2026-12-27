"""
Home's row of each project with a problem to fix (`GET /problems-to-fix`), and an Inbox without its project's problems.
"""

from http import HTTPStatus
from typing import Any

import pytest
from fact.api.auth import pool_tokens
from fact.api.project_problem_inbox import keep_all
from fact.core.branch_check_models import BranchChecks
from fact.core.model_columns import utcnow
from fact.core.models import Notification, Project
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

ROWS = "/api/v1/problems-to-fix"
POOL = "fact/docker"
REFUSED = {"class": "project", "home_sha": "a" * 40}
# each stored problem's key: its severity, and whether Home has a row for it
PROBLEMS = {
    "config_unreadable:fact": ("error", True),
    "version_refused:fact:abc:": ("warning", True),
    "version_refused:fact:access": ("error", True),
    "factory_held:fact": ("error", False),
    "no_runner:fact": ("error", True),
    "machine_refused:fact:m1:docker": ("error", True),
    "runner_problem:fact:m2": ("warning", False),  # another runner of its pool works
    "pool_paused:fact:fact/docker:pool_misconfigured": ("error", True),
    "pool_paused:fact:fact/docker:pool_reserve": ("warning", False),
    "pool_paused:fact:fact/docker:pool_paused": ("info", False),
    "budget_reached:fact": ("warning", False),
    "project_paused:fact": ("info", False),
    "default_branch_red:fact:acme/app": ("warning", True),
}
TYPES = {"config_unreadable": "error", "version_refused": "error", "factory_held": "error"}
TYPES |= {"machine_refused": "runner_problem"}


async def _store(app: FastAPI, *keys: str, project: str | None = "fact", **fields: Any) -> None:  # noqa: ANN401
    async with app.state.sessions() as session, session.begin():
        owner = await session.scalar(select(Project.id).where(Project.name == project))
        for key in keys:
            name = key.split(":")[0]
            refusal = REFUSED if name == "version_refused" else None
            refusal = {"class": "access"} if key.endswith(":access") else refusal
            values = {"severity": PROBLEMS.get(key, ("error",))[0], "title": key, "refusal": refusal} | fields
            notification_type = TYPES.get(name, name)
            session.add(Notification(project_id=owner, notification_type=notification_type, dedupe_key=key, **values))


async def _rows(client: AsyncClient) -> list[tuple[str, str, str, int]]:
    found = (await client.get(ROWS)).json()
    return [(row["project"], row["headline"], row["severity"], row["more"]) for row in found]


@pytest.mark.parametrize("resolved", [False, True])
async def test_no_problem_of_a_project_is_in_an_inbox_or_a_count(
    app: FastAPI, client: AsyncClient, *, resolved: bool
) -> None:
    await _store(app, *PROBLEMS, resolved_at=utcnow() if resolved else None)
    async with app.state.sessions() as session:
        ids = list(await session.scalars(select(Notification.id)))

    for inbox in ("/api/v1/notifications", "/api/v1/projects/fact/notifications"):
        assert (await client.get(inbox, params={"resolved": "all"})).json() == {"items": [], "count": 0}
        assert (await client.get(f"{inbox}/{ids[0]}")).status_code == HTTPStatus.NOT_FOUND
    assert (await client.get("/api/v1/needs-you-counts")).json() == []


@pytest.mark.parametrize(("key", "severity", "has_row"), [(key, *said) for key, said in PROBLEMS.items()])
async def test_home_has_a_row_for_what_a_person_must_fix_and_never_for_a_pause(
    app: FastAPI, client: AsyncClient, key: str, severity: str, *, has_row: bool
) -> None:
    await _store(app, key)

    assert await _rows(client) == ([("fact", key, severity, 0)] if has_row else [])


async def test_a_row_shows_the_most_severe_to_fix_and_counts_every_other_problem_once(
    app: FastAPI, client: AsyncClient
) -> None:
    await _store(app, "default_branch_red:fact:acme/app", "project_paused:fact", "factory_held:fact")
    await _store(app, "machine_refused:fact:m1:docker", "machine_refused:fact:m1:git")  # one runner's problem
    await _store(app, "factory_refused:range:x", project=None, refusal={"class": "factory", "project": "fact"})
    await _store(app, "no_runner:remote", project="remote", title="No runner")

    assert await _rows(client) == [
        ("remote", "No runner", "error", 0),  # before a runner's problem
        ("fact", "machine_refused:fact:m1:git", "error", 4),
    ]


async def test_no_runner_and_a_red_branch_are_one_row_that_counts_the_other(app: FastAPI, client: AsyncClient) -> None:
    async with app.state.sessions() as session, session.begin():
        red = {"red": True, "failed": [{"name": "check"}], "read_at": utcnow()}
        session.add(BranchChecks(full_name="kahncode/fact", branch="main", sha="a" * 40, **red))
    async with app.state.sessions() as session:
        await keep_all(app.state.settings, session)

    (row,) = [row for row in (await client.get(ROWS)).json() if row["project"] == "fact"]

    assert row["headline"].startswith("No runner connected")
    assert (row["severity"], row["more"]) == ("error", 1)


async def test_a_runners_problem_has_a_row_until_another_runner_of_its_pool_connects(
    app: FastAPI, client: AsyncClient
) -> None:
    async def runner(machine: str) -> dict[str, str]:
        async with app.state.sessions() as session:
            token = (await pool_tokens.create(session, POOL, machine)).token
        headers = {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": machine}
        body = {"machine_id": machine, "pools": [{"pool": POOL, "slots": 1, "free": 1}]}
        assert (await client.put("/api/v1/runner/heartbeat", json=body, headers=headers)).is_success
        return headers

    first = await runner("m1")
    refusal = {"class": "machine", "machine_id": "m1", "pool": POOL}
    body = {"title": "Docker", "dedupe_key": "machine_refused:runner:m1:docker", "refusal": refusal}
    assert (await client.post("/api/v1/runner/notifications", json=body, headers=first)).is_success
    ((_, headline, severity, more),) = await _rows(client)
    assert (headline.startswith("Runner `m1`: Docker is not running."), severity, more) == (True, "error", 0)

    await runner("m2")

    assert await _rows(client) == []
