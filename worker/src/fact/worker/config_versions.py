"""
New project config versions while the worker runs: load each one beside the old, drain the old one, then stop it.

Every `worker.config_poll_seconds` the worker asks each registered project's home for its default branch's SHA
(`git ls-remote`). When the SHA moved, it first reads that commit's `.fact/` tree hash in the current version's clone
(`VersionOps.tree`): the same tree (a commit outside `.fact/`) keeps the version as it is, and nothing is loaded.
Otherwise it loads that version (`loader.load_project`: checkout, `fact.sdk.check`, sandbox images). A new one starts
its Temporal workers in this process under its own build id and is made current, so new runs go to it; the old one
becomes draining: its workers keep polling until Temporal reports no run pinned to it
(`deployments.version_drained`), then stop. A project with no current version (refused at start) is watched too: its
first version that loads is made current, and its `incompatible` record cleared. Each round reads the project
registry again (`VersionOps.homes`), so a project created since the start is watched, and loaded, from then on, and
a project it no longer lists (deleted) is dropped: its versions' workers stop that round, then `VersionOps.drop`
removes what the worker kept of it (its Temporal deployment, its pins), tried again every round until it succeeds.
What the worker still keeps on disk (`VersionOps.kept`: its pins, its generation record) is read each round too, so a
removal a restart cut short, or a project deleted while the worker was down, is dropped all the same. Nothing drains: the API refuses to delete a project while one of its runs is open.
A version that fails to load (or cannot be made current) is refused: the current one stays. One that fails its check
(`IncompatibleProjectError`: `fact.sdk.check`, its `fact` range included) is not tried again, the next commit is, and
one `error` notification says why. Any other failure (a clone that failed, git or the file system, Docker stopped) is
transient: it is logged and tried again every round, and notified only once the same SHA failed
`TRANSIENT_ROUNDS` rounds in a row. No error ends the watch: a round that fails is logged and the next one runs. A
home moving back to a draining version makes that one current again. Only the worker that makes its versions current
watches, and it asks again each round (`watch`: a generation's worker stops once a newer generation is recorded, so
older generations only drain and never race on the same clones); a generation's worker records each swap and each
drained version (`generation.record_replaced`, `record_drained`), so after a restart it serves its draining versions
again. A new fact version still needs `fact use` and a new generation. The factory project is never watched: its
`.fact/` is the factory's own (`factory_loader.py`), so its new version comes only with a new generation.
"""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager, AsyncExitStack
from dataclasses import dataclass

from fact.core.factory_project import is_factory
from fact.core.logging import get_logger
from fact.worker.generation import Refused
from fact.worker.loader import IncompatibleProjectError, ProjectWorkflows

log = get_logger(__name__)

TRANSIENT_ROUNDS = 3  # rounds in a row the same SHA fails transiently before it is notified


@dataclass(frozen=True)
class VersionOps:
    """What the manager does to the outside world, one callable each, so a test can stand in for Temporal and git."""

    start: Callable[[ProjectWorkflows], AbstractAsyncContextManager[object]]  # run the version's Temporal workers
    head: Callable[[str], Awaitable[str]]  # a home's default-branch SHA now
    tree: Callable[
        [ProjectWorkflows, str], Awaitable[str]
    ]  # the `.fact/` tree hash at a SHA, read in a version's clone
    load: Callable[[str, str, str], Awaitable[ProjectWorkflows]]  # load (and check) a project, home, at a SHA
    make_current: Callable[[ProjectWorkflows], Awaitable[None]]
    drained: Callable[[ProjectWorkflows], Awaitable[bool]]  # no run is pinned to the version any more
    refused: Callable[[Refused], Awaitable[None]]  # send the `error` notification
    replaced: Callable[[ProjectWorkflows | None, ProjectWorkflows], None]  # record (old, or None for a first, new)
    forgot: Callable[[ProjectWorkflows], None]  # record a drained version gone
    homes: Callable[[], Awaitable[dict[str, str]]] | None = None  # every registered project's home, read now
    drop: Callable[[str], Awaitable[None]] | None = None  # remove what is kept of a deleted project; raise to retry
    kept: Callable[[], Awaitable[set[str]]] | None = None  # the projects the worker still keeps something of on disk


