"""Server push: change hints on `/stream`, and a step's output followed as it is appended."""

import json
from http import HTTPStatus
from typing import Any

from fact.api.events import ChangeEvent, ChangeType, Forwarder, session_class
from fact.core.db import session_factory
from fact.core.enums import RunStatus
from fact.core.models import Run
from fastapi import FastAPI
from httpx import AsyncClient
from sse_stream import SseStream, open_stream

RUN = {
    "workflow_id": "wf-1",
    "project": "fact",
    "task_key": "M1-03",
    "workflow_type": "task",
    "complexity": "standard",
    "worker_version": "0.1",
    "home_sha": "abc123",
}
T0 = "2026-01-01T00:00:00+00:00"
STEP = {"stage_id": "implement", "kind": "agent", "attempt": 1, "queued_at": T0, "started_at": T0}
MARK = ChangeEvent(type=ChangeType.PROJECT, id="mark", project=None)


async def _until_mark(app: FastAPI, stream: SseStream) -> list[dict[str, Any]]:
    """Return the change events up to a marker published after them: everything the writes before it published."""
    app.state.broker.publish(MARK)
    seen = []
    while (data := json.loads((await stream.next()).data)) != MARK.model_dump(mode="json"):
        seen.append(data)
    return seen


async def _run_and_step(client: AsyncClient) -> tuple[dict[str, Any], dict[str, Any]]:
    run = (await client.post("/api/v1/runs", json=RUN)).json()
    return run, (await client.post(f"/api/v1/runs/{run['id']}/steps", json=STEP)).json()


async def _finish(client: AsyncClient, step_id: str) -> None:
    body = {"status": "finished", "outcome": "passed", "ended_at": "2026-01-01T00:00:05+00:00", "cost_usd": "0.10"}
    assert (await client.patch(f"/api/v1/steps/{step_id}", json=body)).status_code == HTTPStatus.OK


def _of(seen: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    return [e for e in seen if e["type"] == kind]


async def test_each_change_is_one_event(app: FastAPI, client: AsyncClient) -> None:
    run, step = await _run_and_step(client)
    async with open_stream(app, "/api/v1/stream") as stream:
        assert stream.status == HTTPStatus.OK

        await _finish(client, step["id"])
        assert _of(await _until_mark(app, stream), "step") == [{"type": "step", "id": step["id"], "project": "fact"}]

        await client.patch(f"/api/v1/runs/{run['id']}", json={"status": "running"})
        assert _of(await _until_mark(app, stream), "run") == [{"type": "run", "id": run["id"], "project": "fact"}]

        body = {"run_id": run["id"], "kind": "gate_waiting", "title": "Gate", "dedupe_key": "k"}
        notification = (await client.post("/api/v1/notifications", json=body)).json()
        seen = _of(await _until_mark(app, stream), "notification")
        assert seen == [{"type": "notification", "id": str(notification["id"]), "project": "fact"}]


async def test_a_write_from_another_process_is_forwarded_to_the_stream(app: FastAPI, client: AsyncClient) -> None:
    run, _ = await _run_and_step(client)
    async with open_stream(app, "/api/v1/stream") as stream:
        async with Forwarder(client) as forwarder:  # what the task sync pass builds its sessions on
            sessions = session_factory(app.state.engine, session_class(forwarder))
            async with sessions() as session:
                row = await session.get(Run, run["id"])
                assert row is not None
                row.status = RunStatus.RUNNING
                await session.commit()
        assert _of(await _until_mark(app, stream), "run") == [{"type": "run", "id": run["id"], "project": "fact"}]


async def test_output_replays_from_offset_follows_appends_and_ends_with_the_step(
    app: FastAPI, client: AsyncClient
) -> None:
    run, step = await _run_and_step(client)
    key = f"runs/{run['id']}/implement/1/output.log"
    await client.put(f"/api/v1/artifacts/{key}", content=b"hello world")

    async with open_stream(app, f"/api/v1/steps/{step['id']}/output/log/stream?offset=6") as stream:
        replay = await stream.next()
        assert (replay.event, json.loads(replay.data), replay.id) == ("output", {"offset": 11, "text": "world"}, "11")

        await client.patch(f"/api/v1/artifacts/{key}", params={"offset": 11}, content=b" again\n")
        appended = await stream.next()
        assert json.loads(appended.data) == {"offset": 18, "text": " again\n"}

        await _finish(client, step["id"])
        assert (await stream.next()).event == "end"
        assert await stream.ended()


async def test_output_of_an_unknown_step_is_404(app: FastAPI) -> None:
    async with open_stream(app, "/api/v1/steps/nope/output/log/stream") as stream:
        assert stream.status == HTTPStatus.NOT_FOUND
