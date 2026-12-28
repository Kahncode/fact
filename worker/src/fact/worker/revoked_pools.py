"""
A runner drops the pools whose token was revoked: a runner removed in Settings, or a project deleted.

The API names them in its answer (`fact.core.runner_auth.REVOKED_POOLS_HEADER`) to any call that carried their tokens.
`RevokedPools.heard`, called with each answer (`fact.worker.client.api_http`), removes each from the home, its entry
and its token's variable, as `fact runner leave` does (`fact.core.runner_home_files.remove_refused`), unless the home
holds another token of it by now: a pool joined again. The runner then reads its home again and serves the pool no more
(`runner_config.keep_reading`).

A pool given on the command line, or whose home cannot be written, is in no file to remove: `unrevoked` leaves it out
of the settings each time they are read. The refused tokens are kept in memory for that alone; a runner started again
hears of them again.

Nothing else removes a pool: an answer counts only when the call passed, or was refused (401) for its revoked tokens.
"""

import asyncio
from collections.abc import Callable
from http import HTTPStatus

import httpx
import yaml
from fact.core.logging import get_logger
from fact.core.runner_auth import POOL_TOKENS_HEADER, revoked_pools
from fact.core.runner_home_files import Home, HomeError, remove_refused
from fact.core.settings import Settings, pool_token

log = get_logger(__name__)


def named_revoked(response: httpx.Response) -> list[str]:
    """Return the pools the API says are revoked; none for an answer that says nothing of the call's tokens."""
    if not (response.is_success or response.status_code == HTTPStatus.UNAUTHORIZED):
        return []
    return revoked_pools(response.headers)


def _sent(request: httpx.Request) -> set[str]:
    """Return the pool tokens `request` carried."""
    bearer = request.headers.get("Authorization", "").removeprefix("Bearer ")
    return {token for token in (bearer, *request.headers.get(POOL_TOKENS_HEADER, "").split(",")) if token}


class RevokedPools:
    """Removes from `home` the pools the API names as revoked, and keeps the refused tokens out of the settings."""

    def __init__(self, home: Callable[[], Home]) -> None:
        self._home = home
        self._refused: dict[str, set[str]] = {}  # by pool: the tokens it was refused with

    async def heard(self, response: httpx.Response) -> None:
        """Remove each pool `response` names, once per token; a home that cannot be changed is logged."""
        sent = _sent(response.request)
        for pool in named_revoked(response):
            if sent <= self._refused.get(pool, set()):
                continue  # an answer to a call made before the runner dropped it
            self._refused.setdefault(pool, set()).update(sent)
            removed = await asyncio.to_thread(self._remove, pool, sent)
            why = "its token is revoked: the runner was removed in the project's Settings, or the project deleted"
            log.warning("runner_pool_revoked", pool=pool, reason=why, removed_from_home=removed)

    def _remove(self, pool: str, sent: set[str]) -> bool:
        try:
            return remove_refused(self._home(), pool, sent)
        except (HomeError, OSError, ValueError, yaml.YAMLError) as exc:
            log.warning("runner_home_unchanged", pool=pool, error=str(exc))
            return False

    def unrevoked(self, settings: Settings) -> Settings:
        """Return `settings` without the pools still holding a token refused for them."""

        def refused(pool: str, token: str | None) -> bool:
            return token is not None and token in self._refused.get(pool, set())

        entries = settings.runner.pools
        tokens = [None if (t := pool_token(entry)) is None else t.get_secret_value() for entry in entries]
        kept = [entry for entry, token in zip(entries, tokens, strict=True) if not refused(entry.pool, token)]
        if len(kept) == len(entries):
            return settings
        return settings.model_copy(update={"runner": settings.runner.model_copy(update={"pools": kept})})
