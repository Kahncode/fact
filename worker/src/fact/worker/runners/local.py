"""
Local runner: one full clone per repository in the run's workspace, running as your user.

A light workspace's repositories are local clones of the runner's repository cache (`<data_dir>/repos/cache/`,
`repo_cache`) instead, sharing its objects: a fetch and a local clone, never a fresh clone from GitHub.
"""

import asyncio
import functools
import os
import shutil
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from pathlib import Path, PurePath

import httpx
from fact.core.activity_contract import machine_queue, runner_queue
from fact.core.live_sessions import end_all
from fact.core.logging import get_logger
from fact.core.pools import DEFAULT_POOL
from fact.core.settings import REPO_ROOT, Settings
from fact.core.types import RepoCheckout, WorkspaceHandle, WorkspaceSpec
from fact.worker.run_github import RunGitHub
from fact.worker.runners.base import ExecLine, ExecOutput, FactGit, RunnerCapabilities, RunnerError, clone_overrides
from fact.worker.runners.process import build_env, spawn, stream
from fact.worker.runners.repo_cache import CachedCheckout, cache_name, check_out
from fact.worker.runners.sandbox_tools import host_betterleaks
from fact.worker.runners.workspace_files import (
    SHALLOW_CLONE,
    WORKSPACE_MD,
    check_repos,
    check_run_id,
    folder,
    make_writable_and_retry,
    run_lock,
    write_workspace_md,
)

log = get_logger(__name__)

PROFILE = "local"
GIT_TIMEOUT = 600.0
_GIT_ENV = {"GIT_TERMINAL_PROMPT": "0"}
REPO_CACHE = Path("repos") / "cache"  # under `data_dir`: the repository cache light workspaces clone


def github_url(full_name: str) -> str:
    return f"https://github.com/{full_name}.git"


async def commit_identity(github: RunGitHub | None, settings: Settings) -> tuple[str, str]:
    """Return the App's bot user (fact[bot]), or the settings' fallback without GitHub or when the lookup fails."""
    if github is not None:
        try:
            return await github.identity()  # read once, then cached
        except httpx.HTTPError as exc:
            log.warning("bot_identity_unavailable", error=str(exc) or type(exc).__name__)
    return settings.commit_author_name, settings.commit_author_email


