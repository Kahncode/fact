"""
A runner holds a pool while it does not run the workflows of the pool's project.

A heartbeat says the runner's process is up, which is not enough to start a run: the project's workflows, its `route`
hook included, run on the runner, and it may still be loading them (building a sandbox image takes minutes), have been
refused a version, or have lost its workers, on that pool alone too (one joined since: `joined_pools.py`). `ServingHolds` gives the heartbeat (`capacity.Advertiser`) the reason, so
the pool shows no free slot and says why, as without Docker (`docker_watch.py`), and the scheduler starts nothing that
nobody would pick up. It is read from what is served at each heartbeat, never recorded.

It never holds a pool of the factory project, whose workflows are the control worker's. While the process starts, it
holds only when it `replaces` no older generation: on an upgrade, that one still runs the projects on this machine.
"""

from collections.abc import Callable, Iterator, Mapping, Sequence

from fact.core import generations
from fact.core.factory_project import is_factory
from fact.core.pools import pool_owner
from fact.core.settings import Settings
from fact.worker.wake import Wake


def replaces_older(settings: Settings, generation: str | None) -> bool:
    """Return whether an older worker generation is still recorded on this machine, beside this process's."""
    if generation is None:
        return False
    return len(generations.all_generations(generations.generations_dir(settings.data_dir))) > 1


class ServingHolds(Mapping[str, str]):
    """Each pool held (of `pools`, as served now), and why: its project's workflows do not run here."""

    def __init__(self, pools: Sequence[str], *, replaces: bool) -> None:
        self._pools, self._replaces = pools, replaces
        self._serving: Callable[[str], bool] | None = None  # None: still starting

    def started(self, serving: Callable[[str], bool], heartbeat: Wake) -> None:
        """Ask `serving` from now on whether a pool's project runs here, on it; advertise the pools it frees at once."""
        self._serving = serving
        heartbeat.set()

    def _why(self, pool: str) -> str | None:
        project = pool_owner(pool)
        if not project or is_factory(project):
            return None
        if self._serving is None:
            return None if self._replaces else f"still getting the {project} project ready"
        return None if self._serving(pool) else f"it could not get the {project} project running, its log says why"

    def __getitem__(self, pool: str) -> str:
        """Return why `pool` is held; `KeyError` when it is not."""
        why = self._why(pool) if pool in self._pools else None
        if why is None:
            raise KeyError(pool)
        return why

    def __iter__(self) -> Iterator[str]:
        """Go through the pools held now."""
        return (pool for pool in self._pools if self._why(pool) is not None)

    def __len__(self) -> int:
        """Count the pools held now."""
        return sum(1 for _ in self)
