"""
New project config versions while the worker runs: load each one beside the old, drain the old one, then stop it.

Every `worker.config_poll_seconds` (at once when `woken`) the worker asks each registered project's home for its default
branch's SHA (`git ls-remote`; with GitHub webhooks on, the head a `push` recorded, asked only as a fallback:
`config_heads.py`). When the SHA moved, it reads that commit's `.fact/` tree hash in the current version's clone
(`VersionOps.tree`): the same tree (a commit outside `.fact/`) keeps the version, nothing loaded. Otherwise it loads
that version (`loader.load_project`), starts its Temporal workers under its own build id and makes it current; the old
one drains: its workers poll until Temporal reports no run pinned to it (`deployments.version_drained`), then stop. A
project with no current version (refused at start) is watched too, its `incompatible` record cleared once one loads.
Each round reads the registry again (`VersionOps.homes`): a project created since is loaded, one deleted is dropped
(its workers stop, then `VersionOps.drop` removes a runner's pins of it, tried every round until it succeeds), as is
one the worker still keeps on disk (`VersionOps.kept`) without the registry listing it. Nothing drains: the API
refuses to delete a project while one of its runs is open.
A version that fails to load (or cannot be made current) is refused (`load_errors.Refused`, by where its fix is made):
the current one stays. What a commit settles (`project`, `factory`) is not tried again before the next commit and is
notified at once, as is `access`; a `machine` failure is retried every round and notified once it lasts; a factory
problem is resolved once no project fails on it, a previous process's after the first round (`refusal_book.py`).
Each round first runs `VersionOps.before_round` (a runner's `docker info`). No error ends the watch. A home moving
back to a draining version makes that one current again. Only the worker that makes its versions current watches, and
it asks again each round (`watch`: a generation's worker stops once a newer generation is recorded, so older
generations only drain and never race on the same clones); a generation's worker records each swap and each drained
version (`generation_records.record_replaced`, `record_drained`), so after a restart it serves its draining versions again.
Workers are kept per (project, build id) (`version_stacks.py`); a version clashing with another project's served one
(home or build id) is refused before any starts, and each round starts again those of a served version that has none.
A project extending a repository base (`extends: {repo, ref}`, `fact.worker.bases`) is settled at its home SHA and
its base's SHA together: each round asks the base's ref once (`VersionOps.base`, one `ls-remote` per base and round
whatever the number of projects naming it, `VersionOps.new_round`), and a base moving loads a new version of every
project extending it, checked and made current like a home commit, the old one draining; `stock` moves only with the
generation. A new fact version still needs `fact use` and a new generation. The factory project is never watched: its `.fact/` is
the factory's own (`factory_loader.py`), so its new version comes only with a new generation.
"""

from collections.abc import Callable

from fact.core.factory_project import is_factory
from fact.core.logging import get_logger
from fact.core.refusals import RefusalClass
from fact.worker.generation import Refused, check_duplicates
from fact.worker.load_errors import refused_of
from fact.worker.loader import ProjectWorkflows
from fact.worker.refusal_book import RefusalBook
from fact.worker.version_ops import VersionOps, base_sha_of, pin
from fact.worker.version_stacks import WorkerStacks
from fact.worker.wake import Wake

log = get_logger(__name__)


