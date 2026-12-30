"""A task's page from the Tasks API: its runs, its body from the mirror, and who may hydrate it."""

# ruff: noqa: F811 - fixtures imported from project_tasks_env by name
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import pytest
from fact.api.mirror import store as mirror_store
from fact.api.mirror.store import find
from fact.api.planning_sessions import create_session_task
from fact.api.routers.project_tasks import VIEW_HYDRATE_AFTER
from fact.core.access_models import User
from fact.core.models import Notification, Project, Run
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from issues_env import PROJECT
from mirror_github import MirrorGitHub
from people import cookie_headers, person
from project_tasks_env import BODY, READY, T0, TASKS, _add_run, _mirror, github, settings  # noqa: F401 - fixtures
from sqlalchemy import select


async def test_task_detail_has_its_runs_and_tracker_url(app: FastAPI, client: AsyncClient) -> None:
    first = await _add_run(client, 1, "gh:acme/app#1", status="finished", outcome="failed")
    second = await _add_run(client, 2, "gh:acme/app#1")
    await _add_run(client, 3, "gh:acme/app#3")  # another task's
    async with app.state.sessions() as session:  # fixed times: the wall clock can step back between two requests
        for run_id, minute in ((first, 0), (second, 1)):
            (await session.get_one(Run, run_id)).created_at = T0 + timedelta(minutes=minute)
        await session.commit()

    async with app.state.sessions() as session:  # the gate the newest run waits at: what the task needs
        question = {"title": "Approve the plan?", "body": "Is it right?", "dedupe_key": f"{second}:gate:g-1"}
        session.add(Notification(run_id=second, notification_type="gate_waiting", **question))
        await session.commit()

    detail = (await client.get(f"{TASKS}/gh:acme/app%231")).json()

    assert [r["id"] for r in detail["runs"]] == [second, first]  # newest first
    assert detail["url"] == "https://github.test/acme/app/issues/1"
    assert (detail["state"], detail["body"], detail["acceptance_criteria"]) == ("running", BODY, ["it works"])
    assert detail["depends_on"] == ["gh:acme/app#2"]
    assert detail["queue"] == "running"  # read into the mirror on open: the list knows it now
    assert (detail["needs"]["run_id"], detail["needs"]["title"]) == (second, "Approve the plan?")
    assert (await client.get(f"{TASKS}/gh:acme/app%2399")).status_code == 404  # noqa: PLR2004


async def test_a_task_created_by_a_planning_commit_names_its_session(client: AsyncClient) -> None:
    planner = await _add_run(client, 1, "fact:issues/plan-1", trigger="plan", status="finished", outcome="succeeded")
    other = await _add_run(client, 2, "gh:acme/app#6")  # not a planning run: its `tasks` output names no session
    for run_id, created in ((planner, {"t1": "gh:acme/app#1"}), (other, {"f1": "gh:acme/app#3"})):
        tasks = {"output_type": "tasks", "data": {"created": created, "edited": ["gh:acme/app#4"]}}
        await client.put(f"/api/v1/runs/{run_id}/outputs/tasks", json=tasks)

    planned = (await client.get(f"{TASKS}/gh:acme/app%231")).json()
    edited = (await client.get(f"{TASKS}/gh:acme/app%234")).json()
    filed = (await client.get(f"{TASKS}/gh:acme/app%233")).json()

    assert planned["planned_by"] == {"run": planner, "task_key": "fact:issues/plan-1"}
    assert (edited["planned_by"], filed["planned_by"]) == (None, None)  # edited, or created by a run that is no session


async def test_a_session_task_names_who_wrote_its_body_the_chats_first_message(
    app: FastAPI, client: AsyncClient
) -> None:
    await person(app, "sb-ada", login="ada-gh")
    async with app.state.sessions() as session:
        await create_session_task(session, PROJECT, "Export the runs")
    first = await _add_run(client, 1, "fact:issues/plan-1", trigger="plan", status="finished", outcome="stopped")
    resumed = await _add_run(client, 2, "fact:issues/plan-1", trigger="plan")  # by someone else
    await _add_run(client, 3, "gh:acme/app#1")
    async with app.state.sessions() as session, session.begin():
        ada = await session.scalar(select(User.id).where(User.github_login == "ada-gh"))
        started = await session.get_one(Run, first)
        started.started_by_user, started.created_at = ada, T0
        (await session.get_one(Run, resumed)).created_at = T0 + timedelta(minutes=1)

    chat = (await client.get(f"{TASKS}/fact:issues%2Fplan-1")).json()
    issue = (await client.get(f"{TASKS}/gh:acme/app%231")).json()

    assert (chat["body_author"], issue["body_author"]) == ("ada-gh", None)


