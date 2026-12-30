"""An interactive step through the API: its actions and state against a small workflow, and the task's conversation."""

from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from http import HTTPStatus

import pytest
import temporal_server
from analytics_stub import StubPostHog
from fact.api.analytics import AnalyticsEvent
from fact.api.auth.session import Identity
from fact.core.access_models import ProjectAccess, User
from fact.core.gates import (
    SEND_MESSAGE,
    STATUS,
    SessionAck,
    SessionAction,
    SessionActionType,
    SessionState,
    SessionStatus,
    WorkflowStatus,
)
from fact.core.models import Project
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from people import admin_cookie, cookie_headers
from sqlalchemy import select
from temporalio import workflow
from temporalio.client import Client
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

QUEUE = "wf-test"


@workflow.defn(name="one_session", sandboxed=False)
class OneSession:
    """Waits in an interactive step, taking every action until Finish; returns them as `<action>:<author>:<text>`."""

    def __init__(self) -> None:
        self._actions: list[SessionAction] = []

    @workflow.run
    async def run(self) -> list[str]:
        await workflow.wait_condition(lambda: any(a.action == SessionActionType.FINISH for a in self._actions))
        return [f"{a.action}:{a.author}:{a.text or a.output or ''}" for a in self._actions]

    @workflow.update(name=SEND_MESSAGE)
    def send_message(self, action: SessionAction) -> SessionAck:
        """Take the action; a message after the first is queued behind the turn it started, as a running turn queues one."""
        sends = sum(a.action == SessionActionType.SEND for a in self._actions)
        self._actions.append(action)
        return SessionAck(queued=action.action == SessionActionType.SEND and sends > 0, replaced=sends > 1)

    @send_message.validator
    def _validate(self, action: SessionAction) -> None:
        if action.action == SessionActionType.APPLY and not self._actions:
            msg = "there is no output to apply yet"
            raise ValueError(msg)
        if action.action == SessionActionType.COMMIT and not any(
            a.action == SessionActionType.EDIT for a in self._actions
        ):
            msg = "the planner has not said the plan is complete"
            raise ValueError(msg)

    @workflow.query(name=STATUS)
    def status(self) -> WorkflowStatus:
        session = SessionStatus(stage_id="plan", state=SessionState.WAITING, turns=len(self._actions) + 1)
        return WorkflowStatus(stage="plan", attempt=1, session=session)


@workflow.defn(name="no_session", sandboxed=False)
class NoSession:
    """Runs until terminated, in a step that is not interactive."""

    @workflow.run
    async def run(self) -> None:
        await workflow.wait_condition(lambda: False)

    @workflow.query(name=STATUS)
    def status(self) -> WorkflowStatus:
        return WorkflowStatus(stage="implement", attempt=1)


class _Connection:
    address = "test"

    def __init__(self, client: Client) -> None:
        self._client = client
        self.namespaces: set[str | None] = set()  # each namespace a call asked for: the run's project's

    async def client(self, namespace: str | None = None) -> Client:
        self.namespaces.add(namespace)
        return self._client


@pytest.fixture(scope="module")  # one test server per module: starting one costs about half a second
async def env() -> AsyncIterator[WorkflowEnvironment]:
    async with await temporal_server.start_time_skipping(data_converter=pydantic_data_converter) as e:
        yield e


async def _run(client: AsyncClient, workflow_id: str, task_key: str = "task:M9-01") -> str:
    body = {"workflow_id": workflow_id, "project": "fact", "task_key": task_key, "workflow_type": "one_session"}
    response = await client.post("/api/v1/run-records", json=body)
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()["id"]


