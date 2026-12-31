"""Server push: change hints on `/stream`, and a step's output followed as it is appended."""

import json
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Any

from fact.api.events import ChangeEvent, ChangeType, Forwarder, session_class
from fact.core.db import session_factory
from fact.core.enums import RunStatus
from fact.core.models import Run, Step
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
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
STEP = {"stage_id": "implement", "executor": "agent", "attempt": 1, "queued_at": T0, "started_at": T0}
TASK = "gh:fact/app#1"
MARK = ChangeEvent(type=ChangeType.PROJECT, id="mark", project="fact")


async def _until_mark(app: FastAPI, stream: SseStream, mark: ChangeEvent = MARK) -> list[dict[str, Any]]:
    """
    Return the change events up to a marker published after them: everything the writes before it published.

    The marker must match the stream's topics, or it never arrives.
    """
    app.state.broker.publish(mark)
    seen = []
    while (data := json.loads((await stream.next()).data)) != mark.model_dump(mode="json"):
        seen.append(data)
    return seen


async def _run_and_step(
    client: AsyncClient, project: str = "fact", workflow_id: str = "wf-1"
) -> tuple[dict[str, Any], dict[str, Any]]:
    run = (
        await client.post("/api/v1/run-records", json={**RUN, "project": project, "workflow_id": workflow_id})
    ).json()
    return run, (await client.post(f"/api/v1/runs/{run['id']}/steps", json=STEP)).json()


async def _finish(client: AsyncClient, step_id: str) -> None:
    body = {"status": "finished", "outcome": "passed", "ended_at": "2026-01-01T00:00:05+00:00", "cost_usd": "0.10"}
    assert (await client.patch(f"/api/v1/steps/{step_id}", json=body)).status_code == HTTPStatus.OK


def _of(seen: list[dict[str, Any]], change_type: str) -> list[dict[str, Any]]:
    return [e for e in seen if e["type"] == change_type]


async def test_each_change_is_one_event(app: FastAPI, client: AsyncClient) -> None:
    run, step = await _run_and_step(client)
    async with open_stream(app, "/api/v1/stream?topic=project:fact") as stream:
        assert stream.status == HTTPStatus.OK

        await _finish(client, step["id"])
        step_hint = {"type": "step", "id": step["id"], "project": "fact", "run": run["id"]}
        assert _of(await _until_mark(app, stream), "step") == [step_hint]

        await client.patch(f"/api/v1/runs/{run['id']}", json={"status": "running"})
        run_hint = {"type": "run", "id": run["id"], "project": "fact", "run": run["id"]}
        assert _of(await _until_mark(app, stream), "run") == [run_hint]

        body = {"run_id": run["id"], "notification_type": "gate_waiting", "title": "Gate", "dedupe_key": "k"}
        notification = (await client.post("/api/v1/notifications", json=body)).json()
        seen = _of(await _until_mark(app, stream), "notification")
        assert seen == [{"type": "notification", "id": str(notification["id"]), "project": "fact", "run": run["id"]}]


async def test_a_recorded_message_is_its_runs_hint_once(app: FastAPI, client: AsyncClient) -> None:
    run, _ = await _run_and_step(client)
    message = {"author_type": "agent", "author": "Plan", "source": "session", "body": "Round 1", "at": T0}
    async with open_stream(app, "/api/v1/stream?topic=project:fact") as stream:
        for _ in range(2):  # recorded again: the first one stands, nothing changed
            response = await client.put(f"/api/v1/runs/{run['id']}/messages/m1", json=message)
            assert response.status_code == HTTPStatus.OK, response.text

        seen = await _until_mark(app, stream)
    ids = {"id": run["id"], "project": "fact", "run": run["id"]}
    assert seen == [{"type": "run", **ids}, {"type": "chat", **ids}]  # its page, and the cards of any other