class ConfigVersions:
    """The versions this process serves: one current per project, plus the draining ones, each with its workers."""

    def __init__(self, ops: VersionOps, *, watch: Callable[[], bool]) -> None:
        self._ops, self._watch = ops, watch  # asked each round: whether this worker still makes its versions current
        self.current: dict[str, ProjectWorkflows] = {}  # project name to its current version
        self.draining: dict[str, ProjectWorkflows] = {}  # build id to a version runs are still pinned to
        self._homes: dict[str, str] = {}  # project name to its home, for every project watched
        self._workers = WorkerStacks(ops.start)  # (project, build id) to its running workers
        self._seen: dict[str, str] = {}  # project name to the last home SHA settled (loaded, or failing its check)
        self._refusals = RefusalBook(ops.refused, ops.key, ops.resolve, ops.sweep)
        self.dropping: set[str] = set()  # deleted projects whose removal is not done yet
        self._watching = True
        self.woken = Wake()  # set: the next round runs now (a runner's pool joined: its project loaded at once)

    async def start(
        self,
        current: list[ProjectWorkflows],
        draining: list[ProjectWorkflows],
        homes: dict[str, str] | None = None,
        refused: list[Refused] | None = None,
    ) -> None:
        """
        Start the workers of the versions loaded at start; the caller makes the current ones current.

        `homes` maps every registered project to its home, so one without a current version is watched too; one
        `refused` at start by what a commit settles is not loaded again at the same SHA. Every refusal but a `machine`
        one is notified now; those are retried by the rounds, and notified once they last.
        """
        self._homes = {p: h for p, h in (homes or {}).items() if not is_factory(p)}
        for version in current:
            self.current[version.project] = version
            self._seen[version.project] = pin(version.home_sha, base_sha_of(version))
            if not is_factory(version.project):
                self._homes[version.project] = version.home
        for item in refused or []:
            if item.project is None or item.project in self.current:
                continue
            if item.settled and item.home_sha is not None:
                self._seen[item.project] = item.home_sha
                self._refusals.settle(item)
            if item.refusal_class != RefusalClass.MACHINE:
                await self._refusals.refuse(item)
        for version in draining:
            self.draining[version.version] = version
        for version in [*current, *draining]:
            await self._workers.start(version)

    def _served(self, but: str) -> list[ProjectWorkflows]:
        """Every version served (current or draining) of another project than `but`."""
        return [v for v in (*self.current.values(), *self.draining.values()) if v.project != but]

    async def aclose(self) -> None:
        """Stop every version's workers (gracefully, as at shutdown)."""
        await self._workers.aclose()

    async def run(self, interval_s: float) -> None:
        """Watch and drain every `interval_s`, or once woken, until canceled; a failed round is logged, the next runs."""
        while True:
            await self.woken.sleep(interval_s)
            try:
                await self.check()
            except Exception:
                log.exception("config_round_failed")

    async def check(self) -> None:
        """One round: look for each project's new version (when watching), stop the drained, restart the lost."""
        if self._ops.before_round is not None:
            try:
                await self._ops.before_round()
            except Exception:
                log.exception("machine_check_failed")
        if self._still_watching():
            if self._ops.new_round is not None:
                self._ops.new_round()
            await self._read_registry()
            await self._remove_dropped()
            for project, home in list(self._homes.items()):
                try:
                    await self._check_project(project, home)
                except Exception as exc:
                    log.exception("config_check_failed", project=project)
                    failure = RuntimeError(f"cannot load its new version: {exc}")
                    await self._refusals.transient(refused_of(project, failure))
            await self._refusals.round_done()
        await self._drain()
        await self._workers.reconcile([*self.current.values(), *self.draining.values()])

    def _still_watching(self) -> bool:
        watching = self._watch()
        if self._watching and not watching:
            log.info("config_watch_stopped")  # a newer generation watches now: this one only drains
        self._watching = watching
        return watching

    async def _read_registry(self) -> None:
        """Watch the projects registered since the last round, drop those deleted; an unreadable registry waits."""
        if self._ops.homes is None:
            return
        try:
            # read before the registry, so a project registered (and pinned) meanwhile is never taken for a deleted one
            kept = await self._ops.kept() if self._ops.kept is not None else set()
            homes = await self._ops.homes()
        except Exception as exc:  # noqa: BLE001 - the API restarting: asked again next round
            log.warning("project_registry_unreadable", error=str(exc))
            return
        for project, home in homes.items():
            if project not in self._homes and not is_factory(project):
                log.info("project_registered", project=project, home=home)
                self._homes[project] = home
                self.dropping.discard(project)  # registered again: nothing more to remove
        for project in sorted((set(self._homes) | kept) - homes.keys()):
            if project in self._homes or project not in self.dropping:  # a leftover: dropped before a restart
                await self._drop(project)

    async def _drop(self, project: str) -> None:
        """Stop serving a project the registry no longer lists: stop its versions' workers, then forget it."""
        log.info("project_unregistered", project=project)
        for known in (self._homes, self._seen):
            known.pop(project, None)
        await self._refusals.forget(project)  # a factory problem it alone hit is resolved
        versions = [v for v in (self.current.pop(project, None), *self.draining.values()) if v and v.project == project]
        for version in versions:
            self.draining.pop(version.version, None)
            try:
                await self._workers.stop(version)
            except Exception:
                log.exception("dropped_workers_not_stopped", project=project, version=version.version)
        if self._ops.drop is not None:
            self.dropping.add(project)

    async def _remove_dropped(self) -> None:
        """Remove what is kept of each dropped project; a failure is logged and tried again next round."""
        drop = self._ops.drop
        for project in sorted(self.dropping) if drop is not None else []:
            try:
                await drop(project)
            except Exception as exc:  # noqa: BLE001 - Temporal refusing (pollers), a file held: next round
                log.warning("project_removal_failed", project=project, error=str(exc))
                continue
            self.dropping.discard(project)
            log.info("project_removed", project=project)

    async def _check_project(self, project: str, home: str) -> None:
        current = self.current.get(project)
        try:
            sha = await self._ops.head(home)
        except Exception as exc:  # noqa: BLE001 - the home unreachable: asked again next round
            log.warning("config_head_unreadable", project=project, error=str(exc))
            await self._failed(refused_of(project, exc))
            return
        try:
            base = await self._ops.base(project) if self._ops.base is not None else None
        except Exception as exc:  # noqa: BLE001 - its base out of reach: the current version stays, asked again
            log.warning("config_base_unreadable", project=project, error=str(exc))
            await self._failed(refused_of(project, exc, sha))
            return
        settled_at = pin(sha, base)
        if settled_at == self._seen.get(project):  # settled: only what its SHA's refusal is about stays open
            await self._refusals.passed(project, settled=True)
            return
        if current is not None and base == base_sha_of(current) and await self._same_tree(current, sha):
            self._seen[project] = settled_at  # a commit outside `.fact/`: the same version, nothing loaded
            await self._refusals.loaded(project)
            return
        try:
            new = await self._ops.load(project, home, sha)
            check_duplicates(self._served(project), new)  # never two pollers on one queue and build id
        except Exception as exc:  # noqa: BLE001 - classified: settled until the next commit, or tried again
            item = refused_of(project, exc, sha)
            await self._failed(item)
            if item.settled and item.home_sha is not None:  # settled at its home SHA and the base it was tried on
                self._seen[project] = await self._pin_now(project, sha)
            return
        self._seen[project] = pin(sha, base_sha_of(new))
        await self._refusals.loaded(project)
        if current is None and not new.workflows:
            log.warning("no_workflows", project=project, home_sha=sha)
        elif current is None or new.version != current.version:
            await self._swap(current, new)

    async def _failed(self, item: Refused) -> None:
        """Refuse a version by class: settled at once till its next commit, `access` at once, `machine` if it lasts."""
        if item.settled and item.home_sha is not None:
            self._seen[item.project or ""] = item.home_sha
            self._refusals.settle(item)
            log.error("config_version_refused", project=item.project, home_sha=item.home_sha, error=item.error)
            await self._refusals.refuse(item)
            await self._refusals.passed(item.project or "", settled=True)
        elif item.refusal_class == RefusalClass.MACHINE:
            await self._refusals.transient(item)
        else:
            log.error("config_version_refused", project=item.project, home_sha=item.home_sha, error=item.error)
            await self._refusals.refuse(item)

    async def _pin_now(self, project: str, sha: str) -> str:
        """Return the pin of `sha` on the project's repository base as the load just named it (its round's head)."""
        try:
            return pin(sha, await self._ops.base(project) if self._ops.base is not None else None)
        except Exception:  # noqa: BLE001 - unreadable now: settled at the home SHA alone
            return sha

    async def _same_tree(self, current: ProjectWorkflows, sha: str) -> bool:
        """Return whether `.fact/` at `sha` is the current version's; False when unreadable (the load then says why)."""
        try:
            return await self._ops.tree(current, sha) == current.fact_tree
        except Exception as exc:  # noqa: BLE001
            log.warning("config_tree_unreadable", project=current.project, home_sha=sha, error=str(exc))
            return False

    async def _swap(self, old: ProjectWorkflows | None, new: ProjectWorkflows) -> None:
        """Make `new` current with its own workers (a draining one's again), and drain `old`."""
        check_duplicates(self._served(new.project), new)  # before any worker starts
        again = self.draining.pop(new.version, None)
        started = False
        try:
            if again is None:
                await self._workers.start(new)
                started = True
            await self._ops.make_current(new)
        except Exception as exc:
            log.exception("config_version_not_current", project=new.project, version=new.version)
            if again is not None:
                self.draining[new.version] = again
            elif started:
                await self._workers.stop(new)  # this project's stack only: never another's sharing its build id
            self._seen.pop(new.project, None)  # tried again next round
            await self._refusals.transient(Refused(new.project, f"cannot make it current: {exc}", new.home_sha))
            return
        self.current[new.project] = again or new
        if old is not None:
            self.draining[old.version] = old
        self._refusals.current(new.project)
        self._ops.replaced(old, again or new)
        draining = None if old is None else old.version
        log.info("config_version_loaded", project=new.project, version=new.version, draining=draining)

    async def _drain(self) -> None:
        for version in list(self.draining.values()):
            try:
                drained = await self._ops.drained(version)
            except Exception:  # noqa: BLE001 - Temporal unreachable: asked again next round
                log.warning("drainage_unknown", project=version.project, version=version.version)
                continue
            if drained and self.draining.pop(version.version, None) is not None:
                await self._workers.stop(version)
                try:
                    self._ops.forgot(version)
                except Exception:  # its record stays: a restart loads it, finds it drained and stops it again
                    log.exception("drained_not_recorded", project=version.project, version=version.version)
                log.info("config_version_drained", project=version.project, version=version.version)
