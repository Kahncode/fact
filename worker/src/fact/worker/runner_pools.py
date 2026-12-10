"""
The pools a runner serves, each with its own slots (`docs/spec/19-cloud.md`, Pools and runners).

A pool is keyed `<project>/<pool>` (`fact.core.pools`). The runner serves the pools its settings name
(`runner.pools`, each with its pool token and slots: `fact runner --pool ... --token ...`, `FACT_RUNNER__POOLS`) and
those `--pool` names; with none, every pool the API lets its credential serve but `github` ones (the runner `fact dev`
starts, with the factory's credential: the factory's pool and every local project's), read again each config round
so a project registered meanwhile is served without a restart. How it runs a pool is the runner's own: a pool with
an entry runs as the entry says (`type`, `docker` or `local`, and for `docker` its sandbox limits;
`docs/spec/19-cloud.md`, A runner decides how it runs a pool), with at most the entry's `slots`, else `--slots`, else
1. A pool served without an entry (a bare `--pool` of the worker, or every pool) still takes its type and limits from
the API (`GET /api/v1/runner/pools`), as its project declares it, and its slots from `--slots`, else its
`max_concurrent_runs`. The pools never share slots: each has its own, held on disk under
`<data_dir>/run/slots/<generation>-<project>.<pool>.json`.

The runner reads its settings again every minute (`reread`; `fact runner join` and `leave` edit the runner home,
`fact.core.runner_home`): an entry added is served from then on, with its own slots, and one removed is no longer:
its slots take no new run (held, so its workers send no poll), it leaves the heartbeat, and no version loaded since
serves it. Its runs going on keep their workspaces until teardown, but no longer reach the API with the pool's
token, so they fail: `fact runner leave` refuses while the pool has runs, unless `--force`. An entry joined again
takes its slots back.
"""

from collections.abc import Callable
from pathlib import Path

import httpx
from fact.core.logging import get_logger
from fact.core.pools import RunnerPoolSettings, keyed, pool_owner, pool_slug
from fact.core.settings import Settings
from fact.worker.namespaces import TemporalClients
from fact.worker.slots import Slots
from temporalio.client import Client

log = get_logger(__name__)

API_PREFIX = "/api/v1"
SLOTS_SUBDIR = "run/slots"  # `<data_dir>/run/slots/<generation>-<project>.<pool>.json`: the workspaces each holds


async def api_pools(http: httpx.AsyncClient, api_url: str) -> dict[str, RunnerPoolSettings]:
    """Return the pools the runner's credential may serve, keyed, by key (`GET /api/v1/runner/pools`)."""
    response = await http.get(f"{api_url.rstrip('/')}{API_PREFIX}/runner/pools")
    response.raise_for_status()
    found = {}
    for entry in response.json():
        pool = keyed(entry["project"], RunnerPoolSettings.model_validate(entry["settings"]))
        found[pool.name] = pool
    return found


def wanted(settings: Settings, named: tuple[str, ...]) -> list[str] | None:
    """Return the pools the runner is told to serve, its entries' then `named`; None: every pool."""
    found = [entry.pool for entry in settings.runner.pools]
    found += [key for key in named if key not in found]
    return found or None