async def test_send_edit_commit_pause_apply_finish_and_the_sessions_state(
    app: FastAPI, client: AsyncClient, env: WorkflowEnvironment
) -> None:
    app.state.temporal = connection = _Connection(env.client)
    run_id = await _run(client, "run-session-1")
    base = f"/api/v1/runs/{run_id}/session"
    async with Worker(env.client, task_queue=QUEUE, workflows=[OneSession]):
        handle = await env.client.start_workflow(OneSession.run, id="run-session-1", task_queue=QUEUE)

        early = await client.post(f"{base}/apply")
        assert early.status_code == HTTPStatus.CONFLICT
        assert "no output to apply" in early.json()["detail"]
        refused = await client.post(f"{base}/commit")
        assert refused.status_code == HTTPStatus.CONFLICT
        assert "plan is complete" in refused.json()["detail"]
        blank = await client.post(f"{base}/messages", json={"text": "  "})
        assert blank.status_code == HTTPStatus.UNPROCESSABLE_CONTENT

        answers = [{"question": "Which one?", "chosen": ["The widget"]}]
        both = await client.post(f"{base}/messages", json={"text": "plan the widget", "answers": answers})
        assert both.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
        sent = await client.post(f"{base}/messages", json={"answers": answers})
        assert sent.json() == {"run_id": run_id, "human_touches": 1, "queued": False, "replaced": False}
        queued = await client.post(f"{base}/messages", json={"text": "and the gadget"})
        assert (queued.json()["queued"], queued.json()["replaced"]) == (True, False)
        assert (await client.post(f"{base}/cancel")).status_code == HTTPStatus.OK
        live = await client.get(base)
        assert (live.json()["state"], live.json()["turns"]) == ("waiting", 4)
        edited = await client.put(f"{base}/output", json={"output": {"create": []}})
        assert edited.status_code == HTTPStatus.OK, edited.text
        assert (await client.post(f"{base}/commit")).status_code == HTTPStatus.OK
        assert (await client.post(f"{base}/pause")).status_code == HTTPStatus.OK
        assert (await client.post(f"{base}/apply")).status_code == HTTPStatus.OK
        assert (await client.post(f"{base}/finish")).status_code == HTTPStatus.OK

        assert await handle.result() == [
            "send:you:Question: Which one?\nAnswer: The widget",  # the answers are its text
            "send:you:and the gadget",
            "cancel:you:",
            "edit:you:{'create': []}",
            "commit:you:",
            "pause:you:",
            "apply:you:",
            "finish:you:",
        ]
    assert connection.namespaces == {"fact-fact"}  # `send_message` and the status query: the run's namespace


async def test_a_run_not_in_an_interactive_step_has_no_session(
    app: FastAPI, client: AsyncClient, env: WorkflowEnvironment
) -> None:
    app.state.temporal = _Connection(env.client)
    run_id = await _run(client, "run-no-session-1")
    async with Worker(env.client, task_queue=QUEUE, workflows=[NoSession]):
        handle = await env.client.start_workflow(NoSession.run, id="run-no-session-1", task_queue=QUEUE)
        response = await client.get(f"/api/v1/runs/{run_id}/session")
        await handle.terminate()

    assert response.status_code == HTTPStatus.CONFLICT
    assert "not in an interactive step" in response.json()["detail"]


async def test_messages_join_the_tasks_conversation_once_across_its_runs(client: AsyncClient) -> None:
    first, second = await _run(client, "run-talk-1"), await _run(client, "run-talk-2")
    other = await _run(client, "run-talk-3", task_key="task:M9-02")
    at = datetime(2026, 12, 1, 12, tzinfo=UTC)

    async def record(run_id: str, key: str, body: str, minutes: int, author_type: str = "person") -> int:
        message = {"author_type": author_type, "author": "Ada", "source": "session", "body": body, "stage_id": "plan"}
        when = (at + timedelta(minutes=minutes)).isoformat()
        response = await client.put(f"/api/v1/runs/{run_id}/messages/{key}", json={**message, "at": when})
        assert response.status_code == HTTPStatus.OK, response.text
        return response.json()["id"]

    asked = await record(first, "m1", "plan the widget", 0)
    assert await record(first, "m1", "recorded again", 5) == asked  # a retried record adds nothing
    await record(second, "m1", "and the gadget", 10)
    await record(first, "m2", "Two tasks.", 1, author_type="agent")
    await record(other, "m1", "another task", 2)

    said = (await client.get(f"/api/v1/runs/{second}/conversation")).json()
    assert [(m["run_id"], m["author_type"], m["author"], m["source"], m["body"]) for m in said] == [
        (first, "person", "Ada", "session", "plan the widget"),
        (first, "agent", "Ada", "session", "Two tasks."),
        (second, "person", "Ada", "session", "and the gadget"),
    ]
    assert datetime.fromisoformat(said[0]["at"]) == at


async def test_a_turns_questions_and_the_answers_to_them_are_read_back_with_the_conversation(
    client: AsyncClient,
) -> None:
    run_id = await _run(client, "run-questions-1")
    option = {"label": "Yes", "meaning": "Rename it.", "recommended": True}
    asked = {"text": "Rename it?", "options": [option, {**option, "label": "No", "recommended": False}]}
    answer = {"question": "Rename it?", "chosen": ["Yes"], "words": ""}
    said = {"author": "Ada", "source": "session", "body": "One thing.", "at": "2026-12-03T12:00:00Z"}
    base = f"/api/v1/runs/{run_id}/messages"
    await client.put(f"{base}/m1", json={**said, "author_type": "agent", "questions": [asked]})
    await client.put(f"{base}/m2", json={**said, "author_type": "person", "answers": [answer]})

    agent, person = (await client.get(f"/api/v1/runs/{run_id}/conversation")).json()
    assert (agent["questions"], agent["answers"]) == ([{**asked, "several": False}], [])
    assert (person["questions"], person["answers"]) == ([], [answer])


