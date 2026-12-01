"""
A runner on a `docker` pool without Docker stays up and holds (`docs/spec/09-runners-and-harnesses.md`, Refused versions).

At start and each config round (`VersionOps.before_round`) the runner runs `docker info` when it serves a `docker`
pool. While it fails, the runner holds those pools: it advertises 0 free slots with the reason in its heartbeat
(`holds`, read by `capacity.Advertiser`; the scheduler shows it as the pool's `PoolLoad.hold`) and its slots poll for
no run. It sends one `machine` refusal for itself (`machine_refused:runner:<machine id>:docker`, no project), however
many projects Docker keeps it from loading. Once `docker info` answers, it lifts the hold and resolves the refusal (at
its first check that passes too, as a previous process may have sent it, so a restart once Docker is up leaves none
open); the config round that follows loads the pool's projects it could not load before.
"""

from collections.abc import Awaitable, Callable
from pathlib import Path

import httpx
from fact.core.logging import get_logger
from fact.core.refusals import RefusalClass
from fact.worker.load_errors import DOCKER, Refused
from fact.worker.refusals import Who, notify_refused, refusal_key, resolve_key
from fact.worker.sandboxes import DockerUnavailableError, check_docker

log = get_logger(__name__)

HOLD = "Docker is not available on this runner"


class DockerWatch:
    """Hold a runner's `docker` pools while `docker info` fails, with one `machine` refusal for its machine."""

    def __init__(  # noqa: PLR0913 - what the watch reads and tells
        self,
        http: httpx.AsyncClient,
        api_url: str,
        who: Who,
        pools: list[str],
        holds: dict[str, str],
        *,
        cwd: Path,
        check: Callable[[Path], Awaitable[None]] = check_docker,
    ) -> None:
        self._http, self._api_url, self._who, self._pools = http, api_url, who, pools
        self.holds, self._cwd, self._check = holds, cwd, check
        self._refused = False  # its refusal is open
        self._past = True  # a previous process's may be open: resolved at the first check that passes

    @property
    def down(self) -> bool:
        return any(pool in self.holds for pool in self._pools)

    async def check(self) -> None:
        """Run `docker info`: hold the pools and refuse once while it fails; lift both once it answers."""
        if not self._pools:
            return
        try:
            await self._check(self._cwd)
        except DockerUnavailableError as exc:
            await self._hold(str(exc))
            return
        if self.down:
            log.info("docker_available", pools=self._pools)
        for pool in self._pools:
            self.holds.pop(pool, None)
        if self._refused or self._past:
            self._refused = self._past = False
            await resolve_key(self._http, self._api_url, self._key(""), self._who)

    async def _hold(self, error: str) -> None:
        if not self.down:
            log.error("docker_unavailable", pools=self._pools, error=error)
        for pool in self._pools:
            self.holds[pool] = HOLD
        if not self._refused:
            self._refused = True
            await notify_refused(self._http, self._api_url, [self._refusal(error)], self._who)

    def _refusal(self, error: str) -> Refused:
        pool = self._pools[0] if len(self._pools) == 1 else None
        return Refused(None, error, refusal_class=RefusalClass.MACHINE, cause=DOCKER, pool=pool)

    def _key(self, error: str) -> str:
        return refusal_key(self._refusal(error), self._who)
