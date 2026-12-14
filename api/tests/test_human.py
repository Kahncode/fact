"""Gates, steering and the status query through the API, against a time-skipping Temporal running one small gate."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any

import pytest
import temporal_server
from analytics_stub import StubPostHog
from fact.api.analytics import AnalyticsEvent
from fact.core.access_models import User
from fact.core.gates import (
    ANSWER_GATE,
    INSTRUCT,
    STATUS,
    STEER,
    STEER_MAX_CHARS,
    GateAnswer,
    OpenGate,
    SteeringInstruction,
    WorkflowStatus,
)
from fact.core.models import Run, Step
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
GATE_ID = "g-1"


@workflow.defn(name="one_gate", sandboxed=False)
class OneGate:
    """Opens gate `g-1`, waits for it, and returns its decision with the steering it was sent."""

    def __init__(self) -> None:
        # Open before any handler runs: an update can arrive in the same activation as the start.
        self._gate: OpenGate | None = OpenGate(
            gate_id=GATE_ID, stage="needs_human", stage_id="needs_human", attempt=1, opened_at=workflow.now()
        )
        self._answer: GateAnswer | None = None
        self._steering: list[str] = []

    @workflow.run
    async def run(self) -> list[str]:
        await workflow.wait_condition(lambda: self._answer is not None)
        self._gate = None
        await workflow.sleep(timedelta(hours=1))  # stay running, so steering and status still reach it
        assert self._answer is not None
        return [self._answer.decision, self._answer.note, *self._steering]

    @workflow.update(name=ANSWER_GATE)
    def answer_gate(self, answer: GateAnswer) -> None:
        self._answer = answer

    @answer_gate.validator
    def _validate(self, answer: GateAnswer) -> None:
        if self._gate is None or answer.gate_id != self._gate.gate_id:
            msg = f"gate {answer.gate_id!r} is not open"
            raise ValueError(msg)

    @workflow.query(name=STATUS)
    def status(self) -> WorkflowStatus:
        return WorkflowStatus(stage="needs_human", attempt=1, gate=self._gate)

    @workflow.signal(name=INSTRUCT)
    def instruct(self, instruction: SteeringInstruction) -> None:
        assert instruction.at is not None  # the API's clock
        self._steering.append(f"{instruction.author}: {instruction.text}")

    @workflow.signal(name=STEER)
    def steer(self, text: str) -> None:
        self._steering.append(text)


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


async def _run(client: AsyncClient, workflow_id: str) -> str:
    body = {"workflow_id": workflow_id, "project": "fact", "task_key": "task:M9-01", "workflow_type": "one_gate"}
    response = await client.post("/api/v1/run-records", json=body)
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()["id"]


async def _touches(client: AsyncClient, run_id: str) -> Any:  # noqa: ANN401
    return (await client.get(f"/api/v1/runs/{run_id}")).json()["human_touches"]


async def test_gate_steer_and_status(app: FastAPI, client: AsyncClient, env: WorkflowEnvironment) -> None:
    app.state.temporal = connection = _Connection(env.client)
    run_id = await _run(client, "run-gate-1")
    async with Worker(env.client, task_queue=QUEUE, workflows=[OneGate]):
        handle = await env.client.start_workflow(OneGate.run, id="run-gate-1", task_queue=QUEUE)

        live = await client.get(f"/api/v1/runs/{run_id}/status")
        assert live.status_code == HTTPStatus.OK, live.text
        assert live.json()["gate"]["gate_id"] == GATE_ID

        wrong = await client.post(f"/api/v1/runs/{run_id}/gates/nope", json={"decision": "approve"})
        assert wrong.status_code == HTTPStatus.CONFLICT
        assert "gate 'nope' is not open" in wrong.json()["detail"]

        url = f"/api/v1/runs/{run_id}/gates/{GATE_ID}"
        first = await client.post(url, json={"decision": "approve", "note": "ship it"})
        assert first.status_code == HTTPStatus.OK, first.text
        assert first.json() == {"run_id": run_id, "human_touches": 1}

        second = await client.post(url, json={"decision": "approve"})
        assert second.status_code == HTTPStatus.CONFLICT
        assert second.json()["detail"] == f"gate '{GATE_ID}' is not open"

        steered = await client.post(f"/api/v1/runs/{run_id}/instructions", json={"text": "use the fixture"})
        assert steered.status_code == HTTPStatus.OK, steered.text
        assert (await client.get(f"/api/v1/runs/{run_id}/status")).json()["gate"] is None

        assert await handle.result() == ["approve", "ship it", "you: use the fixture"]  # with its author

    assert await _touches(client, run_id) == 2  # noqa: PLR2004 - one answer, one instruction; refusals don't count
    assert connection.namespaces == {"fact-fact"}  # status, gate answers and steering: the run's project's namespace


async def test_a_run_of_an_older_version_gets_the_text_alone(
    app: FastAPI, client: AsyncClient, env: WorkflowEnvironment
) -> None:
    app.state.temporal = _Connection(env.client)
    run_id = await _run(client, "run-gate-old")
    older = await client.patch(f"/api/v1/runs/{run_id}", json={"fact_version": "0.16.2"})  # before `instruct`
    assert older.status_code == HTTPStatus.OK, older.text
    async with Worker(env.client, task_queue=QUEUE, workflows=[OneGate]):
        handle = await env.client.start_workflow(OneGate.run, id="run-gate-old", task_queue=QUEUE)
        steered = await client.post(f"/api/v1/runs/{run_id}/instructions", json={"text": "use the fixture"})
        assert steered.status_code == HTTPStatus.OK, steered.text
        await handle.execute_update(ANSWER_GATE, GateAnswer(gate_id=GATE_ID, decision="approve"))
        assert await handle.result() == ["approve", "", "use the fixture"]


async def test_finished_workflow_is_a_conflict(app: FastAPI, client: AsyncClient, env: WorkflowEnvironment) -> None:
    app.state.temporal = _Connection(env.client)
    run_id = await _run(client, "run-gate-2")
    async with Worker(env.client, task_queue=QUEUE, workflows=[OneGate]):
        handle = await env.client.start_workflow(OneGate.run, id="run-gate-2", task_queue=QUEUE)
        await handle.execute_update(ANSWER_GATE, GateAnswer(gate_id=GATE_ID, decision="reject"))
        await handle.result()

        steered = await client.post(f"/api/v1/runs/{run_id}/instructions", json={"text": "too late"})
        assert steered.status_code == HTTPStatus.CONFLICT, steered.text
        answered = await client.post(f"/api/v1/runs/{run_id}/gates/{GATE_ID}", json={"decision": "approve"})
        assert answered.status_code == HTTPStatus.CONFLICT, answered.text

    assert await _touches(client, run_id) == 0


async def test_unknown_run_and_bad_bodies(client: AsyncClient) -> None:
    missing = await client.post("/api/v1/runs/nope/gates/g-1", json={"decision": "approve"})
    assert missing.status_code == HTTPStatus.NOT_FOUND
    assert (await client.get("/api/v1/runs/nope/status")).status_code == HTTPStatus.NOT_FOUND
    run_id = await _run(client, "run-gate-3")
    bad = await client.post(f"/api/v1/runs/{run_id}/gates/g-1", json={"decision": "maybe"})
    assert bad.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    too_long = await client.post(f"/api/v1/runs/{run_id}/instructions", json={"text": "x" * (STEER_MAX_CHARS + 1)})
    assert too_long.status_code == HTTPStatus.UNPROCESSABLE_CONTENT  # the workflow drops longer, never cuts it


async def test_answering_a_gate_sends_gate_answered_by_its_person_with_its_need_and_time_open(
    app: FastAPI, client: AsyncClient, env: WorkflowEnvironment, posthog: StubPostHog
) -> None:
    app.state.temporal = _Connection(env.client)
    run_id = await _run(client, "run-gate-analytics")
    async with app.state.sessions() as session, session.begin():
        opened = datetime.now(UTC) - timedelta(minutes=10)
        outputs = {"gate_id": GATE_ID, "details": {"human_need": "instruction", "question": "Which port?"}}
        session.add(Step(run_id=run_id, stage_id="needs_human", executor="gate", started_at=opened, outputs=outputs))
        project_id = (await session.get(Run, run_id)).project_id  # type: ignore[union-attr]
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    headers = cookie_headers(await admin_cookie(app), "http://test")
    async with (
        AsyncClient(transport=transport, base_url="http://test", headers=headers) as admin,
        Worker(env.client, task_queue=QUEUE, workflows=[OneGate]),
    ):
        handle = await env.client.start_workflow(OneGate.run, id="run-gate-analytics", task_queue=QUEUE)
        answered = await admin.post(f"/api/v1/runs/{run_id}/gates/{GATE_ID}", json={"decision": "reject"})
        await handle.terminate()

    assert answered.status_code == HTTPStatus.OK, answered.text
    sent = posthog.one(AnalyticsEvent.GATE_ANSWERED)
    async with app.state.sessions() as session:
        admin = await session.scalar(select(User.id).where(User.factory_admin.is_(True)).order_by(User.id.desc()))
    assert (sent.person, sent.groups) == (str(admin), {"project": str(project_id)})
    seconds = sent.properties.pop("seconds_open")
    assert 600 <= seconds < 700  # noqa: PLR2004 - opened ten minutes ago
    assert sent.properties == {"run_id": run_id, "need": "instruction", "answer": "reject"}  # never its question