async def _signed_in(app: FastAPI, supabase_id: str, identity: Identity, **user: object) -> AsyncClient:
    """Sign a new user in, a member of `open`, with a cookie carrying the provider's `identity` (name, email)."""
    now = datetime.now(UTC)
    async with app.state.sessions() as session, session.begin():
        row = User(supabase_id=supabase_id, created_at=now, **user)
        session.add(row)
        await session.flush()
        project_id = await session.scalar(select(Project.id).where(Project.name == "open"))
        session.add(ProjectAccess(user_id=row.id, project_id=project_id, role="member", checked_at=now))
        user_id = row.id
    cookie = app.state.auth.sessions.issue(replace(identity, user_id=user_id, supabase_id=supabase_id))
    headers = cookie_headers(cookie, origin="http://test")
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=headers)


async def test_people_are_authored_by_their_github_login_and_an_anonymous_conversation_shows_no_email(
    app: FastAPI, client: AsyncClient, env: WorkflowEnvironment
) -> None:
    app.state.temporal = _Connection(env.client)
    async with app.state.sessions() as session, session.begin():
        session.add(Project(name="open", home_repo="o/open", visibility="public"))
    body = {"workflow_id": "run-authors-1", "project": "open", "task_key": "task:open", "workflow_type": "one_session"}
    run_id = (await client.post("/api/v1/run-records", json=body)).json()["id"]
    base = f"/api/v1/runs/{run_id}/session"
    github = Identity(name="Ada Lovelace", email="ada@example.com", provider="github")
    email_link = Identity(email="root@example.com", provider="email")  # a factory admin's fallback sign-in
    async with (
        Worker(env.client, task_queue=QUEUE, workflows=[OneSession]),
        await _signed_in(app, "sb-ada", github, github_id=7, github_login="ada-gh") as ada,
        await _signed_in(app, "sb-root", email_link, factory_admin=True) as root,
    ):
        handle = await env.client.start_workflow(OneSession.run, id="run-authors-1", task_queue=QUEUE)
        assert (await ada.post(f"{base}/messages", json={"text": "hello"})).status_code == HTTPStatus.OK
        assert (await root.post(f"{base}/messages", json={"text": "hi"})).status_code == HTTPStatus.OK
        assert (await root.post(f"{base}/finish")).status_code == HTTPStatus.OK
        actions = await handle.result()
        signs = [(await each.get("/api/v1/auth/session")).json()["author"] for each in (ada, root)]
    assert signs == ["ada-gh", "factory admin"]  # what the UI heads "You" for each
    assert actions == ["send:ada-gh:hello", "send:factory admin:hi", "finish:factory admin:"]

    for key, action in enumerate(actions[:2]):  # recorded as the worker records them (`record_message`)
        _, author, text = action.split(":")
        message = {"author_type": "person", "author": author, "source": "session", "body": text, "at": "2026-12-03"}
        assert (await client.put(f"/api/v1/runs/{run_id}/messages/m{key}", json=message)).is_success
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anonymous:
        read = await anonymous.get(f"/api/v1/runs/{run_id}/conversation")
    assert read.status_code == HTTPStatus.OK, read.text
    assert [m["author"] for m in read.json()] == ["ada-gh", "factory admin"]
    assert "@" not in read.text


async def test_messages_and_a_commit_send_their_events_with_turns_and_tasks_created(
    app: FastAPI, client: AsyncClient, env: WorkflowEnvironment, posthog: StubPostHog
) -> None:
    app.state.temporal = _Connection(env.client)
    run_id = await _run(client, "run-analytics-1")
    base = f"/api/v1/runs/{run_id}/session"
    proposal = {"output_type": "proposal", "data": {"create": [{"ref": "a"}, {"ref": "b"}]}}
    await client.put(f"/api/v1/runs/{run_id}/outputs/proposal", json=proposal)
    headers = cookie_headers(await admin_cookie(app), "http://test")
    async with (
        Worker(env.client, task_queue=QUEUE, workflows=[OneSession]),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=headers) as admin,
    ):
        handle = await env.client.start_workflow(OneSession.run, id="run-analytics-1", task_queue=QUEUE)
        for text in ("plan the login page", "and its tests"):
            assert (await admin.post(f"{base}/messages", json={"text": text})).status_code == HTTPStatus.OK
        await admin.put(f"{base}/output", json={"output": {"spec": "edited"}})
        assert (await admin.post(f"{base}/commit")).status_code == HTTPStatus.OK
        await handle.terminate()

    sent = posthog.of(AnalyticsEvent.CHAT_MESSAGE_SENT)
    assert [s.properties["turns"] for s in sent] == [1, 2]  # never the message's text
    committed = posthog.one(AnalyticsEvent.PLAN_COMMITTED)
    assert committed.person == sent[0].person is not None
    assert committed.project == sent[0].project is not None
    assert committed.properties == {"run_id": run_id, "workflow": "one_session", "turns": 2, "tasks_created": 2}
