"""
A runner's fact's built-in workflows (`fact.worker.builtin_loader`): served for each project whose `project.yaml` reads.

Each load of a project version tells `seen` that its `project.yaml` read (`watching`): a version that loads, or one
refused after its `project.yaml` read (a failing check, an image that does not build). From then on
the project's built-ins are served until the project is dropped, whatever becomes of its `.fact/`; a restart serves
again those its generation recorded (`generation_records.record_builtin`), which also keeps an older generation running
while a run is pinned to them. Their workflow and control-activity workers are one stack per project, their workspace
workers one per pool of the project's this runner serves: a run stays on the pool it started on, so a `.fact/` change of
`pools` stops no worker a run still needs. `sync` starts and stops them to
match (at the runner's start and before each config round, `runner_role.py`), each project's apart, and makes their
version current in its namespace while this runner's generation is the newest (`current`). Only another fact version
moves them, with a new generation.
"""

from collections.abc import Awaitable, Callable, Iterable
from dataclasses import replace
from functools import partial

from fact.core import generations
from fact.core.logging import get_logger
from fact.core.pools import pool_owner
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.worker.builtin_loader import for_project, load_builtin
from fact.worker.deployments import set_current_version
from fact.worker.generation import Served, still_newest
from fact.worker.generation_records import record_builtin
from fact.worker.load_errors import WorkflowLoadError
from fact.worker.loader import ProjectWorkflows
from fact.worker.namespaces import TemporalClients
from fact.worker.runner_pools import RunnerPools
from fact.worker.version_needs import report_needs
from fact.worker.version_ops import VersionOps
from fact.worker.version_stacks import WorkerStacks, pool_stack_key
from fact.worker.version_workers import VersionWorkers, served_pool

log = get_logger(__name__)


class BuiltinVersions:
    """The built-in workflows this runner serves, by project, each with its own workers (`WorkerStacks`)."""

    def __init__(  # noqa: PLR0913 - what it serves them with, keyword-only
        self,
        builtin: ProjectWorkflows | None,
        workers: WorkerStacks,
        pool_workers: WorkerStacks,
        clients: TemporalClients,
        *,
        settings: Callable[[], Settings],
        pools: Callable[[], Iterable[str]],
        current: Callable[[], bool],
        record: Callable[[ProjectWorkflows], None],
        report: Callable[[ProjectWorkflows], Awaitable[None]],
    ) -> None:
        self._builtin = builtin  # None: they did not load (logged at start): nothing is served
        self._workers, self._pool_workers, self._clients = workers, pool_workers, clients
        self._settings, self._pools, self._current, self._record = settings, pools, current, record
        self._report = report  # what they need of a runner pool (`version_needs.report_needs`)
        self._homes: dict[str, str] = {}  # each project to serve them for, to its home
        self.served: dict[str, ProjectWorkflows] = {}  # by project: its workflow and control-activity workers
        self.on_pools: dict[str, ProjectWorkflows] = {}  # by pool key: its workspace workers on that pool
        self._unset: set[str] = (
            set()
        )  # served, but not made current yet (Temporal or the API refused, or not the newest then)

    def seen(self, project: str, home: str) -> None:
        """Serve `project` from the next `sync` on: its `project.yaml` read, or a run may be pinned to its built-ins."""
        self._homes[project] = home

    def watching(self, ops: VersionOps) -> VersionOps:
        """Return `ops` telling this which project's `project.yaml` read (`seen`) and which is dropped (deleted)."""
        load, drop = ops.load, ops.drop

        async def loaded(project: str, home: str, sha: str) -> ProjectWorkflows:
            try:
                version = await load(project, home, sha)
            except WorkflowLoadError as exc:
                if exc.pool:  # refused after its `project.yaml` read
                    self.seen(project, home)
                raise
            self.seen(project, home)
            return version

        async def dropped(project: str) -> None:
            self._homes.pop(project, None)
            if drop is not None:
                await drop(project)

        return replace(ops, load=loaded, drop=dropped)

    async def sync(self) -> None:
        """Serve the built-ins of each project seen, on each of its pools served now; stop a dropped project's."""
        if self._builtin is None:
            return
        for project in sorted(set(self.served) - set(self._homes)):
            await self._stop(project)
        for project, home in sorted(self._homes.items()):
            for key in sorted(k for k in self._pools() if pool_owner(k) == project):
                version = for_project(self._builtin, project, home, served_pool(key), self._settings())
                if project not in self.served:
                    await self._start(version)
                if project in self.served and key not in self.on_pools:
                    await self._start_pool(version)
        await self._workers.reconcile(list(self.served.values()))
        await self._pool_workers.reconcile(list(self.on_pools.values()))
        for project in sorted(self._unset & set(self.served)):
            await self._make_current(self.served[project])

    async def _start(self, version: ProjectWorkflows) -> None:
        try:
            self._record(version)  # first: no run is pinned to a version its generation does not know
            await self._workers.start(version)
        except Exception:
            log.exception("builtin_workers_not_started", project=version.project)
            return
        self.served[version.project] = version
        self._unset.add(version.project)
        await self._make_current(version)
        log.info("builtin_served", project=version.project, version=version.version)

    async def _start_pool(self, version: ProjectWorkflows) -> None:
        try:
            await self._pool_workers.start(version)
        except Exception:
            log.exception("builtin_workers_not_started", project=version.project, pool=version.pool.name)
            return
        self.on_pools[version.pool.name] = version
        log.info("builtin_pool_served", project=version.project, pool=version.pool.name)

    async def _make_current(self, version: ProjectWorkflows) -> None:
        """Make the version current in its project's namespace, by the newest generation alone; tried each sync."""
        if not self._current():
            return
        try:
            await self._report(version)
            await set_current_version(self._clients.of(version.project), version)
        except Exception:  # its workers poll still: the next sync tries again
            log.exception("builtin_version_not_current", project=version.project, version=version.version)
            return
        self._unset.discard(version.project)

    async def aclose(self) -> None:
        """Stop every project's built-in workers (gracefully, as at shutdown)."""
        self.served.clear()
        self.on_pools.clear()
        await self._pool_workers.aclose()
        await self._workers.aclose()

    async def _stop(self, project: str) -> None:
        for key in [k for k, v in self.on_pools.items() if v.project == project]:
            await self._pool_workers.stop(self.on_pools.pop(key))
        self._unset.discard(project)
        await self._workers.stop(self.served.pop(project))
        log.info("builtin_stopped", project=project)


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

    Seen at once: each project it loaded at its start, or refused after its `project.yaml` read, and each its
    generation recorded, whose open runs are pinned to them even while that file does not read.
    """
    try:
        builtin = await load_builtin(factory, settings)
    except WorkflowLoadError as exc:
        log.exception("builtin_workflows_not_loaded", factory=factory, error=str(exc))
        builtin = None
    current = BuiltinVersions(
        builtin,
        WorkerStacks(workers.run),
        WorkerStacks(workers.run_pool, key=pool_stack_key),
        workers.clients,
        settings=lambda: pools.settings,  # as last read: a pool's entry may change while it runs
        pools=lambda: list(pools.served),
        current=lambda: still_newest(settings, served),
        record=lambda version: record_builtin(settings, served.generation, version),
        report=partial(report_needs, workers.http, settings.api_url),
    )
    names = {version.project for version in served.projects}
    names |= {item.project for item in served.refused if item.project is not None and item.pool}
    if served.generation is not None:
        names |= set(generations.read(generations.generations_dir(settings.data_dir), served.generation).builtins)
    for ref in refs:
        if ref.name in names:
            current.seen(ref.name, ref.home)
    return current
