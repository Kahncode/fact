"""Chats: every unsettled planning session and AI edit, newest message first, with its state and its reader's mark."""

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api import organizations
from fact.api.auth.session import COOKIE, Identity
from fact.core.access_models import User
from fact.core.conversation_models import ChatRead, TaskMessage
from fact.core.factory_project import DEFAULT_ORGANIZATION, FACTORY_PROJECT
from fact.core.gates import SessionState, SessionStatus, WorkflowStatus
from fact.core.models import Project, Run, RunOutputRow
from fact.core.settings import Settings, reset_settings
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from planning_env import FakeTemporal, new_task, planner_settings, planning_app
from run_start_env import finish
from sqlalchemy import select
from task_repo import PROJECT

CHATS = f"/api/v1/projects/{PROJECT}/chats"
T0 = datetime(2026, 12, 1, 9, tzinfo=UTC)


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    yield planner_settings(tmp_path, checkout, monkeypatch)
    reset_settings()


@pytest.fixture
def temporal() -> FakeTemporal:
    return FakeTemporal()


@pytest.fixture
async def app(settings: Settings, temporal: FakeTemporal) -> AsyncIterator[FastAPI]:
    async with planning_app(settings, temporal) as application:
        yield application


async def _say(app: FastAPI, run_id: str, author_type: str, body: str, minutes: int) -> None:
    """Record a message of the run's task said `minutes` after `T0`."""
    async with app.state.sessions() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        session.add(
            TaskMessage(
                project_id=run.project_id,
                task_key=run.task_key,
                run_id=run_id,
                key=f"m{minutes}",
                author_type=author_type,
                author="Plan" if author_type == "agent" else "you",
                source="session",
                body=body,
                at=T0 + timedelta(minutes=minutes),
            )
        )
        await session.commit()


async def _session(app: FastAPI, client: AsyncClient, minutes: int, said: str | None = "Here is the plan.") -> dict:
    """Start a New task whose planner said `said` `minutes` after `T0` (nothing: it is answering)."""
    started = await new_task(client, f"Chat at {minutes}")
    if said is not None:
        await _say(app, started["run"]["run_id"], "agent", said, minutes)
    return started


async def _edit(app: FastAPI, number: int, *, outcome: str | None) -> str:
    """Add an AI edit's run of `acme`, open (`outcome` None) or ended with `outcome`; return its task key."""
    key = f"fact:{FACTORY_PROJECT}/edit-{number}"
    async with app.state.sessions() as session:
        factory = await session.scalar(select(Project.id).where(Project.name == FACTORY_PROJECT))
        acme = await session.scalar(select(Project.id).where(Project.name == PROJECT))
        assert factory is not None
        assert acme is not None
        session.add(
            Run(
                workflow_id=f"edit-{number}",
                project_id=factory,
                for_project_id=acme,
                task_key=key,
                workflow_type="edit",
                trigger="plan",
                status="finished" if outcome else "running",
                outcome=outcome,
                started_at=T0,
                created_at=T0 + timedelta(minutes=number),
            )
        )
        await session.commit()
    return key


async def _run_of(app: FastAPI, key: str) -> str:
    async with app.state.sessions() as session:
        run_id = await session.scalar(select(Run.id).where(Run.task_key == key))
    assert run_id is not None
    return run_id


async def _person(app: FastAPI, name: str) -> AsyncClient:
    """Return a client signed in as a new factory admin (every project of the dev environment is theirs to act on)."""
    async with app.state.sessions() as session, session.begin():
        user = User(supabase_id=name, factory_admin=True, created_at=T0)
        session.add(user)
        await session.flush()
        cookie = app.state.auth.sessions.issue(Identity(user_id=user.id, supabase_id=user.supabase_id))
    headers = {"Cookie": f"{COOKIE}={cookie}", "Origin": "http://test"}
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=headers)


