"""`POST /api/v1/runs`: two starts of one task at the same instant give one run."""

# ruff: noqa: F811 - fixtures imported from run_start_env by name

import asyncio
from http import HTTPStatus
from typing import Any

import pytest
from fact.core.conversation_models import PendingInstruction
from fact.core.models import Run
from fastapi import FastAPI
from httpx import AsyncClient
from run_start_env import Connection, FailingClient, app, settings, start  # noqa: F401 - fixtures
from scheduler_env import connect_runner
from sqlalchemy import select

TASK = "gh:acme/app#6"
LIMIT = 10  # seconds, for a wait that would hang


class RacingClient(FailingClient):
    """
    Temporal for two starts at once: both are routed together, once each found no active run.

    The start it gets is taken only once `refused` is set: a lock held over the call would keep the other from its answer.
    """

    def __init__(self) -> None:
        super().__init__()
        self.both, self.refused = asyncio.Barrier(2), asyncio.Event()

    async def execute_workflow(self, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        async with asyncio.timeout(LIMIT):
            await self.both.wait()
        return await super().execute_workflow(*args, **kwargs)

    async def start_workflow(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401
        async with asyncio.timeout(LIMIT):
            await self.refused.wait()
        await super().start_workflow(*args, **kwargs)


@pytest.mark.parametrize("scheduled", [False, True], ids=["by hand", "the scheduler"])
async def test_two_starts_of_a_task_at_once_give_one_run(app: FastAPI, client: AsyncClient, *, scheduled: bool) -> None:
    racing = RacingClient()
    app.state.temporal = Connection(racing)  # type: ignore[arg-type]
    await connect_runner(app.state)

    async def one(name: str, **body: Any) -> tuple[str, Any]:  # noqa: ANN401
        return name, await start(client, task_key=TASK, instructions=name, **body)

    starts = [asyncio.create_task(one("first")), asyncio.create_task(one("second", scheduled=scheduled))]
    ended = asyncio.as_completed(starts)
    _, refused = await next(ended)
    racing.refused.set()
    winner, started = await next(ended)

    assert (refused.status_code, started.status_code) == (HTTPStatus.CONFLICT, HTTPStatus.CREATED), refused.text
    run_id = started.json()["run_id"]
    assert run_id in refused.json()["detail"]
    async with app.state.sessions() as session:
        assert list(await session.scalars(select(Run.id))) == [run_id]
        given = await session.execute(select(PendingInstruction.body, PendingInstruction.run_id))
        assert [tuple(row) for row in given] == [(winner, run_id)]  # the refused start leaves none for a later run
