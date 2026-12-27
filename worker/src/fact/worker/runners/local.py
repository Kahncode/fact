"""
Local runner: one full clone per repository in the run's workspace, running as your user.

A light workspace's repositories are local clones of the runner's repository cache (`<data_dir>/repos/cache/`,
`repo_cache`) instead, sharing its objects: a fetch and a local clone, never a fresh clone from GitHub.
"""

import asyncio
import functools
import os
import shutil
import sysconfig
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from pathlib import Path

from fact.core.activity_contract import machine_queue, runner_queue
from fact.core.light_sandbox import SESSION_MARKER
from fact.core.live_sessions import end_all
from fact.core.logging import get_logger
from fact.core.pools import DEFAULT_POOL
from fact.core.settings import REPO_ROOT, Settings
from fact.core.types import WorkspaceHandle, WorkspaceSpec
from fact.worker.run_github import RunGitHub
from fact.worker.runners.base import (
    ExecOutput,
    FactBetterleaks,
    FactGit,
    RunnerCapabilities,
    RunnerError,
    clone_overrides,
)
from fact.worker.runners.local_clones import LocalClones
from fact.worker.runners.process import build_env, spawn, stream
from fact.worker.runners.sandbox_tools import host_betterleaks
from fact.worker.runners.workspace_files import (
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


def github_url(full_name: str) -> str:
    return f"https://github.com/{full_name}.git"


class LocalRunner(LocalClones):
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
        self.fact_sh = shutil.which("sh") or "sh"  # unused so far: fact reads and writes local files directly
        self.fact_betterleaks: Callable[[], FactBetterleaks] = functools.partial(
            host_betterleaks, self.fact_git.command[0]
        )  # for the push check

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
        return self._handle(spec.run_id, root, repos, branches).model_copy(update={"dry": spec.dry})

    async def _prepare(self, spec: WorkspaceSpec, root: Path) -> WorkspaceHandle:
        await self._remove(root)  # a retry after a crash mid-prepare finds this run's own half-made workspace
        root.mkdir(parents=True, exist_ok=True)  # noqa: ASYNC240 - one directory, instant
        if spec.chat:  # a chat's session folder: removed at every end of its run, and by a runner that starts after it
            (root / SESSION_MARKER).touch()
        repos: dict[str, str] = {}
        branches: dict[str, str] = {}
        try:
            for repo in spec.repos:
                clone = root / folder(repo.full_name)
                repos[repo.full_name] = str(clone)
                if spec.dry:
                    branches[repo.full_name] = await self._dry_worktree(repo, clone)
                elif spec.light:
                    branches[repo.full_name] = await self._worktree(repo, clone, blobless=spec.shallow)
                else:
                    branches[repo.full_name] = await self._clone(repo, clone, shallow=spec.shallow)
            write_workspace_md(root, spec, branches)
        except BaseException:
            await self._remove(root)
            raise
        log.info("workspace_ready", run_id=spec.run_id, root=str(root), repos=list(repos), branches=branches)
        return self._handle(spec.run_id, root, repos, branches).model_copy(update={"dry": spec.dry})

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
        grace: float = 0.0,
    ) -> AsyncIterator[ExecOutput]:
        root = Path(handle.root).resolve()
        workdir = (root / cwd).resolve() if cwd else root
        if not workdir.is_relative_to(root):
            msg = f"cwd {str(cwd)!r} is outside the workspace"
            raise RunnerError(msg)
        return self._exec(argv, workdir, env, timeout, stdin, merge_stderr=merge_stderr, grace=grace)

    @staticmethod
    async def _exec(  # noqa: PLR0913
        argv: Sequence[str],
        cwd: Path,
        env: Mapping[str, str] | None,
        timeout: float | None,  # noqa: ASYNC109 - enforced by `stream`
        stdin: bytes | None,
        *,
        merge_stderr: bool,
        grace: float,
    ) -> AsyncIterator[ExecOutput]:
        if not argv:
            msg = "argv is empty"
            raise RunnerError(msg)
        proc = await spawn(argv, cwd, build_env(env), pipe_stdin=stdin is not None, merge_stderr=merge_stderr)
        async for item in stream(proc, timeout, stdin=stdin, grace=grace):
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

    async def fact_tool(self, handle: WorkspaceHandle, sha: str, name: str) -> str | None:  # noqa: ARG002 - the protocol's
        """
        Return `name` from the worker's own environment, the fact version it runs, or None when it is not there.

        The runner's version venv holds `fact-sdk` with the worker (`fact.cli.version_venvs`), a checkout its `uv sync`.
        """
        return shutil.which(name, path=sysconfig.get_path("scripts"))

    async def login_file(self, handle: WorkspaceHandle, login: Path) -> str:  # noqa: ARG002 - the protocol's
        """Return the machine's own file: every session runs as its account."""
        return str(login.absolute())  # noqa: ASYNC240 - no I/O but the current folder

    async def _remove(self, root: Path) -> None:
        """Remove the run folder and its clones; the caller holds the run lock."""
        # the rmtree in a thread: a large tree can take minutes, and activities on this loop must heartbeat
        if root.exists():  # noqa: ASYNC240 - one stat, instant
            await asyncio.to_thread(shutil.rmtree, root, onexc=make_writable_and_retry)