class LocalRunner:
    """
    Implements `Runner`. `remote_url` maps `owner/repo` to a clone URL; tests point it at a local bare repo.

    Each repository is cloned in full into the workspace, so a workspace shares nothing with another: its own
    `.git`, hooks and config. With `github` (the runner's, from the API: `fact.worker.run_github`), clones commit as
    the App's bot user (fact[bot]); otherwise, or if that lookup fails, as `commit_author_name`/`commit_author_email`
    from settings. It mints no token: clones use the host's git credentials, and the push gets its write token from
    `PushActivities`.

    Its handles name `task_queue`, the queue every step on the workspace is sent to: its machine's on its runner
    pool (`runner-<pool>-<machine id>`; `on_pool` makes the same runner for a pool and machine).

    `factory_root` is the checkout of the factory that is running; `prepare` refuses a workspace inside it or inside
    `pinned_dir`, so an agent never edits the code it runs on.

    It keeps no coordination state in memory: a file lock on disk serializes a run's `prepare` and `teardown` across
    worker processes.

    fact's own git commands on its clones (`fact_git`) run the git found on the worker's `PATH` when it starts, by
    that absolute path, with the clone's hooks and the other settings of `clone_overrides` turned off. They keep your
    user's git config, whose credentials reach GitHub for a fetch: here the agent already runs as you.
    """

    def __init__(
        self,
        settings: Settings,
        remote_url: Callable[[str], str] = github_url,
        github: RunGitHub | None = None,
        factory_root: Path = REPO_ROOT,
        task_queue: str = runner_queue(DEFAULT_POOL),
    ) -> None:
        self._settings = settings
        self.task_queue = task_queue
        self.remote_url = remote_url
        self._github = github
        self._factory_root = factory_root
        self.fact_git = FactGit((shutil.which("git") or "git",), clone_overrides(os.devnull))
        self.fact_betterleaks = functools.partial(host_betterleaks, self.fact_git.command[0])  # for the push check

    def on_pool(self, pool: str, machine: str | None = None) -> LocalRunner:
        """Return the same runner for runner pool `pool`: its handles name `runner-<pool>-<machine>` (or `runner-<pool>`)."""
        queue = runner_queue(pool) if machine is None else machine_queue(pool, machine)
        return LocalRunner(self._settings, self.remote_url, self._github, self._factory_root, task_queue=queue)

    def _handle(
        self, run_id: str, root: Path, repos: dict[str, str], branches: dict[str, str] | None = None
    ) -> WorkspaceHandle:
        return WorkspaceHandle(
            run_id=run_id, root=str(root), task_queue=self.task_queue, repos=repos, branches=branches or {}
        )

    def capabilities(self) -> RunnerCapabilities:
        return RunnerCapabilities(name=PROFILE, isolation="none", runs_as_user=True, supports_resume=True)

    def _root(self, run_id: str) -> Path:
        """Return the run folder, derived from the id so a handle can never point teardown elsewhere."""
        check_run_id(run_id)
        return self._settings.workspaces_dir / run_id

    def _refuse_protected(self, root: Path) -> None:
        """Refuse a workspace inside `pinned_dir` or inside the running factory checkout."""
        resolved = root.resolve()
        for name, protected in (("pinned_dir", self._settings.pinned_dir), ("factory checkout", self._factory_root)):
            if resolved.is_relative_to(protected.resolve()):
                msg = f"workspace {resolved} is inside the {name} {protected}; move data_dir out of it"
                raise RunnerError(msg)

    def _validate(self, spec: WorkspaceSpec) -> Path:
        root = self._root(spec.run_id)
        self._refuse_protected(root)
        check_repos(spec)
        return root

    async def prepare(self, spec: WorkspaceSpec) -> WorkspaceHandle:
        """
        Create the run's workspace, or return the one an earlier attempt of this run finished.

        Attempts of one run take turns on the run lock, even in different processes, and `WORKSPACE.md`, renamed
        into place last, marks a finished workspace: a retry never tears down a workspace another attempt returned.
        """
        root = self._validate(spec)
        async with run_lock(root):
            handle = await self._finished_workspace(spec, root)
            if handle is not None:
                log.info("workspace_reused", run_id=spec.run_id, root=str(root), branches=handle.branches)
                return handle
            return await self._prepare(spec, root)

    async def _finished_workspace(self, spec: WorkspaceSpec, root: Path) -> WorkspaceHandle | None:
        """Read back the handle of a workspace an earlier attempt finished; None if there is none."""
        if not (root / WORKSPACE_MD).is_file():
            return None
        repos: dict[str, str] = {}
        branches: dict[str, str] = {}
        for repo in spec.repos:
            clone = root / folder(repo.full_name)
            if not (clone / ".git").exists():
                return None
            try:
                branch = (await self._git("branch", "--show-current", cwd=clone)).strip()
            except RunnerError:
                return None
            if not branch:
                return None
            repos[repo.full_name] = str(clone)
            branches[repo.full_name] = branch
        return self._handle(spec.run_id, root, repos, branches)

    async def _prepare(self, spec: WorkspaceSpec, root: Path) -> WorkspaceHandle:
        await self._remove(root)  # a retry after a crash mid-prepare finds this run's own half-made workspace
        root.mkdir(parents=True, exist_ok=True)  # noqa: ASYNC240 - one directory, instant
        repos: dict[str, str] = {}
        branches: dict[str, str] = {}
        try:
            for repo in spec.repos:
                clone = root / folder(repo.full_name)
                repos[repo.full_name] = str(clone)
                if spec.light:
                    branches[repo.full_name] = await self._worktree(repo, clone, blobless=spec.shallow)
                else:
                    branches[repo.full_name] = await self._clone(repo, clone, shallow=spec.shallow)
            write_workspace_md(root, spec, branches)
        except BaseException:
            await self._remove(root)
            raise
        log.info("workspace_ready", run_id=spec.run_id, root=str(root), repos=list(repos), branches=branches)
        return self._handle(spec.run_id, root, repos, branches)

    async def _clone(self, repo: RepoCheckout, clone: Path, *, shallow: bool = False) -> str:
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

    async def _worktree(self, repo: RepoCheckout, worktree: Path, *, blobless: bool) -> str:
        """Check the task branch out in a clone of the repository cache sharing its objects, after a fetch (`repo_cache`)."""
        cache = self._settings.data_dir / REPO_CACHE / cache_name(repo.full_name)
        cache.parent.mkdir(parents=True, exist_ok=True)

        async def git(args: Sequence[str], cwd: PurePath, *, network: bool = False) -> str:  # noqa: ARG001
            return await self._git(*args, cwd=Path(cwd))  # the host's git credentials, as a clone's

        checkout = CachedCheckout(repo, cache, worktree, self.remote_url(repo.full_name), blobless)
        resumed = await check_out(git, checkout, await commit_identity(self._github, self._settings))
        log.info("repo_cache_cloned", repo=repo.full_name, branch=repo.branch, resumed=resumed, cache=str(cache))
        return repo.branch

    def exec(  # noqa: PLR0913 - options are keyword-only
        self,
        handle: WorkspaceHandle,
        argv: Sequence[str],
        cwd: Path | str | None = None,
        env: Mapping[str, str] | None = None,
        timeout: float | None = None,
        *,
        stdin: bytes | None = None,
        merge_stderr: bool = True,
    ) -> AsyncIterator[ExecOutput]:
        root = Path(handle.root).resolve()
        workdir = (root / cwd).resolve() if cwd else root
        if not workdir.is_relative_to(root):
            msg = f"cwd {str(cwd)!r} is outside the workspace"
            raise RunnerError(msg)
        return self._exec(argv, workdir, env, timeout, stdin, merge_stderr=merge_stderr)

    @staticmethod
    async def _exec(  # noqa: PLR0913
        argv: Sequence[str],
        cwd: Path,
        env: Mapping[str, str] | None,
        timeout: float | None,  # noqa: ASYNC109 - enforced by `stream`
        stdin: bytes | None,
        *,
        merge_stderr: bool,
    ) -> AsyncIterator[ExecOutput]:
        if not argv:
            msg = "argv is empty"
            raise RunnerError(msg)
        proc = await spawn(argv, cwd, build_env(env), pipe_stdin=stdin is not None, merge_stderr=merge_stderr)
        async for item in stream(proc, timeout, stdin=stdin):
            yield item

    async def teardown(self, handle: WorkspaceHandle) -> None:
        root = self._root(handle.run_id)
        async with run_lock(root):
            # a live session's agent outlives the harness that left it (`fact.core.live_sessions`): end it first
            if ended := await asyncio.to_thread(end_all, root):
                log.info("live_sessions_ended", run_id=handle.run_id, pids=ended)
            await self._remove(root)
        log.info("workspace_removed", run_id=handle.run_id)

    async def fact_harness(self, handle: WorkspaceHandle, sha: str) -> str | None:  # noqa: ARG002 - the protocol's
        """None: a `local` runner runs `fact-harness` through `uvx`, from the host's uv cache."""
        return None

    async def _remove(self, root: Path) -> None:
        """Remove the run folder and its clones; the caller holds the run lock."""
        # the rmtree in a thread: a large tree can take minutes, and activities on this loop must heartbeat
        if root.exists():  # noqa: ASYNC240 - one stat, instant
            await asyncio.to_thread(shutil.rmtree, root, onexc=make_writable_and_retry)

    async def _install_lfs(self, clone: Path, *, skip_smudge: bool = False) -> None:
        """Set the clone's LFS filters, even where `git lfs install` never ran; fail saying so without git LFS."""
        skip = ("--skip-smudge",) if skip_smudge else ()  # a light clone downloads no LFS object
        try:
            await self._git("lfs", "install", "--local", *skip, cwd=clone)
        except RunnerError as exc:
            msg = f"git LFS is missing on the worker's host: install it from https://git-lfs.com ({exc})"
            raise RunnerError(msg) from exc

    async def _git_ok(self, *args: str, cwd: Path) -> bool:
        try:
            await self._git(*args, cwd=cwd)
        except RunnerError:
            return False
        return True

    async def _git(self, *args: str, cwd: Path) -> str:
        proc = await spawn(["git", *args], cwd, build_env(_GIT_ENV))
        lines = [item.text async for item in stream(proc, GIT_TIMEOUT) if isinstance(item, ExecLine)]
        out = "\n".join(lines)
        if proc.returncode != 0:
            log.warning("git_failed", args=list(args), exit_code=proc.returncode, output=out)
            msg = f"git {' '.join(args)} failed ({proc.returncode}): {out}"
            raise RunnerError(msg)
        return out
