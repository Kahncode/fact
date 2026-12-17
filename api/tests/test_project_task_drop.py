"""Drop (`docs/spec/ui-tasks.md`, Drop): a person closes an idea, planned or ready task as not planned from fact."""

from collections.abc import Iterator
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api import organizations
from fact.api.internal_tasks import create_internal_task
from fact.api.mirror import store as mirror_store
from fact.api.sync.budget import Deadline
from fact.api.sync.run import sync_pass
from fact.core.audit_models import AuditEntry
from fact.core.factory_project import DEFAULT_ORGANIZATION
from fact.core.github import app as github_app
from fact.core.models import Project
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from issues_env import PROJECT, write_issues_config
from mirror_github import FakeApp, MirrorGitHub
from people import cookie_headers, person
from sqlalchemy import select

READY, NEEDS_HUMAN = "fact:ready", "fact:needs-human"
TASKS = f"/api/v1/projects/{PROJECT}/tasks"


@pytest.fixture
def github() -> MirrorGitHub:
    github = MirrorGitHub()
    github.add(1, "fact:idea", "area:ui")
    github.add(2, READY, state="closed", reason="completed")
    github.add(3, "fact:planned")
    github.add(5, READY, NEEDS_HUMAN)
    github.add(6, READY)  # has a run in progress
    github.add(8, READY)  # its run left its change set open
    return github


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, github: MirrorGitHub) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: FakeApp(github))
    reset_settings()
    yield Settings()
    reset_settings()


async def _member(app: FastAPI) -> AsyncClient:
    """Return the client of a member signed in with GitHub login `ada`, the author of what they drop."""
    async with app.state.sessions() as session, session.begin():
        row = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert row is not None
        row.organization = (await organizations.ensure(session))[DEFAULT_ORGANIZATION]
    cookie = await person(app, "ada", {PROJECT: "member"}, login="ada")
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    return AsyncClient(transport=transport, base_url="http://test", headers=cookie_headers(cookie, "http://test"))


async def _run(client: AsyncClient, task: str, **update: str) -> str:
    body = {"workflow_id": f"run-{task}", "project": PROJECT, "task_key": task, "workflow_type": "standard"}
    run = (await client.post("/api/v1/run-records", json=body)).json()
    if update:
        await client.patch(f"/api/v1/runs/{run['id']}", json=update)
    return run["id"]


async def test_a_member_drops_an_idea_closed_not_planned_with_one_comment_and_its_labels_kept(
    app: FastAPI, github: MirrorGitHub
) -> None:
    await sync_pass(app.state.settings, app.state.sessions, FakeApp(github), Deadline(60))  # type: ignore[arg-type]
    labels = list(github.issues[1].labels)

    async with await _member(app) as ada:
        response = await ada.post(f"{TASKS}/gh:acme/app%231/drop", json={"note": "Not worth it."})

    assert response.status_code == HTTPStatus.OK, response.text
    assert (response.json()["state"], response.json()["close_reason"]) == ("closed", "not_planned")
    issue = github.issues[1]
    assert (issue.state, issue.reason, issue.labels) == ("closed", "not_planned", labels)
    assert github.comments == [(1, "Dropped by `ada` from fact.\n\nNot worth it.")]
    async with app.state.sessions() as session:  # in the mirror without waiting for a sync pass
        row = await mirror_store.find(session, "gh:acme/app#1")
        assert row is not None
        assert (row.state, row.close_reason) == ("closed", "not_planned")
        audit = (await session.scalars(select(AuditEntry))).all()
        assert [(a.action, a.subject) for a in audit] == [("task.drop", "gh:acme/app#1")]


async def test_a_planned_task_drops_without_a_note(client: AsyncClient, github: MirrorGitHub) -> None:
    response = await client.post(f"{TASKS}/gh:acme/app%233/drop")

    assert response.status_code == HTTPStatus.OK, response.text
    assert (github.issues[3].state, github.issues[3].reason) == ("closed", "not_planned")
    assert github.comments == [(3, "Dropped by `you` from fact.")]


@pytest.mark.parametrize(
    "number",
    [
        2,  # closed
        5,  # held for a person
        6,  # a run going
        8,  # in review: its change set open
    ],
)
async def test_a_task_drop_is_not_offered_on_is_refused_and_nothing_closes(
    client: AsyncClient, github: MirrorGitHub, number: int
) -> None:
    await _run(client, "gh:acme/app#6", status="running")
    run = await _run(client, "gh:acme/app#8", status="finished", outcome="succeeded")
    change_set = {"output_type": "change_set", "state": "open", "data": {"prs": []}}
    await client.put(f"/api/v1/runs/{run}/outputs/change_set", json=change_set)
    before = (github.issues[number].state, github.issues[number].reason)

    response = await client.post(f"{TASKS}/gh:acme/app%23{number}/drop")

    assert response.status_code == HTTPStatus.CONFLICT, response.text
    assert (github.issues[number].state, github.issues[number].reason) == before
    assert github.comments == []


async def test_a_created_internal_task_closes_dropped_and_a_scheduled_or_session_task_is_refused(
    app: FastAPI, client: AsyncClient
) -> None:
    async with app.state.sessions() as session:
        await create_internal_task(session, PROJECT, "chore", title="A chore", body="Do it.", work_type="chore")
        session.add(
            MirroredTask(key=f"fact:{PROJECT}/nightly", project=PROJECT, state="open", labels=[], cron="0 3 * * *")
        )
        await create_internal_task(session, PROJECT, "plan-1", title="Planning session", body="Hi", work_type="chore")
        await session.commit()

    dropped = await client.post(f"{TASKS}/fact:{PROJECT}/chore/drop", json={"note": "No longer needed"})
    scheduled = await client.post(f"{TASKS}/fact:{PROJECT}/nightly/drop")
    planning = await client.post(f"{TASKS}/fact:{PROJECT}/plan-1/drop")

    assert dropped.status_code == HTTPStatus.OK, dropped.text
    assert (scheduled.status_code, planning.status_code) == (HTTPStatus.CONFLICT, HTTPStatus.CONFLICT)
    async with app.state.sessions() as session:
        rows = {k: await mirror_store.find(session, f"fact:{PROJECT}/{k}") for k in ("chore", "nightly", "plan-1")}
    assert {k: (r.state, r.close_reason) for k, r in rows.items() if r} == {
        "chore": ("closed", "dropped"),
        "nightly": ("open", None),
        "plan-1": ("open", None),
    }
    page = (await client.get(f"{TASKS}/fact:{PROJECT}/chore")).json()
    assert (page["state"], page["close_reason"]) == ("closed", "dropped")
