"""
A runner's fact's built-in workflows (`fact.worker.builtin_loader`): served for each project whose `project.yaml` reads.

Each load of a project version tells `seen` its home and the pool its `project.yaml` names (`watching`): a
version that loads, or one refused after its `project.yaml` read (a failing check, a missing secret, an image that does
not build), keeps the project's built-ins served on that pool; a `project.yaml` that does not read leaves them on the
pool of the project's current version, and stops them when it has none. `sync` starts, moves and stops the built-ins'
workers to match (at the runner's start and before each config round, `runner_role.py`), each project's apart, and
makes their version current in its namespace while this runner's generation is the newest (`current`). A project's
`.fact/` changing, or refused, never moves or stops them: only another fact version does, with a new generation.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace

from fact.core.factory_project import is_factory
from fact.core.logging import get_logger
from fact.core.pools import RunnerPoolSettings
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.worker.builtin_loader import for_project, load_builtin
from fact.worker.deployments import set_current_version
from fact.worker.generation import Served, still_newest
from fact.worker.load_errors import WorkflowLoadError
from fact.worker.loader import ProjectWorkflows
from fact.worker.namespaces import TemporalClients
from fact.worker.runner_pools import RunnerPools
from fact.worker.version_ops import VersionOps
from fact.worker.version_stacks import WorkerStacks
from fact.worker.version_workers import VersionWorkers, served_pool

log = get_logger(__name__)


@dataclass
class _Seen:
    home: str
    pool: RunnerPoolSettings | None  # the pool its last `project.yaml` read named; None: it did not read


class BuiltinVersions:
    """The built-in workflows this runner serves, by project, each with its own workers (`WorkerStacks`)."""

    def __init__(
        self,
        builtin: ProjectWorkflows | None,
        workers: WorkerStacks,
        clients: TemporalClients,
        *,
        settings: Callable[[], Settings],
        current: Callable[[], bool],
    ) -> None:
        self._builtin = builtin  # None: they did not load (logged at start): nothing is served
        self._workers, self._clients, self._settings, self._current = workers, clients, settings, current
        self._seen: dict[str, _Seen] = {}
        self.served: dict[str, ProjectWorkflows] = {}  # by project
        self._unset: set[str] = set()  # served, but not made current yet (Temporal refused, or not the newest then)

    def seen(self, project: str, home: str, pool: str | None) -> None:
        """Record what a load of `project` read: the key of the pool its `project.yaml` names, None when it did not read."""
        if is_factory(project):  # its runs are onboarding's, the control worker's: no built-in runs on its pools
            return
        keyed = served_pool(pool) if pool else None
        self._seen[project] = _Seen(home, keyed)

    def watching(self, ops: VersionOps) -> VersionOps:
        """Return `ops` telling this what each load read (`seen`) and which project is dropped (deleted)."""
        load, drop = ops.load, ops.drop

        async def loaded(project: str, home: str, sha: str) -> ProjectWorkflows:
            try:
                version = await load(project, home, sha)
            except WorkflowLoadError as exc:
                self.seen(project, home, exc.pool or None)
                raise
            self.seen(project, home, version.pool.name)
            return version

        async def dropped(project: str) -> None:
            self._seen.pop(project, None)
            if drop is not None:
                await drop(project)

        return replace(ops, load=loaded, drop=dropped)

    def _wanted(self, current: Mapping[str, ProjectWorkflows]) -> dict[str, tuple[str, RunnerPoolSettings]]:
        wanted: dict[str, tuple[str, RunnerPoolSettings]] = {}
        for project, seen in self._seen.items():
            version = current.get(project)
            pool = seen.pool or (version.pool if version is not None else None)
            if pool is not None:
                wanted[project] = (seen.home, pool)
        return wanted

    async def sync(self, current: Mapping[str, ProjectWorkflows]) -> None:
        """Serve the built-ins of each project whose `project.yaml` read, on its pool; stop those of the others."""
        if self._builtin is None:
            return
        wanted = self._wanted(current)
        for project in sorted(set(self.served) - set(wanted)):
            await self._stop(project)
        for project, (home, pool) in sorted(wanted.items()):
            served = self.served.get(project)
            if served is not None and served.pool.name == pool.name:
                continue
            if served is not None:
                await self._stop(project)
            await self._start(for_project(self._builtin, project, home, pool, self._settings()))
        await self._workers.reconcile(list(self.served.values()))
        for project in sorted(self._unset & set(self.served)):
            await self._make_current(self.served[project])

    async def _start(self, version: ProjectWorkflows) -> None:
        try:
            await self._workers.start(version)
        except Exception:
            log.exception("builtin_workers_not_started", project=version.project, pool=version.pool.name)
            return
        self.served[version.project] = version
        self._unset.add(version.project)
        await self._make_current(version)
        log.info("builtin_served", project=version.project, pool=version.pool.name, version=version.version)

    async def _make_current(self, version: ProjectWorkflows) -> None:
        """Make the version current in its project's namespace, by the newest generation alone; tried each sync."""
        if not self._current():
            return
        try:
            await set_current_version(self._clients.of(version.project), version)
        except Exception:  # its workers poll still: the next sync tries again
            log.exception("builtin_version_not_current", project=version.project, version=version.version)
            return
        self._unset.discard(version.project)

    async def aclose(self) -> None:
        """Stop every project's built-in workers (gracefully, as at shutdown)."""
        self.served.clear()
        await self._workers.aclose()

    async def _stop(self, project: str) -> None:
        version = self.served.pop(project, None)
        self._unset.discard(project)
        if version is not None:
            await self._workers.stop(version)
            log.info("builtin_stopped", project=project, pool=version.pool.name)


async def builtin_versions(  # noqa: PLR0913 - the runner's parts it serves them with
    settings: Settings,
    factory: str,
    workers: VersionWorkers,
    served: Served,
    refs: list[ProjectRef],
    *,
    pools: RunnerPools,
) -> BuiltinVersions:
    """
    Return a runner's built-in workflows, loaded once (None, logged, when they cannot be: nothing is served).

    Each project it loaded at its start is seen as it loaded: its version's pool, or its refusal's.
    """
    try:
        builtin = await load_builtin(factory, settings)
    except WorkflowLoadError as exc:
        log.exception("builtin_workflows_not_loaded", factory=factory, error=str(exc))
        builtin = None
    current = BuiltinVersions(
        builtin,
        WorkerStacks(workers.run),
        workers.clients,
        settings=lambda: pools.settings,  # as last read: a pool's entry may change while it runs
        current=lambda: still_newest(settings, served),
    )
    homes = {ref.name: ref.home for ref in refs}
    for version in served.projects:
        current.seen(version.project, version.home, version.pool.name)
    for item in served.refused:
        if item.project is not None and item.project in homes:
            current.seen(item.project, homes[item.project], item.pool or None)
    return current
