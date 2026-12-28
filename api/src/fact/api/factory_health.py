"""
Whether the factory's parts are up, for `GET /health/factory` (`docs/spec/telemetry.md`, Monitors).

Each part is checked from what the API can see, within `TIMEOUT_S`: one that fails or does not answer in time is down,
and why is logged, never answered, as the route is public.
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Literal

from fact.api.sync.due import any_late
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from pydantic import BaseModel
from sqlalchemy import select
from starlette.datastructures import State

log = get_logger(__name__)

TIMEOUT_S = 3.0  # how long a part has to answer

type PartState = Literal["ok", "down"]


class FactoryHealth(BaseModel):
    database: PartState
    temporal: PartState
    sync: PartState

    @property
    def up(self) -> bool:
        return self.database == self.temporal == self.sync == "ok"


async def factory_health(state: State) -> FactoryHealth:
    """Check every part at once."""
    database, temporal, sync = await asyncio.gather(
        _checked("database", _database_answers, state),
        _checked("temporal", _temporal_answers, state),
        _checked("sync", _sync_on_time, state),
    )
    return FactoryHealth(database=database, temporal=temporal, sync=sync)


async def _checked(part: str, check: Callable[[State], Awaitable[bool]], state: State) -> PartState:
    try:
        async with asyncio.timeout(TIMEOUT_S):
            up, error = await check(state), "it answered that it is not up"
    except Exception as exc:  # noqa: BLE001 - whatever keeps a part from answering, it is down
        up, error = False, repr(exc)
    if not up:
        log.warning("factory_part_down", part=part, error=error)
    return "ok" if up else "down"


async def _database_answers(state: State) -> bool:
    async with state.sessions() as session:
        return await session.scalar(select(1)) == 1


async def _temporal_answers(state: State) -> bool:
    client = await state.temporal.client()
    return await client.service_client.check_health()


async def _sync_on_time(state: State) -> bool:
    async with state.sessions() as session:
        return not await any_late(session, utcnow())
