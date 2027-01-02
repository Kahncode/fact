"""
The pools a runner serves, sharing its machine's slots (`docs/spec/runner-pools.md`, Pools and runners).

A pool is keyed `<project>/<pool>` (`fact.core.pools`). The runner serves exactly the pools its settings name
(`runner.pools`, each with its pool token: `fact runner --pool ... --token ...`, `FACT_RUNNER__POOLS`) and
those the worker's `--pool` names, and reads nothing of a pool from the factory (`docs/spec/runner-pools.md`, A runner
decides how it runs a pool): each runs as its entry says (`type`, `docker` or `local`, and for `docker` its sandbox
limits; a bare `--pool` without an entry as a default entry, `docker`). Together they hold at most the machine's slots
(`--slots`, else `runner.slots`, else 1; `machine_slots.py`), each pool's workspaces on disk under
`<data_dir>/run/slots/<generation>-<project>.<pool>.json`. A runner with no pool to serve waits for one to be joined
(`runner_config.pools_to_serve`), or without a runner home says so and exits.

The runner reads its settings again within a second of a change to the runner home (`reread`, from
`runner_config.keep_reading`; `fact runner join`, `configure` and `leave` edit it, `fact.core.runner_home`), and what
changed applies without a restart:

- the usage reserves, from the usage watch's next decision (`usage_watch.py` reads `settings`);
- the machine's slots, at once (unless `--slots` says them); fewer never stop a run, the machine takes no new one until it is under its new size;
- an entry added is served from then on, and one removed is no longer: it takes no new run (on hold, so its workers
  send no poll), it leaves the heartbeat, and no version loaded since serves it. Its runs going on keep their workspaces
  until teardown, but no longer reach the API with the pool's token, so they fail: `fact runner leave` refuses while
  the pool has runs, unless `--force`. An entry joined again takes its workspaces back;
- an entry's sandbox limits, for the containers started from then on;
- an entry's `type`: the pool is on hold until its runs going on here have ended, then runs the new way
  (`switching`, done by `pool_switch.py`), as a workspace of one is no workspace of the other.
"""

from collections.abc import Callable
from pathlib import Path

from fact.core.logging import get_logger
from fact.core.pools import pool_owner, pool_slug
from fact.core.runner_auth import NO_POOL
from fact.core.runner_home import SLOTS_SUBDIR, SOURCE_OWNER
from fact.core.runner_settings import RunnerPool
from fact.core.settings import Settings, pool_token
from fact.worker.machine_slots import MachineSlots
from fact.worker.namespaces import TemporalClients
from fact.worker.slots import Slots
from temporalio.client import Client

log = get_logger(__name__)


def wanted(settings: Settings, named: tuple[str, ...]) -> dict[str, RunnerPool]:
    """Return the pools the runner is told to serve, by key: its entries, then `named` (a default entry each)."""
    found = {entry.pool: entry for entry in settings.runner.pools}
    for key in named:
        found.setdefault(key, RunnerPool(pool=key))
    return found


def pools_problem(settings: Settings, named: tuple[str, ...]) -> str:
    """Why the runner cannot start ("" when it can): it serves no pool, or a pool without its token."""
    entries = wanted(settings, named)
    if not entries:
        return NO_POOL
    if missing := [key for key, entry in entries.items() if pool_token(entry) is None]:
        return (
            f"runner pools {', '.join(missing)} have no pool token: a runner has one for each pool it serves "
            "(`--token`, or the variable the entry's `token_env` names)"
        )
    return ""