async def test_the_list_holds_a_chat_in_each_state_newest_first_and_leaves_the_settled_out(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    answering = await _session(app, client, 50, said=None)
    your_turn = await _session(app, client, 30)
    ready = await _session(app, client, 40, said="The plan is complete.")
    temporal.statuses[ready["run"]["workflow_id"]] = WorkflowStatus(
        session=SessionStatus(stage_id="plan", state=SessionState.WAITING, can_commit=True)
    )
    draft = await _session(app, client, 10)
    await finish(client, draft["run"]["run_id"], "stopped")
    committed = await _session(app, client, 20)
    await finish(client, committed["run"]["run_id"], "succeeded")
    discarded = await _session(app, client, 25)
    await finish(client, discarded["run"]["run_id"], "stopped")
    async with app.state.sessions() as session:
        session.add(
            RunOutputRow(run_id=discarded["run"]["run_id"], key="proposal", output_type="proposal", state="discarded")
        )
        await session.commit()
    edit = await _edit(app, 1, outcome=None)
    in_review = await _edit(app, 2, outcome="succeeded")  # its PR opened, its task open until the PR ends
    merged = await _edit(app, 3, outcome="succeeded")
    ready_for_pr = await _edit(app, 4, outcome=None)
    await _say(app, await _run_of(app, ready_for_pr), "agent", "Open the PR when you like.", 45)
    temporal.statuses["edit-4"] = WorkflowStatus(
        session=SessionStatus(stage_id="edit", state=SessionState.WAITING, can_commit=True)
    )
    failed = await _session(app, client, 35, said="The plan is complete.")  # its commit failed: Your turn
    temporal.statuses[failed["run"]["workflow_id"]] = WorkflowStatus(
        session=SessionStatus(stage_id="plan", state=SessionState.WAITING, can_commit=True, commit_error="refused")
    )
    async with app.state.sessions() as session, session.begin():
        for key, state in ((in_review, "open"), (merged, "closed")):
            session.add(MirroredTask(key=key, project=FACTORY_PROJECT, title=key, state=state))

    listed = await client.get(CHATS)

    assert listed.status_code == HTTPStatus.OK, listed.text
    chats = {chat["key"]: chat for chat in listed.json()}
    assert {key: chat["state"] for key, chat in chats.items()} == {
        answering["key"]: "answering",
        your_turn["key"]: "your_turn",
        ready["key"]: "ready_to_commit",
        draft["key"]: "draft",
        edit: "answering",
        in_review: "in_review",
        ready_for_pr: "ready_for_pr",
        failed["key"]: "your_turn",
    }
    # newest message first: the answering one's is its start, now
    assert [chat["key"] for chat in listed.json()][:6] == [
        answering["key"],
        ready_for_pr,
        ready["key"],
        failed["key"],
        your_turn["key"],
        draft["key"],
    ]
    assert (chats[edit]["workflow"], chats[edit]["project"]) == ("edit", PROJECT)
    assert (chats[your_turn["key"]]["workflow"], chats[your_turn["key"]]["last_message"]) == (
        "plan",
        "Here is the plan.",
    )
    assert [chat["key"] for chat in (await client.get("/api/v1/chats")).json()] == list(chats)


async def test_a_chat_whose_task_closed_leaves_the_list_once_its_run_ended(app: FastAPI, client: AsyncClient) -> None:
    ended = await _edit(app, 1, outcome="stopped")  # its PR merged, or its setup was abandoned
    running = await _edit(app, 2, outcome=None)
    draft = await _edit(app, 3, outcome="stopped")
    async with app.state.sessions() as session, session.begin():
        for key, state in ((ended, "closed"), (running, "closed"), (draft, "open")):
            session.add(MirroredTask(key=key, project=FACTORY_PROJECT, title=key, state=state))

    listed = await client.get(CHATS)

    assert {chat["key"] for chat in listed.json()} == {running, draft}


async def test_opening_a_chat_marks_it_read_for_that_person_only(app: FastAPI, client: AsyncClient) -> None:
    chat = await _session(app, client, 5)
    async with await _person(app, "ada") as ada, await _person(app, "grace") as grace:
        assert [c["unread"] for c in (await ada.get(CHATS)).json()] == [True]

        opened = await ada.post(f"/api/v1/runs/{chat['run']['run_id']}/chat/read")

        assert opened.status_code == HTTPStatus.NO_CONTENT, opened.text
        assert [c["unread"] for c in (await ada.get(CHATS)).json()] == [False]
        assert [c["unread"] for c in (await grace.get("/api/v1/chats")).json()] == [True]


async def test_a_visitor_of_a_public_project_reads_its_chats_with_none_unread_and_marks_nothing(
    app: FastAPI, client: AsyncClient
) -> None:
    chat = await _session(app, client, 5)
    async with app.state.sessions() as session, session.begin():
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert project is not None
        project.visibility = "public"
        project.organization = (await organizations.ensure(session))[DEFAULT_ORGANIZATION]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as visitor:
        listed = await visitor.get(CHATS)
        refused = await visitor.post(f"/api/v1/runs/{chat['run']['run_id']}/chat/read")

    assert listed.status_code == HTTPStatus.OK, listed.text
    assert [(c["key"], c["unread"]) for c in listed.json()] == [(chat["key"], False)]
    assert refused.status_code == HTTPStatus.UNAUTHORIZED
    async with app.state.sessions() as session:
        assert (await session.scalars(select(ChatRead))).all() == []
