"""Two identical messages or notifications at once: the second insert meets the first's row and returns it."""

from collections.abc import Awaitable, Callable
from http import HTTPStatus
from types import ModuleType
from typing import Any

import pytest
from fact.api.routers import conversation, notifications
from fact.core.models import Notification, Run
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import delete, select, update

RUN = {"workflow_id": "wf-1", "project": "fact", "task_key": "task:M2-03", "workflow_type": "standard"}
MESSAGE = {"author_type": "person", "author": "Ada", "source": "session", "stage_id": "plan"}
MESSAGE |= {"at": "2026-12-01T12:00:00Z"}
CHAT_OPEN = {"notification_type": "chat_open", "project": "fact", "task_key": RUN["task_key"], "title": "open"}
CHAT_OPEN |= {"dedupe_key": "chat"}
REFUSED = {"notification_type": "error", "project": "fact", "title": "refused"}
OLDER, NEWER = "version_refused:fact:a:", "version_refused:fact:b:"


def _between_read_and_insert(
    monkeypatch: pytest.MonkeyPatch, module: ModuleType, lookup: str, act: Callable[[], Awaitable[None]]
) -> None:
    """Run `act` once the next request's `lookup` found no row, before it inserts its own."""
    real = getattr(module, lookup)

    async def looked_up(*args: Any) -> Any:  # noqa: ANN401
        monkeypatch.setattr(module, lookup, real)
        found = await real(*args)
        assert found is None
        await act()
        return found

    monkeypatch.setattr(module, lookup, looked_up)


async def _run(client: AsyncClient) -> str:
    return (await client.post("/api/v1/run-records", json=RUN)).json()["id"]


async def _notify(client: AsyncClient, body: dict[str, Any]) -> Response:
    return await client.post("/api/v1/notifications", json=body)


async def _reopen_resolved(app: FastAPI, key: str) -> None:
    """Assert the new row resolved the notification, and put it back: a duplicate resolving it again would show."""
    async with app.state.sessions() as session:
        row = await session.scalar(select(Notification).where(Notification.dedupe_key == key))
        assert row.resolved_at is not None
        await session.execute(update(Notification).where(Notification.id == row.id).values(resolved_at=None))
        await session.commit()


async def _is_open(app: FastAPI, key: str) -> bool:
    async with app.state.sessions() as session:
        row = await session.scalar(select(Notification).where(Notification.dedupe_key == key))
        return row.resolved_at is None


async def test_a_message_recorded_twice_at_once_returns_the_first(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"/api/v1/runs/{await _run(client)}/messages/m1"
    assert (await _notify(client, CHAT_OPEN)).status_code == HTTPStatus.CREATED
    won: list[Response] = []

    async def winner() -> None:
        won.append(await client.put(url, json={**MESSAGE, "body": "first"}))
        await _reopen_resolved(app, CHAT_OPEN["dedupe_key"])

    _between_read_and_insert(monkeypatch, conversation, "_message", winner)
    second = await client.put(url, json={**MESSAGE, "body": "second"})

    assert (second.status_code, second.json()) == (HTTPStatus.OK, won[0].json())
    assert second.json()["body"] == "first"
    assert await _is_open(app, CHAT_OPEN["dedupe_key"])


async def test_a_notification_sent_twice_at_once_returns_the_first(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert (await _notify(client, {**REFUSED, "dedupe_key": OLDER})).status_code == HTTPStatus.CREATED
    won: list[Response] = []

    async def winner() -> None:
        won.append(await _notify(client, {**REFUSED, "dedupe_key": NEWER, "body": "first"}))
        await _reopen_resolved(app, OLDER)

    _between_read_and_insert(monkeypatch, notifications, "_by_key", winner)
    second = await _notify(client, {**REFUSED, "dedupe_key": NEWER, "body": "second"})

    assert (won[0].status_code, second.status_code) == (HTTPStatus.CREATED, HTTPStatus.OK)
    assert second.json() == won[0].json()
    assert await _is_open(app, OLDER)


async def test_a_message_refused_for_another_reason_than_its_key_fails(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id = await _run(client)

    async def run_gone() -> None:
        async with app.state.sessions() as session:
            await session.execute(delete(Run).where(Run.id == run_id))
            await session.commit()

    _between_read_and_insert(monkeypatch, conversation, "_message", run_gone)
    response = await client.put(f"/api/v1/runs/{run_id}/messages/m1", json={**MESSAGE, "body": "first"})

    assert response.status_code == HTTPStatus.INTERNAL_SERVER_ERROR


async def test_a_notification_refused_for_another_reason_than_its_key_fails(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def unknown_project(*_: object) -> tuple[int, None]:
        return 999_999, None

    monkeypatch.setattr(notifications, "_addressed", unknown_project)
    response = await _notify(client, {**REFUSED, "dedupe_key": NEWER})

    assert response.status_code == HTTPStatus.INTERNAL_SERVER_ERROR