def _set(keys: list[str], key: str, *, present: bool) -> None:
    """Put `key` in `keys` or take it out, in place: others read the same list."""
    if present and key not in keys:
        keys.append(key)
    elif not present and key in keys:
        keys.remove(key)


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
        on_hold: Callable[[str], bool] = lambda _pool: False,
    ) -> None:
        self._clients = clients
        self._size = slots
        self._folder: Path = settings.data_dir / SLOTS_SUBDIR
        self._owner, self._on_hold = generation or SOURCE_OWNER, on_hold
        self._named = named
        self._left: dict[str, tuple[Slots, RunnerPool]] = {}  # no longer served: taken back if joined again
        self.settings = settings  # as last read (`reread`)
        self.machine = MachineSlots(self._machine_size())
        self.slots: dict[str, Slots] = {}
        self.pools: dict[str, RunnerPool] = {}
        self.served: list[str] = []  # the keys of `slots`, in the order served
        self.docker: list[str] = []  # the `docker` ones, which it holds while Docker is unavailable
        self.switching: dict[str, str] = {}  # a pool changing its type, and why it is on hold
        self._next: dict[str, RunnerPool] = {}  # the entry each of those changes to
        self.on_left: Callable[[str], None] = lambda _pool: None  # called with each pool left

    def _machine_size(self) -> int:
        return self._size or self.settings.runner.slots or 1

    def start(self) -> None:
        """Take the pools to serve; `ValueError` when it has none."""
        self._take(wanted(self.settings, self._named))
        if not self.slots:
            raise ValueError(NO_POOL)

    def reread(self, settings: Settings) -> tuple[list[str], list[str]]:
        """Serve the pools `settings` (read again) names, as they say; return the keys added and those left."""
        self.settings = settings
        if (size := self._machine_size()) != self.machine.size:
            log.info("runner_slots_changed", before=self.machine.size, slots=size)
            self.machine.size = size
        now = wanted(settings, self._named)
        left = [k for k in self.served if k not in now]
        for key in left:
            self._leave(key)
        for key in self.served:
            self._change(key, now[key])
        added = self._take(now)
        if left:
            log.info("runner_pools_left", pools=left)
        return added, left

    def _leave(self, key: str) -> None:
        """Stop serving `key`: it takes no new run and leaves what the heartbeat and new versions read."""
        slots = self.slots.pop(key)
        slots.on_hold = lambda: True
        self._left[key] = slots, self.pools.pop(key)
        self.served.remove(key)
        self._forget_switch(key)
        _set(self.docker, key, present=False)
        self.on_left(key)

    def _change(self, key: str, entry: RunnerPool) -> None:
        """Run `key` as `entry` says now: its limits at once, its `type` once no run here needs the old one."""
        if entry.type == self.pools[key].type:
            self._forget_switch(key)
            self.pools[key] = entry
        elif self._next.get(key) != entry:
            self._next[key] = entry
            self.switching[key] = f"Changing to run {entry.type} once the runs here have ended"
            log.info("runner_pool_type_changing", pool=key, type=entry.type)

    def _forget_switch(self, key: str) -> None:
        self._next.pop(key, None)
        self.switching.pop(key, None)

    def ready_to_switch(self) -> dict[str, RunnerPool]:
        """Return the pools changing their type with no run left here, and the entry each changes to."""
        return {k: e for k, e in self._next.items() if not self.slots[k].held and not self.slots[k].starting()}

    def switched(self, key: str, entry: RunnerPool) -> None:
        """Run `key` as `entry` from now on, and take its runs again."""
        if self._next.get(key) != entry:  # changed again, or left, meanwhile
            return
        self.pools[key] = entry
        _set(self.docker, key, present=entry.type == "docker")
        self._forget_switch(key)
        log.info("runner_pool_type_changed", pool=key, type=entry.type)

    def namespaces(self, key: str) -> list[Client]:
        """Where the runs of pool `key` live: its project's namespace alone (its built-in workflows' runs too)."""
        if self._clients is None:
            return []
        return [self._clients.of(pool_owner(key))]

    def _hold(self, key: str) -> Callable[[], bool]:
        return lambda: key in self.switching or self._on_hold(key)

    def _take(self, entries: dict[str, RunnerPool]) -> list[str]:
        added = [k for k in entries if k not in self.slots]
        for key in added:
            entry = entries[key]
            if (back := self._left.pop(key, None)) is not None:  # joined again: what its workers still hold
                slots, entry = back
            else:
                path = self._folder / f"{self._owner}-{pool_slug(key)}.json"
                slots = Slots(key, self.machine, path, self.namespaces(key))
            slots.on_hold = self._hold(key)
            self.slots[key], self.pools[key] = slots, entry
            self.served.append(key)
            _set(self.docker, key, present=entry.type == "docker")
            self._change(key, entries[key])
        if added and self.served != added:
            log.info("runner_pools_added", pools=added)
        return added
