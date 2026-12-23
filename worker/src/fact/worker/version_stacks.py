"""
The Temporal workers of each version a process serves: one stack per (project, build id), never per build id alone.

Two projects can share a build id (the same factory SHA and `.fact/` tree, a home registered twice): keyed by build id
alone, stopping one's workers would stop the other's, and its runs would wait forever with no poller. `reconcile`
starts again the workers of a version served without any (`config_versions.py` calls it each round).

A fatal worker error (Temporal refusing its namespace) cancels the task that entered the worker, so each project's
workers are entered in a task of their own (`_OwnTask`): one project's error ends its workers alone, never the process
and the other projects it serves. The factory project's stay in the process's own task: a worker generation that cannot
serve it must not start.
"""

import asyncio
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager, AsyncExitStack

from fact.core.factory_project import is_factory
from fact.core.logging import get_logger
from fact.worker.loader import ProjectWorkflows

log = get_logger(__name__)


def stack_key(version: ProjectWorkflows) -> tuple[str, str]:
    return version.project, version.version


def pool_stack_key(version: ProjectWorkflows) -> tuple[str, str]:
    """Return the key of a version's workers on its pool alone: one stack per pool (`builtin_versions.py`)."""
    return version.project, f"{version.version}@{version.pool.name}"


class _OwnTask:
    """A version's workers, entered and exited in one task of their own: what a fatal error of theirs cancels."""

    def __init__(self, workers: AbstractAsyncContextManager[object], version: ProjectWorkflows) -> None:
        self._workers, self._version = workers, version
        self._ready, self._stop = asyncio.Event(), asyncio.Event()
        self._task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        async with self._workers:
            self._ready.set()
            await self._stop.wait()

    def running(self) -> bool:
        return not self._task.done()

    async def started(self) -> None:
        """Return once the workers are entered; raise what kept them from it."""
        ready = asyncio.create_task(self._ready.wait())
        try:
            await asyncio.wait({self._task, ready}, return_when=asyncio.FIRST_COMPLETED)
        except asyncio.CancelledError:
            self._task.cancel()
            await asyncio.wait({self._task})
            raise
        finally:
            ready.cancel()
        if not self._ready.is_set():
            await self._task
        self._task.add_done_callback(self._ended)

    def _ended(self, task: asyncio.Task[None]) -> None:
        if not task.cancelled() and (exc := task.exception()) is not None:
            project, version = stack_key(self._version)
            log.error("version_workers_failed", project=project, version=version, error=str(exc))

    async def aclose(self) -> None:
        """Stop the workers gracefully; an error they ended with is logged, never raised to who stops them."""
        self._stop.set()
        await asyncio.wait({self._task})


class WorkerStacks:
    """The running workers of each version, keyed by (project, build id) unless `key` says otherwise."""

    def __init__(
        self,
        start: Callable[[ProjectWorkflows], AbstractAsyncContextManager[object]],
        key: Callable[[ProjectWorkflows], tuple[str, str]] = stack_key,
    ) -> None:
        self._start, self._key = start, key
        self._stacks: dict[tuple[str, str], AsyncExitStack | _OwnTask] = {}

    def running(self, version: ProjectWorkflows) -> bool:
        """Return whether this project's version has its workers: started, and not ended by a fatal error since."""
        stack = self._stacks.get(self._key(version))
        return stack.running() if isinstance(stack, _OwnTask) else stack is not None

    def serves(self, project: str) -> bool:
        """Return whether a version of `project` has its workers running: its workflows run here."""
        return any(
            name == project and (not isinstance(stack, _OwnTask) or stack.running())
            for (name, _), stack in self._stacks.items()
        )

    async def start(self, version: ProjectWorkflows) -> None:
        """Start the version's workers; nothing is kept (all closed again) if they fail to start."""
        if not is_factory(version.project):
            own = _OwnTask(self._start(version), version)
            await own.started()
            self._stacks[self._key(version)] = own
            return
        async with AsyncExitStack() as stack:
            await stack.enter_async_context(self._start(version))
            self._stacks[self._key(version)] = stack.pop_all()

    async def stop(self, version: ProjectWorkflows) -> None:
        """Stop this project's version's workers, and only those."""
        stack = self._stacks.pop(self._key(version), None)
        if stack is not None:
            await stack.aclose()

    async def aclose(self) -> None:
        """Stop every version's workers (gracefully, as at shutdown)."""
        while self._stacks:
            _, stack = self._stacks.popitem()
            await stack.aclose()

    async def reconcile(self, served: list[ProjectWorkflows]) -> None:
        """Start again the workers of each served version that has none; a failure is logged, tried next round."""
        for version in served:
            if self.running(version):
                continue
            try:
                await self.start(version)
            except Exception:
                log.exception("version_workers_not_restarted", project=version.project, version=version.version)
                continue
            log.error("version_workers_restarted", project=version.project, version=version.version)