async def test_a_task_hints_when_what_a_page_shows_of_it_changed_and_not_when_it_was_only_read(app: FastAPI) -> None:
    async def write(**fields: object) -> list[dict[str, Any]]:
        async with app.state.sessions() as session:
            row = await session.scalar(select(MirroredTask).where(MirroredTask.key == TASK))
            if row is None:
                session.add(row := MirroredTask(key=TASK))
            for name, value in fields.items():
                setattr(row, name, value)
            await session.commit()
        return _of(await _until_mark(app, stream), "task")

    hint = {"type": "task", "id": TASK, "project": "fact", "run": None}
    async with open_stream(app, "/api/v1/stream?topic=project:fact") as stream:
        shown = {"project": "fact", "title": "One", "state": "open", "labels": ["fact:ready"]}
        assert await write(**shown) == [hint]
        assert await write(**shown, synced_at=datetime.now(UTC), relations_synced_at=datetime.now(UTC)) == []
        assert await write(labels=["fact:planned"]) == [hint]
        assert await write(project=None, minimal=True) == [hint]  # it leaves its project's lists
        assert await write(state="closed") == []  # a minimal row is on no page


async def test_a_project_topic_gets_no_hint_of_another_project(app: FastAPI, client: AsyncClient) -> None:
    async with open_stream(app, "/api/v1/stream?topic=project:fact") as stream:
        theirs, their_step = await _run_and_step(client, "remote", "wf-remote")
        await _finish(client, their_step["id"])
        body = {"run_id": theirs["id"], "notification_type": "gate_waiting", "title": "Gate", "dedupe_key": "k"}
        assert (await client.post("/api/v1/notifications", json=body)).status_code == HTTPStatus.CREATED
        ours, _ = await _run_and_step(client)

        seen = await _until_mark(app, stream)
    assert {e["project"] for e in seen} == {"fact"}
    assert {e["id"] for e in _of(seen, "run")} == {ours["id"]}


async def test_a_run_topic_gets_only_that_run_and_its_steps(app: FastAPI, client: AsyncClient) -> None:
    run, step = await _run_and_step(client)
    mark = ChangeEvent(type=ChangeType.RUN, id="mark", project="fact", run=run["id"])
    async with open_stream(app, f"/api/v1/stream?topic=run:{run['id']}") as stream:
        _, other_step = await _run_and_step(client, workflow_id="wf-2")  # the same project's other run
        await _finish(client, other_step["id"])
        body = {"run_id": run["id"], "notification_type": "gate_waiting", "title": "Gate", "dedupe_key": "k"}
        assert (await client.post("/api/v1/notifications", json=body)).status_code == HTTPStatus.CREATED
        await _finish(client, step["id"])
        await client.patch(f"/api/v1/runs/{run['id']}", json={"status": "running"})

        seen = await _until_mark(app, stream, mark)
    assert {(e["type"], e["id"]) for e in seen} == {("run", run["id"]), ("step", step["id"])}


async def test_the_notifications_topic_gets_every_notification_and_nothing_else(
    app: FastAPI, client: AsyncClient
) -> None:
    run, step = await _run_and_step(client)
    path = f"/api/v1/stream?topic=run:{run['id']}&topic=notifications"  # what the shell asks for on a run page
    async with open_stream(app, path) as stream:
        theirs, _ = await _run_and_step(client, "remote", "wf-remote")
        ids = []
        for about, key in ((run, "ours"), (theirs, "theirs")):
            body = {"run_id": about["id"], "notification_type": "gate_waiting", "title": "Gate", "dedupe_key": key}
            ids.append(str((await client.post("/api/v1/notifications", json=body)).json()["id"]))
        await _finish(client, step["id"])

        seen = await _until_mark(app, stream, ChangeEvent(type=ChangeType.NOTIFICATION, id="mark", project=None))
    assert _of(seen, "notification") == [
        {"type": "notification", "id": ids[0], "project": "fact", "run": run["id"]},
        {"type": "notification", "id": ids[1], "project": "remote", "run": theirs["id"]},
    ]
    assert {(e["type"], e["id"]) for e in seen if e["type"] != "notification"} == {
        ("run", run["id"]),
        ("step", step["id"]),
    }


