"""
Change how a running runner runs a pool, `docker` or `local`, without a restart (`runner_pools.RunnerPools.switching`).

`PoolRunner` is the runner a version's activities hold for a pool: it runs it as the pool's entry says at each call, so
no worker is stopped. A workspace of one type is none of the other, so the entry only changes once none of the pool's
runs is left on this machine; until then the pool takes no new run. Each config round, `switch_pools` changes those
that are ready, after building the sandbox images of the versions loaded while the pool ran `local`. A build that
fails leaves the pool on hold, saying why in its heartbeat, and is tried again at the next round.
"""

from collections.abc import Callable, Iterable, Mapping
from typing import Any

from fact.core.logging import get_logger
from fact.core.pools import pool_owner
from fact.core.runner_settings import RunnerPool
from fact.worker.load_errors import WorkflowLoadError
from fact.worker.project_version import ProjectWorkflows
from fact.worker.runner_pools import RunnerPools
from fact.worker.runners import Runner
from fact.worker.version_checks import check_sandbox_args, sandbox_images, sandbox_names
from fact.worker.version_stacks import stack_key

log = get_logger(__name__)


class PoolRunner:
    """A pool's `Runner`, as its entry says now: every attribute is the one of the runner `make` gives for it."""

    def __init__(self, entry: Callable[[], RunnerPool], make: Callable[[RunnerPool], Runner]) -> None:
        self._entry, self._make = entry, make
        self._made: tuple[RunnerPool, Runner] | None = None

    def now(self) -> Runner:
        """Return the runner of the pool's entry now."""
        entry = self._entry()
        if self._made is None or self._made[0] != entry:
            self._made = entry, self._make(entry)
        return self._made[1]

    def __getattr__(self, name: str) -> Any:  # noqa: ANN401 - whatever the pool's runner has
        """Return the attribute of the pool's runner now."""
        return getattr(self.now(), name)


async def switch_pools(
    pools: RunnerPools, versions: Iterable[ProjectWorkflows], images: dict[tuple[str, str], Mapping[str, str]]
) -> None:
    """Change each pool whose runs here have ended to its new type, the images it needs put in `images`."""
    served = list(versions)
    for key, entry in pools.ready_to_switch().items():
        try:
            if entry.type == "docker":
                for version in (v for v in served if v.project == pool_owner(key)):
                    await sandboxes_ready(version, entry, images)
        except WorkflowLoadError as exc:
            log.warning("runner_pool_type_not_changed", pool=key, error=str(exc))
            if key in pools.switching:
                pools.switching[key] = f"Cannot change to run {entry.type}: {exc}"
            continue
        pools.switched(key, entry)


async def sandboxes_ready(
    version: ProjectWorkflows, entry: RunnerPool, images: dict[tuple[str, str], Mapping[str, str]]
) -> None:
    """Check a version can run on a pool as its `docker` entry says; build its images into `images` when it has none."""
    check_sandbox_args(version.project, version.workflows, entry)
    if version.sandbox_images or stack_key(version) in images:
        return
    names = sandbox_names(version.project, version.checkout, version.default_sandbox, version.workflows)
    images[stack_key(version)] = await sandbox_images(version.project, version.checkout, names)