async def test_a_mirrored_tasks_page_shows_its_body_from_the_mirror_then_hydrates_it_once_stale(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub
) -> None:
    await _mirror(app, github)
    github.issues[1].body = "Edited on GitHub."
    github.issues[1].updated += 1
    github.requests.clear()

    detail = (await client.get(f"{TASKS}/gh:acme/app%231")).json()

    assert (detail["body"], detail["acceptance_criteria"], detail["state"]) == (BODY, ["it works"], "ready")
    assert github.requests == []  # synced just now: neither the task source nor a hydrate read GitHub

    async with app.state.sessions() as session:
        row = await mirror_store.find(session, "gh:acme/app#1")
        assert row is not None
        row.synced_at = datetime.now(UTC) - VIEW_HYDRATE_AFTER - timedelta(seconds=1)
        await session.commit()

    detail = (await client.get(f"{TASKS}/gh:acme/app%231")).json()

    assert detail["body"] == BODY  # answered from the mirror
    assert github.paths("GET", "/repos/acme/app/issues/1") == []  # the task source never read it
    async with app.state.sessions() as session:  # the hydrate after the response brought the edit in
        assert (await find(session, "gh:acme/app#1")).body == "Edited on GitHub."


async def _stale(app: FastAPI, key: str) -> None:
    async with app.state.sessions() as session:
        row = await mirror_store.find(session, key)
        assert row is not None
        row.synced_at = datetime.now(UTC) - VIEW_HYDRATE_AFTER - timedelta(seconds=1)
        await session.commit()


@asynccontextmanager
async def _reader(app: FastAPI, role: str | None) -> AsyncIterator[AsyncClient]:
    """Make the project public; yield a client of a person with `role` on it, or of an anonymous visitor for None."""
    async with app.state.sessions() as session, session.begin():
        row = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert row is not None
        row.internal = False
        row.visibility = "public"
    headers = cookie_headers(await person(app, f"reader-{role}", {PROJECT: role})) if role else {}
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test", headers=headers) as reader:
        yield reader


@pytest.mark.parametrize("role", [None, "viewer"])
async def test_a_reader_without_a_member_s_role_reads_the_mirror_only(
    app: FastAPI, github: MirrorGitHub, role: str | None
) -> None:
    await _mirror(app, github)
    await _stale(app, "gh:acme/app#1")
    github.add(20, READY)  # on GitHub, not mirrored yet
    github.issues[1].body = "Edited on GitHub."
    github.issues[1].updated += 1
    github.requests.clear()

    async with _reader(app, role) as reader:
        mirrored = await reader.get(f"{TASKS}/gh:acme/app%231")
        unmirrored = await reader.get(f"{TASKS}/gh:acme/app%2320")

    assert (mirrored.status_code, mirrored.json()["body"]) == (200, BODY)
    assert unmirrored.status_code == 404  # noqa: PLR2004
    assert github.requests == []  # neither read the tracker nor hydrated the stale row
    async with app.state.sessions() as session:
        assert (await find(session, "gh:acme/app#1")).body == BODY


async def test_a_member_s_read_of_a_stale_task_page_hydrates_it(app: FastAPI, github: MirrorGitHub) -> None:
    await _mirror(app, github)
    await _stale(app, "gh:acme/app#1")
    github.issues[1].body = "Edited on GitHub."
    github.issues[1].updated += 1

    async with _reader(app, "member") as reader:
        detail = (await reader.get(f"{TASKS}/gh:acme/app%231")).json()

    assert detail["body"] == BODY  # answered from the mirror
    async with app.state.sessions() as session:  # the hydrate after the response brought the edit in
        assert (await find(session, "gh:acme/app#1")).body == "Edited on GitHub."
