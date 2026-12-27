"""
A run's repositories in its container (`fact.worker.runners.docker`): cloned at prepare, or read back once finished.

Each repository is cloned in full under `/workspace/<repo name>` with a fresh read token per network command, or, for
a light workspace, as a local clone of the read-only repository cache at `/repos` sharing its objects (`repo_cache`).
"""

from collections.abc import Mapping, Sequence
from pathlib import PurePath, PurePosixPath
from typing import TYPE_CHECKING

from fact.core.logging import get_logger
from fact.core.types import RepoCheckout, WorkspaceHandle, WorkspaceSpec
from fact.worker.runners import docker_cache, docker_cli
from fact.worker.runners.base import RunnerError, lfs_hooks
from fact.worker.runners.docker_cli import WORKSPACE, container_name
from fact.worker.runners.local_clones import commit_identity
from fact.worker.runners.repo_cache import clone
from fact.worker.runners.workspace_files import SHALLOW_CLONE, WORKSPACE_MD, folder

if TYPE_CHECKING:
    from fact.worker.runners.docker import DockerRunner

log = get_logger(__name__)


class DockerClones:
    """The clones of `DockerRunner`, which subclasses it and runs their git (`_run`, `_git`, `_token_env`)."""

    async def _finished_workspace(
        self: DockerRunner, spec: WorkspaceSpec, container: str, root: PurePosixPath = WORKSPACE
    ) -> WorkspaceHandle | None:
        """
        Read back the handle of a workspace an earlier attempt finished (`WORKSPACE.md` written); None otherwise.

        The run's own container (`root` `/workspace`), or a chat's session folder `root` in its pool's shared one.
        """
        code, _ = await docker_cli.docker(["container", "inspect", "--format", "{{.Id}}", container])
        if code != 0:
            return None
        try:
            await self._run(container, ["test", "-f", str(root / WORKSPACE_MD)], WORKSPACE, {})
            branches = {
                repo.full_name: await self._git(container, ["branch", "--show-current"], root / folder(repo.full_name))
                for repo in spec.repos
            }
        except RunnerError:
            return None
        if not all(branches.values()):
            return None
        shared = None if root == WORKSPACE else container
        return self._handle(spec, branches, root, shared)

    def _handle(
        self: DockerRunner,
        spec: WorkspaceSpec,
        branches: dict[str, str],
        root: PurePosixPath = WORKSPACE,
        container: str | None = None,
    ) -> WorkspaceHandle:
        repos = {repo.full_name: str(root / folder(repo.full_name)) for repo in spec.repos}
        return WorkspaceHandle(
            run_id=spec.run_id, root=str(root), task_queue=self.task_queue, repos=repos, branches=branches
        ).model_copy(update={"job_started_at": self.job_started_at, "container": container, "dry": spec.dry})

    async def _clone(self: DockerRunner, spec: WorkspaceSpec, repo: RepoCheckout, full_names: Sequence[str]) -> str:
        """
        Clone in full (LFS included) and check out the task branch: from `origin/<branch>` if pushed, else new.

        Each network command (the clone, the checkout that downloads LFS objects) gets its own fresh token, so a long
        prepare never outlives the one it started with. A shallow spec clones only each branch's tip, blobless, and
        skips LFS smudging, so its checkout downloads no LFS object.
        """
        run_id, container = spec.run_id, container_name(spec.run_id)
        clone = WORKSPACE / folder(repo.full_name)
        url = self.remote_url(repo.full_name)
        depth = list(SHALLOW_CLONE) if spec.shallow else []
        argv = ["clone", "--no-checkout", *depth, url, str(clone)]
        await self._git(container, argv, WORKSPACE, await self._token_env(run_id, full_names))
        skip = ["--skip-smudge"] if spec.shallow else []  # a light clone leaves LFS files as pointers
        await self._git(container, [*lfs_hooks(clone), "lfs", "install", "--local", *skip], clone)
        remote_branch = f"refs/remotes/origin/{repo.branch}"
        try:
            await self._git(container, ["rev-parse", "--verify", "--quiet", remote_branch], clone)
            resumed = True
        except RunnerError:
            resumed = False
        start = f"origin/{repo.branch}" if resumed else f"origin/{repo.default_branch}"
        checkout = ["checkout", "--no-track", "-B", repo.branch, start]
        await self._git(container, checkout, clone, await self._token_env(run_id, full_names))  # LFS smudges here
        name, email = await commit_identity(self._github, self._settings)
        await self._git(container, ["config", "user.name", name], clone)
        await self._git(container, ["config", "user.email", email], clone)
        log.info("repo_cloned", repo=repo.full_name, branch=repo.branch, resumed=resumed)
        return repo.branch

    async def _worktree(
        self: DockerRunner,
        spec: WorkspaceSpec,
        repo: RepoCheckout,
        blobless: Mapping[str, bool],
        container: str,
        root: PurePosixPath = WORKSPACE,
    ) -> str:
        """Check the task branch out in a clone of the read-only cache at `/repos` sharing its objects (`repo_cache`)."""
        run_id, full_names = spec.run_id, [r.full_name for r in spec.repos]

        async def git(args: Sequence[str], cwd: PurePath, *, network: bool = False) -> str:
            env = await self._token_env(run_id, full_names) if network else {}
            return await self._git(container, args, PurePosixPath(cwd), env)

        identity = await commit_identity(self._github, self._settings)
        checkout = docker_cache.cached_checkout(spec, repo, self.remote_url(repo.full_name), root)
        resumed = await clone(git, checkout, identity, blobless=blobless[repo.full_name])
        log.info("repo_cache_cloned", repo=repo.full_name, branch=repo.branch, resumed=resumed)
        return repo.branch
