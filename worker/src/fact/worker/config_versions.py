"""
New project config versions while the worker runs: load each one beside the old, drain the old one, then stop it.

Every `worker.config_poll_seconds` the worker asks each served project's home for its default branch's SHA
(`git ls-remote`). When the SHA moved, it loads that version (`loader.load_project`: checkout, `fact.sdk.check`,
sandbox images). The same `.fact/` tree (a commit outside it) keeps the version as it is. A new one starts its
Temporal workers in this process under its own build id and is made current, so new runs go to it; the old one becomes
draining: its workers keep polling until Temporal reports no run pinned to it (`deployments.version_drained`), then
stop. A version that fails to load (or cannot be made current) is refused: the current one stays, and an `error`
notification says why; that SHA is not tried again, the next commit is. A home moving back to a draining version makes
that one current again. Only a worker that makes its versions current watches (an older generation only drains); a
generation's worker records each swap and each drained version (`generation.record_replaced`, `record_drained`), so
after a restart it serves its draining versions again. A new fact version still needs `fact use` and a new generation.
"""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager, AsyncExitStack
from dataclasses import dataclass

from fact.core.logging import get_logger
from fact.worker.generation import Refused
from fact.worker.loader import ProjectWorkflows, WorkflowLoadError
from fact.worker.runners import RunnerError

log = get_logger(__name__)

LOAD_ERRORS = (WorkflowLoadError, RunnerError)


@dataclass(frozen=True)
class VersionOps:
    """What the manager does to the outside world, one callable each, so a test can stand in for Temporal and git."""

    start: Callable[[ProjectWorkflows], AbstractAsyncContextManager[object]]  # run the version's Temporal workers
    head: Callable[[ProjectWorkflows], Awaitable[str]]  # the home's default-branch SHA now
    load: Callable[[ProjectWorkflows, str], Awaitable[ProjectWorkflows]]  # load (and check) the project at a SHA
    make_current: Callable[[ProjectWorkflows], Awaitable[None]]
    drained: Callable[[ProjectWorkflows], Awaitable[bool]]  # no run is pinned to the version any more
    refused: Callable[[Refused], Awaitable[None]]  # send the `error` notification
    replaced: Callable[[ProjectWorkflows, ProjectWorkflows], None]  # record (old, new)
    forgot: Callable[[ProjectWorkflows], None]  # record a drained version gone


class ConfigVersions:
    """The versions this process serves: one current per project, plus the draining ones, each with its workers."""

    def __init__(self, ops: VersionOps, *, watch: bool) -> None:
        self._ops, self._watch = ops, watch
        self.current: dict[str, ProjectWorkflows] = {}  # project name to its current version
        self.draining: dict[str, ProjectWorkflows] = {}  # build id to a version runs are still pinned to
        self._workers: dict[str, AsyncExitStack] = {}  # build id to its running workers
        self._seen: dict[str, str] = {}  # project name to the last home SHA looked at

    async def start(self, current: list[ProjectWorkflows], draining: list[ProjectWorkflows]) -> None:
        """Start the workers of the versions loaded at start; the caller makes the current ones current."""
        for version in current:
            self.current[version.project] = version
            self._seen[version.project] = version.home_sha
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
        """Watch and drain every `interval_s` until cancelled."""
        while True:
            await asyncio.sleep(interval_s)
            await self.check()

    async def check(self) -> None:
        """One round: look for a new version of each project (when watching), then stop the drained versions."""
        if self._watch:
            for project in list(self.current):
                await self._check_project(project)
        await self._drain()

    async def _check_project(self, project: str) -> None:
        current = self.current[project]
        try:
            sha = await self._ops.head(current)
        except LOAD_ERRORS as exc:  # the home unreachable: asked again next round
            log.warning("config_head_unreadable", project=project, error=str(exc))
            return
        if sha == self._seen.get(project):
            return
        self._seen[project] = sha
        try:
            new = await self._ops.load(current, sha)
        except LOAD_ERRORS as exc:
            log.error("config_version_refused", project=project, home_sha=sha, error=str(exc))  # noqa: TRY400
            await self._ops.refused(_refusal(project, sha, exc))
            return
        if new.version == current.version:  # a commit outside `.fact/`: the same version
            return
        await self._swap(current, new)

    async def _swap(self, old: ProjectWorkflows, new: ProjectWorkflows) -> None:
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
            await self._ops.refused(Refused(new.project, f"cannot make it current: {exc}", new.home_sha))
            return
        self.current[new.project] = again or new
        self.draining[old.version] = old
        self._ops.replaced(old, again or new)
        log.info("config_version_loaded", project=new.project, version=new.version, draining=old.version)

    async def _drain(self) -> None:
        for version in list(self.draining.values()):
            try:
                drained = await self._ops.drained(version)
            except Exception:  # noqa: BLE001 - Temporal unreachable: asked again next round
                log.warning("drainage_unknown", project=version.project, version=version.version)
                continue
            if drained and self.draining.pop(version.version, None) is not None:
                await self._stop_workers(version)
                self._ops.forgot(version)
                log.info("config_version_drained", project=version.project, version=version.version)


def _refusal(project: str, sha: str, exc: Exception) -> Refused:
    sandbox = getattr(exc, "sandbox", None)
    return Refused(project, str(exc), sha, sandbox)
