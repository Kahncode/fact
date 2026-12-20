"""
AI edit's routes (`fact.api.routers.ai_edit`): a project's edit runs the factory's `edit` for it, on its pool, one at a time.

The world is planning's (`planning_env`): `acme` on pool `local`, a fake Temporal and a fake GitHub App.
"""

from collections.abc import AsyncIterator, Iterator
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api import organizations
from fact.api.auth import pool_tokens
from fact.api.planning_sessions import edit_change_set_ended
from fact.core.enums import ChangeSetState, OutputType
from fact.core.factory_project import DEFAULT_ORGANIZATION, FACTORY_PROJECT
from fact.core.models import Project, Run, RunOutputRow
from fact.core.run_output_keys import CHANGE_SET_KEY
from fact.core.settings import Settings, reset_settings
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from people import cookie_headers, person
from planning_env import FakeGitHub, FakeTemporal, fake_github, planner_settings, planning_app, task_row
from run_start_env import finish
from sqlalchemy import select
from task_repo import PROJECT

EDIT = f"/api/v1/projects/{PROJECT}/edit"
KEY = f"fact:{FACTORY_PROJECT}/edit-1"
PR = {"repo": "acme/home", "number": 12, "url": "https://github.test/acme/home/pull/12", "head_sha": "abc"}
REVIEW = {"user": {"login": "bea"}, "state": "CHANGES_REQUESTED", "body": "Keep the old stage name", "path": "x"}


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    yield planner_settings(tmp_path, checkout, monkeypatch)
    reset_settings()


@pytest.fixture
def temporal() -> FakeTemporal:
    return FakeTemporal()


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    return fake_github(monkeypatch)


@pytest.fixture
async def app(settings: Settings, temporal: FakeTemporal) -> AsyncIterator[FastAPI]:
    async with planning_app(settings, temporal) as application:
        yield application


async def _start(client: AsyncClient, message: str = "") -> dict:
    response = await client.post(EDIT, json={"message": message} if message else {})
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()


async def _open_pr(app: FastAPI, run_id: str) -> None:
    async with app.state.sessions() as session:
        data = {"prs": [PR]}
        session.add(
            RunOutputRow(
                run_id=run_id,
                key=CHANGE_SET_KEY,
                output_type=OutputType.CHANGE_SET,
                state=ChangeSetState.OPEN,
                data=data,
            )
        )
        await session.commit()