async def test_home_gets_every_projects_hints(app: FastAPI, client: AsyncClient) -> None:
    async with open_stream(app, "/api/v1/stream?topic=home") as stream:
        run, step = await _run_and_step(client, "remote")
        await _finish(client, step["id"])  # a run row shows its current stage and cost
        body = {"run_id": run["id"], "notification_type": "gate_waiting", "title": "Gate", "dedupe_key": "k"}
        notification = (await client.post("/api/v1/notifications", json=body)).json()

        seen = await _until_mark(app, stream)
    assert {(e["type"], e["id"]) for e in seen} >= {
        ("run", run["id"]),
        ("step", step["id"]),
        ("notification", str(notification["id"])),
    }
    assert {e["project"] for e in seen} == {"remote"}


async def test_a_stream_without_a_topic_or_with_an_unknown_one_is_refused(app: FastAPI) -> None:
    for path in ("/api/v1/stream", "/api/v1/stream?topic=project:fact&topic=everything", "/api/v1/stream?topic=run:"):
        async with open_stream(app, path) as stream:
            assert stream.status == HTTPStatus.BAD_REQUEST, path


async def test_a_write_from_another_process_is_forwarded_to_the_stream(app: FastAPI, client: AsyncClient) -> None:
    run, _ = await _run_and_step(client)
    async with open_stream(app, "/api/v1/stream?topic=project:fact") as stream:
        async with Forwarder(client) as forwarder:  # what the foreman builds its sessions on
            sessions = session_factory(app.state.engine, session_class(forwarder))
            async with sessions() as session:
                row = await session.get(Run, run["id"])
                assert row is not None
                row.status = RunStatus.RUNNING
                await session.commit()
        run_hint = {"type": "run", "id": run["id"], "project": "fact", "run": run["id"]}
        assert _of(await _until_mark(app, stream), "run") == [run_hint]


async def test_output_replays_from_offset_follows_uploads_and_ends_with_the_step(
    app: FastAPI, client: AsyncClient
) -> None:
    run, step = await _run_and_step(client)
    key = f"runs/{run['id']}/implement/1/output.log"
    await client.put(f"/api/v1/artifacts/{key}", content=b"hello world")
    presigned = await client.post("/api/v1/artifact-urls", json={"key": key, "method": "PUT"})

    path = f"/api/v1/runs/{run['id']}/stages/implement/attempts/1/output/log/stream"
    async with open_stream(app, f"{path}?offset=6") as stream:
        replay = await stream.next()
        assert (replay.event, json.loads(replay.data), replay.id) == ("output", {"offset": 11, "text": "world"}, "11")

        # the runner's live output: the whole file again, through the local store's presigned URL
        await client.put(presigned.json()["url"], content=b"hello world again\n")
        appended = await stream.next()
        assert json.loads(appended.data) == {"offset": 18, "text": " again\n"}

        await _finish(client, step["id"])
        assert (await stream.next()).event == "end"
        assert await stream.ended()


async def test_output_reads_only_its_own_attempt_even_if_the_row_points_elsewhere(
    app: FastAPI, client: AsyncClient
) -> None:
    secret, _ = await _run_and_step(client, workflow_id="wf-secret")
    await client.put(f"/api/v1/artifacts/runs/{secret['id']}/notes.md", content=b"secret")
    run, step = await _run_and_step(client)
    await client.put(f"/api/v1/artifacts/runs/{run['id']}/implement/1/output.log", content=b"own")
    async with session_factory(app.state.engine)() as session:  # a row written before refs were checked
        row = await session.get(Step, step["id"])
        assert row is not None
        row.log_ref = f"runs/{secret['id']}/notes.md"
        await session.commit()

    path = f"/api/v1/runs/{run['id']}/stages/implement/attempts/1/output/log/stream"
    async with open_stream(app, path) as stream:
        assert json.loads((await stream.next()).data) == {"offset": 3, "text": "own"}


async def test_output_of_an_unknown_step_is_404(app: FastAPI) -> None:
    async with open_stream(app, "/api/v1/runs/nope/stages/implement/attempts/1/output/log/stream") as stream:
        assert stream.status == HTTPStatus.NOT_FOUND
