"""
A runner's settings (`fact.worker.runner_role`): checked at its start, and read again every `READ_AGAIN_S`.

A runner holds no GitHub App key and no service token: `checked_settings` refuses to start with any
(`fact.core.runner_auth.factory_secrets_held`). `read_again` serves the pools its settings name now: a pool
`fact runner join` added to the runner home is served from then on, with its token on every call, and one `leave`
removed is served no more (`runner_pools.py`), without a restart.
"""

import asyncio
from collections.abc import Awaitable, Callable, Mapping

import httpx
from fact.core.logging import get_logger
from fact.core.runner_auth import (
    MACHINE_HEADER,
    POOL_TOKENS_HEADER,
    factory_secrets_held,
    runner_headers,
    token_problem,
    without_factory_secrets,
)
from fact.core.settings import Settings
from fact.worker.runner_pools import RunnerPools

logger = get_logger(__name__)
READ_AGAIN_S = 60.0  # how often the runner reads its settings again: a pool joined or left needs no restart


type Reissue = Callable[[], Awaitable[None]]


def set_credential(http: httpx.AsyncClient, settings: Settings, machine_id: str) -> None:
    """Make every later call of `http` carry `settings`' pool tokens (`runner_headers`), and no token it dropped."""
    for header in ("Authorization", POOL_TOKENS_HEADER, MACHINE_HEADER):
        http.headers.pop(header, None)
    http.headers.update(runner_headers(settings, machine_id))


async def read_again(
    pools: RunnerPools,
    http: httpx.AsyncClient,
    machine_id: str,
    read: Callable[[], Settings],
    *,
    reissue: Reissue | None = None,
) -> bool:
    """
    Read the runner's settings again and serve the pools they name now; return whether the pools changed.

    A pool joined: its token on every call from now on, then served (`RunnerPools.reread`); a pool left: no longer
    served, its token no longer sent. Settings that do not read (a hand edit with a mistake) change nothing.
    """
    try:
        fresh = read()
    except ValueError as exc:  # pydantic's ValidationError: a hand edit that does not validate
        logger.warning("runner_settings_unread", error=str(exc))
        return False
    if problem := token_problem(fresh):
        logger.warning("runner_settings_unread", error=problem)
        return False
    before = pools.settings
    if fresh.runner == before.runner and runner_headers(fresh, machine_id) == runner_headers(before, machine_id):
        return False
    set_credential(http, fresh, machine_id)
    added, left = pools.reread(fresh)
    if (added or left) and reissue is not None:
        await reissue()
    return bool(added or left)


async def keep_reading(  # noqa: PLR0913
    pools: RunnerPools,
    http: httpx.AsyncClient,
    machine_id: str,
    read: Callable[[], Settings],
    *,
    reissue: Reissue | None = None,
    interval_s: float = READ_AGAIN_S,
) -> None:
    """`read_again` every `interval_s`, until canceled."""
    while True:
        await asyncio.sleep(interval_s)
        try:
            await read_again(pools, http, machine_id, read, reissue=reissue)
        except Exception:  # a bug here must not stop the runner: it serves the pools it has
            logger.exception("runner_settings_read_failed")


def checked_settings(settings: Settings, environ: Mapping[str, str]) -> Settings:
    """
    Return the runner's settings once they and its environment hold none of the factory's secrets; raise otherwise.

    The App key's path alone is dropped (`fact.core.runner_auth.without_factory_secrets`): `fact dev`'s runner reads
    the checkout's `.env`, which names it for the factory's own processes.
    """
    if held := factory_secrets_held(settings, environ):
        msg = (
            f"a runner holds no GitHub App key and no service token, but {', '.join(held)} is set: remove it from "
            "the runner's settings and environment (it runs its projects' workflow code)"
        )
        raise ValueError(msg)
    return without_factory_secrets(settings)
