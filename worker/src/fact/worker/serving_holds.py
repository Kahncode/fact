"""
A runner holds a pool while it does not run the workflows of the pool's project.

A heartbeat says the runner's process is up, which is not enough to start a run: the project's workflows, its `route`
hook included, run on the runner, and it may still be loading them (building a sandbox image takes minutes), have been
refused a version, or have lost its workers, on that pool alone too (one joined since: `joined_pools.py`). `ServingHolds`
gives the heartbeat (`capacity.Advertiser`) the reason and which of these it is (`ServingState`), so the pool shows no
free slot and says why, as without Docker (`docker_watch.py`), and the scheduler starts nothing that nobody would pick
up. It is read from what is served at each heartbeat, never recorded. Only which pools were served since the process
started is remembered, to tell workers that stopped from a first load: a restart loses it, and loads again.

While the process starts, it holds only when it `replaces` no older generation: on an upgrade, that one still runs the
projects on this machine.
"""

from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass

from fact.core import generations
from fact.core.capacity import ServingState
from fact.core.payload_text import cut_text
from fact.core.pools import pool_owner
from fact.core.settings import Settings
from fact.worker.config_versions import ConfigVersions
from fact.worker.runner_pools import RunnerPools
from fact.worker.version_workers import VersionWorkers
from fact.worker.wake import Wake

CAUSE_MAX_BYTES = 500  # of the cause's first line: the whole error is in the refusal and the runner's log


def replaces_older(settings: Settings, generation: str | None) -> bool:
    """Return whether an older worker generation is still recorded on this machine, beside this process's."""
    if generation is None:
        return False
    return len(generations.all_generations(generations.generations_dir(settings.data_dir))) > 1


@dataclass(frozen=True)
class Cause:
    """Why a project does not run on a pool."""

    error: str
    settled: bool = False  # only the next commit is tried


@dataclass(frozen=True)
class Serving:
    """What the runner serves, once started."""

    serves: Callable[[str], bool]  # by pool: its project's workflows run here
    watches: Callable[[str], bool]  # by project: it is to be served here
    failure: Callable[[str], Cause | None]  # by pool: why it is not, when something failed


def serving_of(versions: ConfigVersions, workers: VersionWorkers) -> Serving:
    """Return what `versions` and their workers on each pool (`workers`) serve."""

    def failure(pool: str) -> Cause | None:
        project = pool_owner(pool)
        if versions.workers.serves(project):  # a version runs: a newer one that failed to load keeps no pool from it
            lost = workers.failure(pool)
            return None if lost is None else Cause(lost)
        if lost := versions.workers.project_failure(project) or workers.failure(pool):
            return Cause(lost)
        refused = versions.failure(project)
        return None if refused is None else Cause(refused.error, refused.settled)

    return Serving(
        lambda pool: versions.workers.serves(pool_owner(pool)) and workers.serves(pool), versions.watches, failure
    )


class ServingHolds(Mapping[str, str]):
    """Each pool held (of `pools`, as served now), and why: its project's workflows do not run here."""

    def __init__(self, pools: Sequence[str], *, replaces: bool) -> None:
        self._pools, self._replaces = pools, replaces
        self._serving: Serving | None = None  # None: still starting
        self._served: set[str] = set()  # the pools whose project ran here

    def started(self, serving: Serving, heartbeat: Wake) -> None:
        """Ask `serving` from now on whether a pool's project runs here, on it; advertise the pools it frees at once."""
        self._serving = serving
        heartbeat.set()

    def forget(self, pool: str) -> None:
        """Forget that `pool`, which the runner left, was served: joined again, it loads anew."""
        self._served.discard(pool)

    def state(self, pool: str) -> ServingState | None:
        """Return why `pool` is held, as a state; None when it is not."""
        held = self._held(pool)
        return None if held is None else held[0]

    def _held(self, pool: str) -> tuple[ServingState, str] | None:
        project = pool_owner(pool)
        if not project or pool not in self._pools:
            return None
        loading = ServingState.LOADING, f"still getting the {project} project ready"
        if self._serving is None:
            return None if self._replaces else loading
        if self._serving.serves(pool):
            self._served.add(pool)
            return None
        if not self._serving.watches(project):  # quiet: loaded anew once it is listed again
            self._served.discard(pool)
        cause = self._serving.failure(pool) if self._serving.watches(project) else None
        if pool in self._served:
            why = "they ended" if cause is None else _short(cause.error)
            return ServingState.STOPPED, f"the {project} project's workers stopped, and are started again: {why}"
        if cause is None:
            return loading
        again = "at the next commit" if cause.settled else "shortly"
        why = _short(cause.error)
        return ServingState.FAILED, f"it could not get the {project} project running, and tries again {again}: {why}"

    def __getitem__(self, pool: str) -> str:
        """Return why `pool` is held; `KeyError` when it is not."""
        held = self._held(pool)
        if held is None:
            raise KeyError(pool)
        return held[1]

    def __iter__(self) -> Iterator[str]:
        """Go through the pools held now."""
        return (pool for pool in self._pools if self._held(pool) is not None)

    def __len__(self) -> int:
        """Count the pools held now."""
        return sum(1 for _ in self)


def holds_of(pools: RunnerPools, *, replaces: bool) -> ServingHolds:
    """Return the holds of the pools `pools` serves, forgetting each one it leaves."""
    holds = ServingHolds(pools.served, replaces=replaces)
    pools.on_left = holds.forget
    return holds


def _short(error: str) -> str:
    """Return the first line of `error`."""
    return cut_text(next(iter(error.strip().splitlines()), ""), CAUSE_MAX_BYTES)