class RunnerPools:
    """
    The pools a runner serves: their slots and settings (`slots`, `pools`, by key) and its `docker` ones (`docker`).

    The mappings and lists are the ones the runner's machine, heartbeat, usage watch and Docker watch read, so a pool
    `refresh` adds is served, advertised, paused and held from then on.
    """

    def __init__(  # noqa: PLR0913 - what a runner's pools are made of
        self,
        http: httpx.AsyncClient,
        settings: Settings,
        clients: TemporalClients | None,
        *,
        named: tuple[str, ...] = (),
        slots: int | None = None,
        generation: str | None = None,
        on_hold: Callable[[str], Callable[[], bool]] | None = None,
    ) -> None:
        self._http, self._clients = http, clients
        self._wanted, self._size = wanted(settings, named), slots
        self._folder: Path = settings.data_dir / SLOTS_SUBDIR
        self._owner, self._on_hold = generation or "source", on_hold
        self._named = named
        self._left: dict[str, Slots] = {}  # pools no longer served, their slots held: taken back if joined again
        self.settings = settings  # as last read (`reread`)
        self.slots: dict[str, Slots] = {}
        self.pools: dict[str, RunnerPoolSettings] = {}
        self.served: list[str] = []  # the keys of `slots`, in the order served
        self.docker: list[str] = []  # the `docker` ones, which it holds while Docker is unavailable

    @property
    def every_pool(self) -> bool:
        """Whether it serves every pool its credential may (no pool named), so `refresh` takes new ones."""
        return self._wanted is None

    async def start(self) -> None:
        """Take the pools to serve; `ValueError` for one named that the API does not let it serve, or none at all."""
        available = await api_pools(self._http, self.settings.api_url)
        if self._wanted is not None and (unknown := sorted(set(self._wanted) - set(available))):
            msg = (
                f"runner pools {', '.join(unknown)} are unknown to the API or not its token's: name each as "
                "<project>/<pool>, a pool its project declares in .fact/project.yaml, with a token of that pool"
            )
            raise ValueError(msg)
        self._take(available)
        if not self.slots:
            msg = "no runner pool to serve: the API knows none but `github` ones, which each run's job serves"
            raise ValueError(msg)

    async def refresh(self) -> list[str]:
        """Serve the pools the API knows now that it did not serve yet (every-pool mode only); return their keys."""
        if not self.every_pool:
            return []
        try:
            available = await api_pools(self._http, self.settings.api_url)
        except httpx.HTTPError as exc:
            log.warning("runner_pools_unread", error=str(exc))
            return []
        return self._take(available)

    async def reread(self, settings: Settings) -> tuple[list[str], list[str]]:
        """
        Serve the pools `settings` (read again) names and no others; return the keys added and those left.

        Only a runner told which pools to serve; one serving every pool takes new ones in `refresh`. The API is asked
        with the credential of the pools added (the caller's `http` sends `settings`' tokens): a pool it does not let
        them serve is logged and not served, and asked again at the next read.
        """
        self.settings = settings
        if self.every_pool:
            return [], []
        now = wanted(settings, self._named) or []
        left = [k for k in self.served if k not in now]
        for key in left:
            self._leave(key)
        added: list[str] = []
        if new := [k for k in now if k not in self.slots]:
            try:
                available = await api_pools(self._http, settings.api_url)
            except httpx.HTTPError as exc:
                log.warning("runner_pools_unread", error=str(exc))
                available = {}
            if unknown := sorted(set(new) - set(available)):
                log.warning("runner_pools_unknown", pools=unknown)
            added = self._take(available, [k for k in new if k in available])
        self._wanted = now
        if left:
            log.info("runner_pools_left", pools=left)
        return added, left

    def _leave(self, key: str) -> None:
        """Stop serving `key`: its slots take no new run and it leaves what the heartbeat and new versions read."""
        slots = self.slots.pop(key)
        slots.on_hold = lambda: True
        self._left[key] = slots
        self.pools.pop(key, None)
        self.served.remove(key)
        if key in self.docker:
            self.docker.remove(key)

    def _namespaces(self, key: str) -> list[Client]:
        """Where the runs of pool `key` live: its project's namespace, then the factory's (AI edit on that pool)."""
        if self._clients is None:
            return []
        found = [self._clients.of(pool_owner(key)), self._clients.factory]
        return found[:1] if found[0] is found[1] else found

    def _take(self, available: dict[str, RunnerPoolSettings], keys: list[str] | None = None) -> list[str]:
        if keys is None:
            keys = (
                [k for k, p in available.items() if p.runner_workflow is None] if self._wanted is None else self._wanted
            )
        added = [k for k in keys if k not in self.slots]
        for key in added:
            pool, entry = available[key], self.settings.runner.entry(key)
            if entry is None:  # as its project declares it, until the runner decides every pool it serves
                size = self._size or pool.max_concurrent_runs
            else:
                pool, size = entry.run_as(pool), entry.slots or self._size or 1
            path = self._folder / f"{self._owner}-{pool_slug(key)}.json"
            slots = self._left.pop(key, None)  # joined again: the slots its workers still hold
            if slots is None:
                slots = Slots(key, size, path, self._namespaces(key))
            else:
                slots.size = size
                slots.on_hold = lambda: False
            if self._on_hold is not None:
                slots.on_hold = self._on_hold(key)
            self.slots[key], self.pools[key] = slots, pool
            self.served.append(key)
            if pool.type == "docker":
                self.docker.append(key)
        if added and self.served != added:
            log.info("runner_pools_added", pools=added)
        return added
