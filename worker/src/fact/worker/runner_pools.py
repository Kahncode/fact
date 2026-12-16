"""
The pools a runner serves, each with its own slots (`docs/spec/runner-pools.md`, Pools and runners).

A pool is keyed `<project>/<pool>` (`fact.core.pools`). The runner serves exactly the pools its settings name
(`runner.pools`, each with its pool token and slots: `fact runner --pool ... --token ...`, `FACT_RUNNER__POOLS`) and
those the worker's `--pool` names, and reads nothing of a pool from the factory (`docs/spec/runner-pools.md`, A runner
decides how it runs a pool): each runs as its entry says (`type`, `docker` or `local`, and for `docker` its sandbox
limits; a bare `--pool` without an entry as a default entry, `docker`), with at most the entry's `slots`, else
`--slots`, else 1. A runner with no pool to serve says so and exits. The pools never share slots: each has its own,
held on disk under `<data_dir>/run/slots/<generation>-<project>.<pool>.json`.

The runner reads its settings again every minute (`reread`; `fact runner join` and `leave` edit the runner home,
`fact.core.runner_home`): an entry added is served from then on, with its own slots, and one removed is no longer:
its slots take no new run (held, so its workers send no poll), it leaves the heartbeat, and no version loaded since
serves it. Its runs going on keep their workspaces until teardown, but no longer reach the API with the pool's
token, so they fail: `fact runner leave` refuses while the pool has runs, unless `--force`. An entry joined again
takes its slots back.
"""

from collections.abc import Callable
from pathlib import Path

from fact.core.logging import get_logger
from fact.core.pools import pool_owner, pool_slug
from fact.core.runner_auth import NO_POOL
from fact.core.runner_settings import RunnerPool
from fact.core.settings import Settings
from fact.worker.namespaces import TemporalClients
from fact.worker.slots import Slots
from temporalio.client import Client

log = get_logger(__name__)

SLOTS_SUBDIR = "run/slots"  # `<data_dir>/run/slots/<generation>-<project>.<pool>.json`: the workspaces each holds


def wanted(settings: Settings, named: tuple[str, ...]) -> dict[str, RunnerPool]:
    """Return the pools the runner is told to serve, by key: its entries, then `named` (a default entry each)."""
    found = {entry.pool: entry for entry in settings.runner.pools}
    for key in named:
        found.setdefault(key, RunnerPool(pool=key))
    return found


class RunnerPools:
    """
    The pools a runner serves: their slots and entries (`slots`, `pools`, by key) and its `docker` ones (`docker`).

    The mappings and lists are the ones the runner's machine, heartbeat, usage watch and Docker watch read, so a pool
    `reread` adds is served, advertised, paused and held from then on.
    """

    def __init__(  # noqa: PLR0913 - what a runner's pools are made of
        self,
        settings: Settings,
        clients: TemporalClients | None,
        *,
        named: tuple[str, ...] = (),
        slots: int | None = None,
        generation: str | None = None,
        on_hold: Callable[[str], Callable[[], bool]] | None = None,
    ) -> None:
        self._clients = clients
        self._size = slots
        self._folder: Path = settings.data_dir / SLOTS_SUBDIR
        self._owner, self._on_hold = generation or "source", on_hold
        self._named = named
        self._left: dict[str, Slots] = {}  # pools no longer served, their slots held: taken back if joined again
        self.settings = settings  # as last read (`reread`)
        self.slots: dict[str, Slots] = {}
        self.pools: dict[str, RunnerPool] = {}
        self.served: list[str] = []  # the keys of `slots`, in the order served
        self.docker: list[str] = []  # the `docker` ones, which it holds while Docker is unavailable

    def start(self) -> None:
        """Take the pools to serve; `ValueError` when it has none."""
        self._take(wanted(self.settings, self._named))
        if not self.slots:
            raise ValueError(NO_POOL)

    def reread(self, settings: Settings) -> tuple[list[str], list[str]]:
        """Serve the pools `settings` (read again) names and no others; return the keys added and those left."""
        self.settings = settings
        now = wanted(settings, self._named)
        left = [k for k in self.served if k not in now]
        for key in left:
            self._leave(key)
        added = self._take(now)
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

    def namespaces(self, key: str) -> list[Client]:
        """Where the runs of pool `key` live: its project's namespace, then the factory's (AI edit on that pool)."""
        if self._clients is None:
            return []
        found = [self._clients.of(pool_owner(key)), self._clients.factory]
        return found[:1] if found[0] is found[1] else found

    def _take(self, entries: dict[str, RunnerPool]) -> list[str]:
        added = [k for k in entries if k not in self.slots]
        for key in added:
            entry = entries[key]
            size = entry.slots or self._size or 1
            path = self._folder / f"{self._owner}-{pool_slug(key)}.json"
            slots = self._left.pop(key, None)  # joined again: the slots its workers still hold
            if slots is None:
                slots = Slots(key, size, path, self.namespaces(key))
            else:
                slots.size = size
                slots.on_hold = lambda: False
            if self._on_hold is not None:
                slots.on_hold = self._on_hold(key)
            self.slots[key], self.pools[key] = slots, entry
            self.served.append(key)
            if entry.type == "docker":
                self.docker.append(key)
        if added and self.served != added:
            log.info("runner_pools_added", pools=added)
        return added
