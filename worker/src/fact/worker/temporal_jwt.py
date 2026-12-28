"""
A runner's Temporal JWT (`connecting-a-runner.md`, How a runner connects): asked of the API, refreshed before it expires.

With `temporal.jwt` on, the runner exchanges its credential for a short-lived `<namespace>:worker` JWT
(`POST /api/v1/runner/temporal-token`), connects with it (`fact.worker.client.connect`), and `keep_fresh` asks for the
next one once `REFRESH_AT` of the current one's life has passed, setting it on the client: every call from then on,
the workers' polls included, carries the new one. A refused or failed refresh is logged and tried again every
`RETRY_S` while the current JWT lasts. Never log a JWT.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

import httpx
from fact.core.api_paths import api_path
from fact.core.logging import get_logger
from temporalio.client import Client

REFRESH_AT = 2 / 3  # of a JWT's remaining life: a 10-minute JWT is replaced after about 6.7 minutes
RETRY_S = 5.0
MIN_WAIT_S = 0.1

log = get_logger(__name__)


@dataclass(frozen=True)
class IssuedJwt:
    token: str = field(repr=False)
    expires_at: datetime


class JwtSource(Protocol):
    """Where a worker's Temporal JWTs come from: the API for its credential, or a GitHub job's OIDC exchange."""

    async def issue(self) -> IssuedJwt: ...


class TemporalJwts:
    """Asks the API for the runner's Temporal JWTs, with the runner's credential (`fact.worker.client.api_http`)."""

    def __init__(self, http: httpx.AsyncClient, api_url: str) -> None:
        self._http, self._url = http, api_path(api_url, "/runner/temporal-token")

    async def issue(self) -> IssuedJwt:
        response = await self._http.post(self._url)
        response.raise_for_status()
        answer = response.json()
        return IssuedJwt(answer["token"], datetime.fromisoformat(answer["expires_at"]))


def refresh_delay(jwt: IssuedJwt, now: datetime) -> float:
    """Seconds until the JWT should be replaced: `REFRESH_AT` of what is left of its life."""
    return max(MIN_WAIT_S, (jwt.expires_at - now).total_seconds() * REFRESH_AT)


async def keep_fresh(
    client: Client,
    jwts: JwtSource,
    current: IssuedJwt,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    *,
    serving: Callable[[], bool] = lambda: True,
) -> None:
    """Replace the client's JWT before each one expires, until canceled; none is asked for while no pool is served."""
    wait = refresh_delay(current, clock())
    while True:
        await asyncio.sleep(wait)
        if not serving():
            wait = RETRY_S
            continue
        try:
            current = await jwts.issue()
        except httpx.HTTPError as exc:
            left = (current.expires_at - clock()).total_seconds()
            log.warning("temporal_jwt_refresh_failed", error=str(exc) or type(exc).__name__, seconds_left=int(left))
            wait = max(MIN_WAIT_S, min(RETRY_S, left / 2)) if left > 0 else RETRY_S
            continue
        client.api_key = current.token
        log.info("temporal_jwt_refreshed", expires_at=current.expires_at.isoformat())
        wait = refresh_delay(current, clock())