class ConfigVersions:
    """The versions this process serves: one current per project, plus the draining ones, each with its workers."""

    def __init__(self, ops: VersionOps, *, watch: Callable[[], bool]) -> None:
        self._ops, self._watch = ops, watch  # asked each round: whether this worker still makes its versions current
        self.current: dict[str, ProjectWorkflows] = {}  # project name to its current version
        self.draining: dict[str, ProjectWorkflows] = {}  # build id to a version runs are still pinned to
        self._homes: dict[str, str] = {}  # project name to its home, for every project watched
        self._workers: dict[str, AsyncExitStack] = {}  # build id to its running workers
        self._seen: dict[str, str] = {}  # project name to the last home SHA settled (loaded, or failing its check)
        self._notified: dict[str, str] = {}  # project name to the refusal last notified, so a retry notifies once
        self._failures: dict[str, tuple[str | None, int]] = {}  # project name to (SHA, rounds in a row) failing
        self.dropping: set[str] = set()  # deleted projects whose removal is not done yet
        self._watching = True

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
        `refused` at start as incompatible is not loaded again at the same SHA.
        """
        self._homes = {p: h for p, h in (homes or {}).items() if not is_factory(p)}
        for version in current:
            self.current[version.project] = version
            self._seen[version.project] = version.home_sha
            if not is_factory(version.project):
                self._homes[version.project] = version.home
        for item in refused or []:
            if item.incompatible and item.home_sha is not None and item.project not in self.current:
                self._seen[item.project] = item.home_sha
        for version in draining:
            self.draining[version.version] = version
        for version in [*current, *draining]:
            await self._start_workers(version)

    async def _start_workers(self, version: ProjectWorkflows) -> None:
        stack = AsyncExitStack()
        try:
            await stack.enter_async_context(self._ops.start(version))
        except BaseException:
            await stack.aclose()
            raise
        self._workers[version.version] = stack

    async def _stop_workers(self, version: ProjectWorkflows) -> None:
        stack = self._workers.pop(version.version, None)
        if stack is not None:
            await stack.aclose()

    async def aclose(self) -> None:
        """Stop every version's workers (gracefully, as at shutdown)."""
        while self._workers:
            _, stack = self._workers.popitem()
            await stack.aclose()

    async def run(self, interval_s: float) -> None:
        """Watch and drain every `interval_s` until cancelled; a round that fails is logged and the next one runs."""
        while True:
            await asyncio.sleep(interval_s)
            try:
                await self.check()
            except Exception:
                log.exception("config_round_failed")

    async def check(self) -> None:
        """One round: look for a new version of each project (when watching), then stop the drained versions."""
        if self._still_watching():
            await self._read_registry()
            await self._remove_dropped()
            for project, home in list(self._homes.items()):
                try:
                    await self._check_project(project, home)
                except Exception as exc:
                    log.exception("config_check_failed", project=project)
                    await self._transient(Refused(project, f"cannot load its new version: {exc}"))
        await self._drain()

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
        for known in (self._homes, self._seen, self._notified, self._failures):
            known.pop(project, None)
        versions = [v for v in (self.current.pop(project, None), *self.draining.values()) if v and v.project == project]
        for version in versions:
            self.draining.pop(version.version, None)
            try:
                await self._stop_workers(version)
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

    async def _refuse(self, item: Refused) -> None:
        """Send the `error` notification, once per project and refusal however often a retry fails the same way."""
        key = f"{item.home_sha}:{item.sandbox}:{item.error}"
        if self._notified.get(item.project) != key:
            self._notified[item.project] = key
            await self._ops.refused(item)

    async def _transient(self, item: Refused) -> None:
        """Log a failure tried again next round; notify it once the same SHA failed `TRANSIENT_ROUNDS` in a row."""
        sha, rounds = self._failures.get(item.project, (None, 0))
        rounds = rounds + 1 if sha == item.home_sha else 1
        self._failures[item.project] = (item.home_sha, rounds)
        log.warning("config_load_failed", project=item.project, home_sha=item.home_sha, rounds=rounds, error=item.error)
        if rounds >= TRANSIENT_ROUNDS:
            await self._refuse(item)

    async def _check_project(self, project: str, home: str) -> None:
        current = self.current.get(project)
        try:
            sha = await self._ops.head(home)
        except Exception as exc:  # noqa: BLE001 - the home unreachable: asked again next round
            log.warning("config_head_unreadable", project=project, error=str(exc))
            return
        if sha == self._seen.get(project):
            return
        if current is not None and await self._same_tree(current, sha):
            self._seen[project] = sha  # a commit outside `.fact/`: the same version, nothing loaded
            return
        try:
            new = await self._ops.load(project, home, sha)
        except IncompatibleProjectError as exc:  # it fails the check: settled until the next commit
            self._seen[project] = sha
            log.error("config_version_refused", project=project, home_sha=sha, error=str(exc))  # noqa: TRY400
            await self._refuse(_refusal(project, sha, exc))
            return
        except Exception as exc:  # noqa: BLE001 - transient (clone, git, OS, Docker): tried again next round
            await self._transient(_refusal(project, sha, exc))
            return
        self._seen[project] = sha
        self._failures.pop(project, None)
        if current is None and not new.workflows:
            log.warning("no_workflows", project=project, home_sha=sha)
        elif current is None or new.version != current.version:
            await self._swap(current, new)

    async def _same_tree(self, current: ProjectWorkflows, sha: str) -> bool:
        """Return whether `.fact/` at `sha` is the current version's; False when unreadable (the load then says why)."""
        try:
            return await self._ops.tree(current, sha) == current.config_version
        except Exception as exc:  # noqa: BLE001
            log.warning("config_tree_unreadable", project=current.project, home_sha=sha, error=str(exc))
            return False

    async def _swap(self, old: ProjectWorkflows | None, new: ProjectWorkflows) -> None:
        """Make `new` current with its own workers (a draining one's again), and drain `old`."""
        again = self.draining.pop(new.version, None)
        try:
            if again is None:
                await self._start_workers(new)
            await self._ops.make_current(new)
        except Exception as exc:
            log.exception("config_version_not_current", project=new.project, version=new.version)
            if again is None:
                await self._stop_workers(new)
            else:
                self.draining[new.version] = again
            self._seen.pop(new.project, None)  # tried again next round
            await self._transient(Refused(new.project, f"cannot make it current: {exc}", new.home_sha))
            return
        self.current[new.project] = again or new
        if old is not None:
            self.draining[old.version] = old
        self._notified.pop(new.project, None)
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
                await self._stop_workers(version)
                try:
                    self._ops.forgot(version)
                except Exception:  # its record stays: a restart loads it, finds it drained and stops it again
                    log.exception("drained_not_recorded", project=version.project, version=version.version)
                log.info("config_version_drained", project=version.project, version=version.version)


def _refusal(project: str, sha: str, exc: Exception) -> Refused:
    sandbox = getattr(exc, "sandbox", None)
    return Refused(project, str(exc), sha, sandbox)
