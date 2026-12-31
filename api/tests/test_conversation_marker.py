"""What a reader who already has a part of a task's conversation is answered (`GET /runs/{id}/conversation?after=`)."""

from datetime import UTC, datetime
from http import HTTPStatus

from fact.core.models import Run
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import update


async def _run(client: AsyncClient, workflow_id: str, task_key: str = "task:M9-01") -> str:
    body = {"workflow_id": workflow_id, "project": "fact", "task_key": task_key, "workflow_type": "one_session"}
    response = await client.post("/api/v1/run-records", json=body)
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()["id"]


async def test_a_reader_with_a_marker_gets_only_what_it_does_not_have(app: FastAPI, client: AsyncClient) -> None:
    first, second = await _run(client, "run-marker-1"), await _run(client, "run-marker-2")

    async def record(run_id: str, key: str, minute: int) -> int:
        message = {"author_type": "agent", "author": "Plan", "source": "session", "body": key}
        at = datetime(2026, 12, 1, 12, minute, tzinfo=UTC).isoformat()
        return (await client.put(f"/api/v1/runs/{run_id}/messages/{key}", json={**message, "at": at})).json()["id"]

    async def read(after: int, held: int, held_deleted: int = 0) -> list[str]:
        params = {"after": after, "held": held, "held_deleted": held_deleted}
        response = await client.get(f"/api/v1/runs/{second}/conversation", params=params)
        assert response.status_code == HTTPStatus.OK, response.text
        return [message["key"] for message in response.json()]

    await record(first, "a", 10)
    last = await record(second, "b", 20)
    assert await read(last, held=2) == []
    newest = await record(first, "late", 5)  # said before both, recorded after
    await record(second, "c", 30)
    assert await read(last, held=2) == ["late", "c"]
    # one below the marker the reader never got: it committed after the marker's message, whose id is higher
    assert await read(newest, held=2) == ["late", "a", "b", "c"]

    async with app.state.sessions() as session, session.begin():
        await session.execute(update(Run).where(Run.id == first).values(files_deleted_at=datetime.now(UTC)))
    assert await read(newest, held=3) == ["late", "a", "c"]  # those whose files were deleted since, and the later one
    assert await read(newest, held=3, held_deleted=2) == ["c"]
