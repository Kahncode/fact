"""
The Temporal workers of each version a process serves: one stack per (project, build id), never per build id alone.

Two projects can share a build id (the same factory SHA and `.fact/` tree, a home registered twice): keyed by build id
alone, stopping one's workers would stop the other's, and its runs would wait forever with no poller. `reconcile`
starts again the workers of a version served without any (`config_versions.py` calls it each round).
"""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager, AsyncExitStack

from fact.core.logging import get_logger
from fact.worker.loader import ProjectWorkflows

log = get_logger(__name__)


def stack_key(version: ProjectWorkflows) -> tuple[str, str]:
    return version.project, version.version


class WorkerStacks:
    """The running workers of each version, keyed by (project, build id)."""

    def __init__(self, start: Callable[[ProjectWorkflows], AbstractAsyncContextManager[object]]) -> None:
        self._start = start
        self._stacks: dict[tuple[str, str], AsyncExitStack] = {}

    def running(self, version: ProjectWorkflows) -> bool:
        """Return whether this project's version has its workers."""
        return stack_key(version) in self._stacks

    async def start(self, version: ProjectWorkflows) -> None:
        """Start the version's workers; nothing is kept (all closed again) if they fail to start."""
        async with AsyncExitStack() as stack:
            await stack.enter_async_context(self._start(version))
            self._stacks[stack_key(version)] = stack.pop_all()

    async def stop(self, version: ProjectWorkflows) -> None:
        """Stop this project's version's workers, and only those."""
        stack = self._stacks.pop(stack_key(version), None)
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
