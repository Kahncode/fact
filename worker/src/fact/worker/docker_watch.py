"""
A runner on a `docker` pool whose Docker does not work stays up and holds (`docs/spec/sandboxes.md`, Refused versions).

At start and every `worker.config_poll_seconds` the runner runs `docker info` when it serves a `docker` pool. That is
all it costs while Docker works. `docker info` can answer while no container starts, so the watch also starts one test
container (`container_check.py`): at its start, when a command of real work hung or was failed by Docker
(`runners/docker_failures.py`, which wakes the watch at once), and at each check while the pools are held.

While either fails, the runner holds those pools: it advertises 0 free slots with the reason in its heartbeat
(`holds`, read by `capacity.Advertiser`; the scheduler shows it as the pool's `PoolLoad.hold`), its slots poll for
no run and refuse the chats', so everything new goes to other runners. It sends one `machine` refusal for itself
(`machine_refused:runner:<machine id>:docker`, no project), however many projects Docker keeps it from loading. Once a
container starts, it lifts the hold and resolves the refusal (at its first check that passes too, as a previous process
may have sent it, so a restart once Docker is up leaves none open); the next config round loads the pool's projects it
could not load before.

It has a loop of its own, not the config rounds': a round waits for its image builds, up to an hour each, and Docker
breaking meanwhile, or working again, is not to wait for them.
"""

from collections.abc import Awaitable, Callable
from pathlib import Path

import httpx
from fact.core.logging import get_logger
from fact.core.refusals import RefusalClass
from fact.worker.container_check import ContainersFailError, check_containers
from fact.worker.load_errors import DOCKER, Refused
from fact.worker.refusals import Who, notify_refused, refusal_key, resolve_key
from fact.worker.runners.docker_failures import FAILURES, DockerFailures
from fact.worker.sandboxes import DockerUnavailableError, check_docker

log = get_logger(__name__)

HOLD = "Docker is not available on this runner"
HOLD_CONTAINERS = "Docker cannot start containers on this runner"


async def _try_container(cwd: Path) -> None:
    await check_containers(cwd, "watch")


class DockerWatch:
    """Hold a runner's `docker` pools while its Docker does not work, with one `machine` refusal for its machine."""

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
        try_container: Callable[[Path], Awaitable[None]] = _try_container,
        failures: DockerFailures = FAILURES,
    ) -> None:
        self._http, self._api_url, self._who, self._pools = http, api_url, who, pools
        self.holds, self._cwd, self._check = holds, cwd, check
        self._try_container, self._failures = try_container, failures
        self._refused = False  # its refusal is open
        self._past = True  # a previous process's may be open: resolved at the first check that passes

    @property
    def down(self) -> bool:
        return any(pool in self.holds for pool in self._pools)

    async def run(self, interval_s: float) -> None:
        """Check every `interval_s`, or once a command failed, until canceled; a failed check is logged."""
        while True:
            await self._failures.woken.sleep(interval_s)
            try:
                await self.check()
            except Exception:
                log.exception("docker_check_failed")

    async def check(self) -> None:
        """Hold the pools and refuse once while Docker does not work; lift both once it does."""
        suspected = self._failures.take()
        if not self._pools:
            return
        if suspected is not None:
            log.warning("docker_suspected", command=suspected)
        try:
            await self._check(self._cwd)
            if suspected is not None or self.down or self._past:
                await self._try_container(self._cwd)
        except DockerUnavailableError as exc:
            await self._hold(str(exc), HOLD_CONTAINERS if isinstance(exc, ContainersFailError) else HOLD)
            return
        if self.down:
            log.info("docker_available", pools=self._pools)
        for pool in self._pools:
            self.holds.pop(pool, None)
        if self._refused or self._past:
            self._refused = self._past = False
            await resolve_key(self._http, self._api_url, self._key(""))

    async def _hold(self, error: str, hold: str) -> None:
        if not self.down:
            log.error("docker_unavailable", pools=self._pools, error=error)
        for pool in self._pools:
            self.holds[pool] = hold
        if not self._refused:
            self._refused = True
            await notify_refused(self._http, self._api_url, [self._refusal(error)], self._who)

    def _refusal(self, error: str) -> Refused:
        pool = self._pools[0] if len(self._pools) == 1 else None
        return Refused(None, error, refusal_class=RefusalClass.MACHINE, cause=DOCKER, pool=pool)

    def _key(self, error: str) -> str:
        return refusal_key(self._refusal(error), self._who)