async def test_an_edit_runs_the_factorys_edit_for_the_project_on_its_pool_and_counts_for_it(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    started = await _start(client)

    assert (started["key"], started["resumed"]) == (KEY, False)
    workflow_type, spec = temporal.started[-1]
    assert temporal.routed == []  # it names its workflow, `edit`: never routed
    assert (workflow_type, spec.project, spec.subject, spec.runner_pool) == (
        "edit",
        FACTORY_PROJECT,
        PROJECT,
        f"{PROJECT}/local",
    )
    assert [r.full_name for r in spec.repos] == ["acme/home"]  # the home alone
    assert spec.task.body == ""  # no first message: the agent speaks first
    async with app.state.sessions() as session:
        run = await session.get(Run, started["run"]["run_id"])
        acme = await session.scalar(select(Project.id).where(Project.name == PROJECT))
        assert run is not None
        assert run.for_project_id == acme  # its pool, its Insights, its people
    current = (await client.get(EDIT)).json()
    assert (current["state"], current["key"], current["run_id"]) == ("running", KEY, started["run"]["run_id"])
    assert (await client.post(EDIT, json={})).status_code == HTTPStatus.CONFLICT  # one edit at a time


async def test_an_edit_of_a_project_whose_config_does_not_read_runs_on_the_factorys_pool(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, checkout: Path
) -> None:
    """No pool of it is known, so no runner could join it: the factory's runs the edit that fixes it, and reaches it."""
    config = checkout / ".fact" / "project.yaml"
    valid = config.read_text(encoding="utf-8")
    config.write_text(valid + "unknown_key: 1\n", encoding="utf-8")

    run_id = (await _start(client, "Fix it"))["run"]["run_id"]

    _, spec = temporal.started[-1]
    assert (spec.subject, spec.runner_pool) == (PROJECT, f"{FACTORY_PROJECT}/local")
    config.write_text(valid, encoding="utf-8")  # fixed while it runs: the run stays where it started
    step = {"stage_id": "edit", "executor": "agent", "attempt": 1, "queued_at": "2026-01-01T00:00:00Z"}
    for pool, status in ((f"{FACTORY_PROJECT}/local", HTTPStatus.CREATED), (f"{PROJECT}/local", HTTPStatus.FORBIDDEN)):
        async with app.state.sessions() as session:
            token = (await pool_tokens.create(session, pool, "pc")).token
            await session.commit()
        headers = {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": pool}
        answer = await client.post(f"/api/v1/runs/{run_id}/steps", json=step, headers=headers)
        assert answer.status_code == status, answer.text


async def test_an_edit_resumes_its_draft_then_continues_its_open_pr_on_the_same_branch_with_its_reviews(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, github: FakeGitHub
) -> None:
    first = await _start(client, "Move the range")
    await finish(client, first["run"]["run_id"], "stopped")  # idle: its draft stays
    assert (await client.get(EDIT)).json()["state"] == "draft"

    resumed = await _start(client, "Keep the old name")
    assert (resumed["key"], resumed["resumed"]) == (KEY, True)
    said = temporal.started[-1][1].resume_message
    assert said is not None
    assert said.text == "Keep the old name"  # the resumed session's first prompt
    await finish(client, resumed["run"]["run_id"], "succeeded")  # Open PR
    await _open_pr(app, resumed["run"]["run_id"])
    assert (await task_row(app, KEY))[0] == "open"  # until its PR merges or closes
    current = (await client.get(EDIT)).json()
    assert (current["state"], current["pr"]["number"], current["pr"]["url"]) == ("open_pr", 12, PR["url"])

    github.open_prs = [REVIEW]  # every list GitHub answers: the reviews and both kinds of comments
    continued = await _start(client, "Address the review")

    assert (continued["key"], continued["resumed"]) == (KEY, True)  # the same task: its branch, its PR
    _, spec = temporal.started[-1]
    assert [r.branch for r in spec.repos] == [temporal.started[0][1].repos[0].branch]
    assert spec.task.body == "Move the range"  # the person's first message, never rewritten
    for said in ("Move the range", PR["url"], "Keep the old stage name"):
        assert said in spec.opening_context
    assert [each.text for each in spec.instructions] == ["Address the review"]

    await finish(client, continued["run"]["run_id"], "succeeded")  # a second review round: the history once
    await _open_pr(app, continued["run"]["run_id"])
    await _start(client, "And the second one")

    _, spec = temporal.started[-1]
    assert spec.task.body == "Move the range"
    assert (spec.opening_context.count("Move the range"), spec.opening_context.count("Address the review")) == (1, 1)
    assert [each.text for each in spec.instructions] == ["And the second one"]


async def test_discarding_an_edit_deletes_its_work_branch_and_drops_its_task(
    app: FastAPI, client: AsyncClient, github: FakeGitHub
) -> None:
    started = await _start(client)
    await finish(client, started["run"]["run_id"], "stopped")

    discarded = await client.post(f"{EDIT}/discard")

    assert discarded.status_code == HTTPStatus.OK, discarded.text
    assert github.deleted == [f"/repos/acme/home/git/refs/heads/fact/fact-{FACTORY_PROJECT}-edit-1"]
    assert (await task_row(app, KEY))[:2] == ("closed", "dropped")
    assert (await client.get(EDIT)).json()["state"] == "none"


@pytest.mark.parametrize(
    ("role", "status"),
    [("admin", HTTPStatus.OK), ("member", HTTPStatus.FORBIDDEN), (None, HTTPStatus.NOT_FOUND)],
)
async def test_an_edit_sessions_routes_are_its_projects_admins(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, role: str | None, status: HTTPStatus
) -> None:
    """The run is the factory's, but its access is its subject's: its admins act, its members only read it."""
    run_id = (await _start(client))["run"]["run_id"]
    async with app.state.sessions() as session:  # a project's roles count outside the factory's own organization
        acme = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert acme is not None
        acme.organization = (await organizations.ensure(session))[DEFAULT_ORGANIZATION]
        await session.commit()
    cookie = await person(app, "ada", {PROJECT: role} if role else {})
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    headers = cookie_headers(cookie, "http://test")
    async with AsyncClient(transport=transport, base_url="http://test", headers=headers) as ada:
        sent = await ada.post(f"/api/v1/runs/{run_id}/session/messages", json={"text": "Rename the stage"})
        read = await ada.get(f"/api/v1/runs/{run_id}")

    assert sent.status_code == status, sent.text
    assert len(temporal.updates) == (1 if role == "admin" else 0)
    assert read.status_code == (HTTPStatus.NOT_FOUND if role is None else HTTPStatus.OK)


async def test_an_edit_read_by_its_task_keeps_its_pr_once_it_merged(app: FastAPI, client: AsyncClient) -> None:
    """A chat's own page reads its edit after the PR ended: how it ended, while the project has no current edit."""
    started = await _start(client, "Move the range")
    await finish(client, started["run"]["run_id"], "succeeded")
    await _open_pr(app, started["run"]["run_id"])
    assert (await client.get(EDIT, params={"key": KEY})).json()["pr"]["state"] == "open"
    async with app.state.sessions() as session, session.begin():
        row = await session.scalar(select(RunOutputRow).where(RunOutputRow.run_id == started["run"]["run_id"]))
        assert row is not None
        row.state = ChangeSetState.MERGED
    await _close_as_merged(app, started["run"]["run_id"])

    ended = (await client.get(EDIT, params={"key": KEY})).json()

    assert (ended["state"], ended["run_id"], ended["pr"]["state"]) == ("ended", started["run"]["run_id"], "merged")
    assert (await client.get(EDIT)).json()["state"] == "none"
    unknown = await client.get(EDIT, params={"key": f"fact:{FACTORY_PROJECT}/edit-9"})
    assert unknown.status_code == HTTPStatus.NOT_FOUND


async def _close_as_merged(app: FastAPI, run_id: str) -> None:
    """Close the edit's task as the task sync does once its PR merged."""
    async with app.state.sessions() as session:
        await edit_change_set_ended(session, run_id, ChangeSetState.MERGED)
        await session.commit()
