"""Where a run's container finds what fact mounts for its sessions: `fact-harness`, fact's tools, a harness's login."""

from pathlib import Path
from typing import TYPE_CHECKING

from fact.core.types import WorkspaceHandle
from fact.worker.runners import docker_cli, docker_logins, sandbox_harness

if TYPE_CHECKING:
    from fact.worker.runners.docker import DockerRunner


class DockerMounts:
    """The part of `DockerRunner` that says where they are; `DockerSessions` gives a handle's container (`_target`)."""

    async def fact_harness(self: DockerRunner, handle: WorkspaceHandle, sha: str) -> str | None:
        """Return the installed `fact-harness` of factory SHA `sha` in the run's container; None when it mounts none."""
        container, _ = self._target(handle)
        if not await sandbox_harness.mounted(container, sha):
            return None
        return str(sandbox_harness.EXECUTABLE)

    async def fact_tool(self: DockerRunner, handle: WorkspaceHandle, sha: str, name: str) -> str | None:
        """Return fact's SDK command `name` of factory SHA `sha`, beside the mounted harness; None when none is."""
        container, _ = self._target(handle)
        if not await sandbox_harness.mounted(container, sha):
            return None
        return str(sandbox_harness.BIN / name)

    async def login_file(self: DockerRunner, handle: WorkspaceHandle, login: Path) -> str:
        """Return `login` in the folder the run's container mounts, shared with its user first when it cannot use it."""
        container, _ = self._target(handle)
        await docker_cli.ensure_running(container)
        return await docker_logins.reach(container, login)
