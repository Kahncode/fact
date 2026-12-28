"""`GET /health/factory`: what an outside probe reads of the database, Temporal and the task sync."""

import asyncio
from datetime import timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest
from fact.api import factory_health
from fact.core.db import session_factory
from fact.core.enums import ProjectStatus
from fact.core.model_columns import utcnow
from fact.core.models import Project
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import URL, event, update
from sqlalchemy.ext.asyncio import create_async_engine
from structlog.testing import capture_logs

UP = {"database": "ok", "temporal": "ok", "sync": "ok"}
DOWN = HTTPStatus.SERVICE_UNAVAILABLE


class Temporal:
    """`state.temporal` whose health check answers `health`, raises it, or never answers (None)."""

    def __init__(self, health: bool | Exception | None) -> None:  # noqa: FBT001 - its one answer
        self.health = health
        self.service_client = self

    async def client(self) -> Temporal:
        return self

    async def check_health(self) -> bool:
        if self.health is None:
            await asyncio.Event().wait()
        if isinstance(self.health, Exception):
            raise self.health
        return bool(self.health)


@pytest.fixture(autouse=True)
def temporal_up(app: FastAPI) -> None:
    app.state.temporal = Temporal(health=True)


async def _get(app: FastAPI, path: str = "/health/factory") -> tuple[int, dict[str, str]]:
    """Call without a token, as the probe does."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anyone:
        response = await anyone.get(path)
    return response.status_code, response.json()


async def _set_projects(app: FastAPI, **values: Any) -> None:  # noqa: ANN401 - columns of `Project`
    async with app.state.sessions() as session:
        await session.execute(update(Project).values(**values))
        await session.commit()


async def test_all_up_answers_200_with_only_the_three_parts_to_anyone_and_is_not_logged(app: FastAPI) -> None:
    with capture_logs() as logs:
        assert await _get(app) == (HTTPStatus.OK, UP)
    assert logs == []


@pytest.mark.parametrize("health", [False, RuntimeError("Temporal is unavailable at 10.0.0.1")])
async def test_temporal_down_is_named_and_leaves_the_apis_own_health_up(
    app: FastAPI,
    health: bool | Exception,  # noqa: FBT001 - parametrized
) -> None:
    app.state.temporal = Temporal(health)
    assert await _get(app) == (DOWN, UP | {"temporal": "down"})
    assert await _get(app, "/health") == (HTTPStatus.OK, {"status": "ok"})


async def test_temporal_not_answering_in_time_is_down(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(factory_health, "TIMEOUT_S", 0.05)  # every part's: only Temporal's answer is asserted
    app.state.temporal = Temporal(None)
    status, parts = await _get(app)
    assert (status, parts["temporal"]) == (DOWN, "down")


async def test_a_database_that_fails_is_down_with_the_sync_it_cannot_tell_of(
    app: FastAPI, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing = URL.create("sqlite+aiosqlite", database=(tmp_path / "missing" / "fact.db").as_posix())
    engine = create_async_engine(missing)
    monkeypatch.setattr(app.state, "sessions", session_factory(engine))
    assert await _get(app) == (DOWN, {"database": "down", "temporal": "ok", "sync": "down"})
    await engine.dispose()


@pytest.mark.parametrize(
    ("minutes", "values", "sync"),
    [
        (29, {}, "ok"),
        (31, {}, "down"),
        (31, {"paused": True}, "ok"),  # quiet: no pass is due for it
        (31, {"status": ProjectStatus.ONBOARDING}, "ok"),
    ],
)
async def test_the_sync_is_down_once_a_live_project_is_over_30_minutes_past_due(
    app: FastAPI, minutes: int, values: dict[str, Any], sync: str
) -> None:
    await _set_projects(app, sync_due_at=utcnow() - timedelta(minutes=minutes), **values)
    assert await _get(app) == (HTTPStatus.OK if sync == "ok" else DOWN, UP | {"sync": sync})


async def test_the_sync_part_runs_one_statement(app: FastAPI) -> None:
    engine, found = app.state.engine.sync_engine, []

    def record(_conn: object, _cursor: object, statement: str, *_: object) -> None:
        found.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        await _get(app)
    finally:
        event.remove(engine, "before_cursor_execute", record)
    of_projects = [statement for statement in found if "projects" in statement]
    assert (len(of_projects), len(found)) == (1, 2)  # the other is the database part's
