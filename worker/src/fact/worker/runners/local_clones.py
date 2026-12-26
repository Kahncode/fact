"""
A local run's clones (`fact.worker.runners.local`): cloned in full, or from the runner's repository cache, by host git.

A full clone checks its task branch out from `origin/<branch>` if pushed, else new, with LFS; a light workspace's
repositories are local clones of the repository cache (`<data_dir>/repos/cache/`, `repo_cache`) sharing its objects,
and a dry run's hold only its base SHA's history, fetched from the refreshed cache, with no remote (`dry_clone`).
Clones commit as the App's bot user (`commit_identity`), else as the settings' fallback.
"""

from collections.abc import Sequence
from pathlib import Path, PurePath
from typing import TYPE_CHECKING

import httpx
from fact.core.logging import get_logger
from fact.core.settings import Settings
from fact.core.types import RepoCheckout
from fact.worker.run_github import RunGitHub
from fact.worker.runners.base import ExecLine, RunnerError
from fact.worker.runners.dry_clone import dry_clone
from fact.worker.runners.process import build_env, spawn, stream
from fact.worker.runners.repo_cache import CachedCheckout, HostCache, cache_name, check_out, refresh
from fact.worker.runners.workspace_files import SHALLOW_CLONE, cache_lock

if TYPE_CHECKING:
    from fact.worker.runners.local import LocalRunner

log = get_logger(__name__)

GIT_TIMEOUT = 600.0
_GIT_ENV = {"GIT_TERMINAL_PROMPT": "0"}
REPO_CACHE = Path("repos") / "cache"  # under `data_dir`: the repository cache light workspaces clone


async def commit_identity(github: RunGitHub | None, settings: Settings) -> tuple[str, str]:
    """Return the App's bot user (fact[bot]), or the settings' fallback without GitHub or when the lookup fails."""
    if github is not None:
        try:
            return await github.identity()  # read once, then cached
        except httpx.HTTPError as exc:
            log.warning("bot_identity_unavailable", error=str(exc) or type(exc).__name__)
    return settings.commit_author_name, settings.commit_author_email


class LocalClones:
    """The clones and git of `LocalRunner`, which subclasses it and sets `remote_url`, `_github` and `_settings`."""

    async def _clone(self: LocalRunner, repo: RepoCheckout, clone: Path, *, shallow: bool = False) -> str:
        """
        Clone the repository (LFS included) and check out its task branch: from `origin/<branch>` if pushed, else new.

        The branch is always the task's own: a task has one active run at a time, and a workspace left behind keeps
        its unpushed commits in its own clone. `shallow`: only each branch's tip, its files fetched as they are read, and
        its LFS files left as pointers.
        """
        depth = SHALLOW_CLONE if shallow else ()
        url = self.remote_url(repo.full_name)
        await self._git("clone", "--no-checkout", *depth, url, str(clone), cwd=clone.parent)
        await self._install_lfs(clone, skip_smudge=shallow)  # before the checkout, which then downloads the LFS files
        remote_branch = f"refs/remotes/origin/{repo.branch}"
        resumed = await self._git_ok("rev-parse", "--verify", "--quiet", remote_branch, cwd=clone)
        start = f"origin/{repo.branch}" if resumed else f"origin/{repo.default_branch}"
        await self._git("checkout", "--no-track", "-B", repo.branch, start, cwd=clone)
        name, email = await commit_identity(self._github, self._settings)
        await self._git("config", "user.name", name, cwd=clone)
        await self._git("config", "user.email", email, cwd=clone)
        log.info("repo_cloned", repo=repo.full_name, branch=repo.branch, resumed=resumed)
        return repo.branch

    async def _worktree(self: LocalRunner, repo: RepoCheckout, worktree: Path, *, blobless: bool) -> str:
        """Check the task branch out in a clone of the repository cache sharing its objects, after a fetch (`repo_cache`)."""
        cache = self._settings.data_dir / REPO_CACHE / cache_name(repo.full_name)
        cache.parent.mkdir(parents=True, exist_ok=True)

        async def git(args: Sequence[str], cwd: PurePath, *, network: bool = False) -> str:  # noqa: ARG001
            return await self._git(*args, cwd=Path(cwd))  # the host's git credentials, as a clone's

        checkout = CachedCheckout(repo, cache, worktree, self.remote_url(repo.full_name), blobless)
        resumed = await check_out(git, checkout, await commit_identity(self._github, self._settings))
        log.info("repo_cache_cloned", repo=repo.full_name, branch=repo.branch, resumed=resumed, cache=str(cache))
        return repo.branch

    async def _dry_worktree(self: LocalRunner, repo: RepoCheckout, worktree: Path) -> str:
        """Refresh the repository cache, then clone only its base SHA's history, with no remote (`dry_clone`)."""
        cache = self._settings.data_dir / REPO_CACHE / cache_name(repo.full_name)
        cache.parent.mkdir(parents=True, exist_ok=True)

        async def git(args: Sequence[str], cwd: PurePath, *, network: bool = False) -> str:  # noqa: ARG001
            return await self._git(*args, cwd=Path(cwd))  # the host's git credentials, for the cache's refresh

        checkout = CachedCheckout(repo, cache, worktree, self.remote_url(repo.full_name))
        async with cache_lock(cache):
            await refresh(HostCache(git), checkout)
            await dry_clone(git, checkout, await commit_identity(self._github, self._settings))
        log.info("repo_dry_cloned", repo=repo.full_name, branch=repo.branch, base=repo.base_sha)
        return repo.branch

    async def _install_lfs(self: LocalRunner, clone: Path, *, skip_smudge: bool = False) -> None:
        """Set the clone's LFS filters, even where `git lfs install` never ran; fail saying so without git LFS."""
        skip = ("--skip-smudge",) if skip_smudge else ()  # a light clone downloads no LFS object
        try:
            await self._git("lfs", "install", "--local", *skip, cwd=clone)
        except RunnerError as exc:
            msg = f"git LFS is missing on the worker's host: install it from https://git-lfs.com ({exc})"
            raise RunnerError(msg) from exc

    async def _git_ok(self: LocalRunner, *args: str, cwd: Path) -> bool:
        try:
            await self._git(*args, cwd=cwd)
        except RunnerError:
            return False
        return True

    async def _git(self: LocalRunner, *args: str, cwd: Path) -> str:
        proc = await spawn(["git", *args], cwd, build_env(_GIT_ENV))
        lines = [item.text async for item in stream(proc, GIT_TIMEOUT) if isinstance(item, ExecLine)]
        out = "\n".join(lines)
        if proc.returncode != 0:
            log.warning("git_failed", args=list(args), exit_code=proc.returncode, output=out)
            msg = f"git {' '.join(args)} failed ({proc.returncode}): {out}"
            raise RunnerError(msg)
        return out
