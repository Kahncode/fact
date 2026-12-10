"""
Docker runner: one hardened container per run, the workspace on a Docker volume, every repository cloned inside.

No command of a run touches the host's disk: the worker drives the container through the `docker` CLI
(`docker_cli.py`), and `WorkspaceHandle` paths are container paths (`/workspace/<repo name>`). A light workspace's
repositories are local clones of the repository cache volume mounted read-only at `/repos` instead (`repo_cache`),
which fact alone fills and fetches, in a container of its own before the run's starts (`docker_cache`).

GitHub access inside is a `contents: read` installation token for the run's repositories, asked of the API for the run
(`fact.worker.run_github`; reused while fresh) for each command, prepare's network git commands included, and handed
to it in its environment as `GITHUB_TOKEN`; the runner holds no App key. An agent's git reads it through a credential
helper set in the container user's global git config, which holds the helper, never the token; fact's own git never
reads that config (`sandbox_git.FACT_GIT`, `/usr/bin/git` checked to exist at prepare). The check before a push runs
fact's own betterleaks from the tools volume, mounted read-only (`sandbox_tools`). `fact-harness` at the factory SHA
runs from the harness volume, filled once per runner and SHA and mounted read-only (`sandbox_harness`).
"""

from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path, PurePath, PurePosixPath

from fact.core.activity_contract import runner_queue
from fact.core.factory_sha import factory_sha
from fact.core.logging import get_logger
from fact.core.pools import RunnerPoolSettings
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceHandle, WorkspaceSpec
from fact.worker.run_github import RunGitHub
from fact.worker.runners import docker_cache, docker_cli, sandbox_harness, sandbox_tools
from fact.worker.runners.base import ExecLine, ExecOutput, RunnerCapabilities, RunnerError, lfs_hooks
from fact.worker.runners.docker_cli import SH, WORKSPACE, ExecOptions, container_name
from fact.worker.runners.local import commit_identity, github_url
from fact.worker.runners.repo_cache import clone
from fact.worker.runners.sandbox_git import AGENT_HELPER, CHECK_GIT, FACT_GIT, TOKEN_ENV
from fact.worker.runners.workspace_files import (
    SHALLOW_CLONE,
    WORKSPACE_MD,
    check_repos,
    check_run_id,
    folder,
    run_lock,
    workspace_md,
)

log = get_logger(__name__)

PROFILE = "docker"
GIT_TIMEOUT = 600.0
_GIT_ENV = {"GIT_TERMINAL_PROMPT": "0"}
_WRITE_FILE = 'printf %s "$FACT_FILE_TEXT" > "$0" && mv "$0" "$1"'


class DockerRunner:
    """
    Implements `Runner` for a project version whose runner pool's `type` is `docker`; its handles name the pool's queue.

    `images` maps each sandbox name of that version to its image tag (`sandboxes.py`); `WorkspaceSpec.sandbox` picks
    one. `remote_url` maps `owner/repo` to the URL cloned inside the container; tests point it at a bare repository
    inside their image. Without `github` (the runner's GitHub through the API), commands get no token. `harness_sha`
    is the factory SHA whose `fact-harness` its containers mount (default: the one this process runs; tests pass
    `unknown`, which mounts none).

    It keeps no coordination state in memory: a run's `prepare` and `teardown` take turns on the same lock file as
    the local runner's, beside where its folder would be (nothing of the run is written there).
    """

    fact_git = FACT_GIT
    fact_betterleaks = staticmethod(sandbox_tools.docker_betterleaks)

    def __init__(  # noqa: PLR0913 - the options are keyword-only
        self,
        settings: Settings,
        images: Mapping[str, str],
        pool: RunnerPoolSettings,
        *,
        remote_url: Callable[[str], str] = github_url,
        github: RunGitHub | None = None,
        task_queue: str | None = None,
        job_started_at: datetime | None = None,
        harness_sha: str | None = None,
    ) -> None:
        self._settings = settings
        self._images = dict(images)
        self._pool = pool
        self.remote_url = remote_url
        self._github = github
        self.task_queue = task_queue or runner_queue(pool.name)  # its machine's queue on the pool, when given
        self.job_started_at = job_started_at  # a GitHub runners job's start, which its handles carry
        self._harness_sha = factory_sha() if harness_sha is None else harness_sha

    def capabilities(self) -> RunnerCapabilities:
        return RunnerCapabilities(name=PROFILE, isolation="container", runs_as_user=False, supports_resume=True)

    def _image(self, spec: WorkspaceSpec) -> str:
        tag = self._images.get(spec.sandbox or "")
        if tag is None:
            msg = f"no image for sandbox {spec.sandbox!r}; this version has {sorted(self._images)}"
            raise RunnerError(msg)
        return tag

    def _lock_path(self, run_id: str) -> Path:
        check_run_id(run_id)
        return self._settings.workspaces_dir / run_id

    async def prepare(self, spec: WorkspaceSpec) -> WorkspaceHandle:
        """Create the run's container and clones, or return those an earlier attempt of this run finished."""
        check_repos(spec)
        image = self._image(spec)
        async with run_lock(self._lock_path(spec.run_id)):
            handle = await self._finished_workspace(spec)
            if handle is not None:
                log.info("workspace_reused", run_id=spec.run_id, branches=handle.branches)
                return handle
            return await self._create(spec, image)

    async def _finished_workspace(self, spec: WorkspaceSpec) -> WorkspaceHandle | None:
        """Read back the handle of a workspace an earlier attempt finished (`WORKSPACE.md` written); None otherwise."""
        container = container_name(spec.run_id)
        code, _ = await docker_cli.docker(["container", "inspect", "--format", "{{.Id}}", container])
        if code != 0:
            return None
        try:
            await self._run(spec.run_id, ["test", "-f", str(WORKSPACE / WORKSPACE_MD)], WORKSPACE, {})
            branches = {
                repo.full_name: await self._git(spec.run_id, ["branch", "--show-current"], _clone(repo.full_name), {})
                for repo in spec.repos
            }
        except RunnerError:
            return None
        if not all(branches.values()):
            return None
        return self._handle(spec, branches)

    def _handle(self, spec: WorkspaceSpec, branches: dict[str, str]) -> WorkspaceHandle:
        repos = {repo.full_name: str(_clone(repo.full_name)) for repo in spec.repos}
        return WorkspaceHandle(
            run_id=spec.run_id, root=str(WORKSPACE), task_queue=self.task_queue, repos=repos, branches=branches
        ).model_copy(update={"job_started_at": self.job_started_at})

    async def _create(self, spec: WorkspaceSpec, image: str) -> WorkspaceHandle:
        await docker_cli.remove(spec.run_id)  # a retry after a crash mid-prepare finds this run's half-made one
        try:
            volume = docker_cli.volume_name(spec.run_id)
            await docker_cli.docker_ok(["volume", "create", "--label", f"{docker_cli.LABEL_RUN}={spec.run_id}", volume])
            full_names = [repo.full_name for repo in spec.repos]
            cache: str | None = None
            blobless: dict[str, bool] = {}
            if spec.light:  # before any sandbox sees it

                async def token_env() -> dict[str, str]:
                    return await self._token_env(spec.run_id, full_names)

                locks = self._settings.workspaces_dir
                cache, blobless = await docker_cache.refresh(
                    spec, image, self._pool, self.remote_url, token_env, lock_dir=locks
                )
            tools = await sandbox_tools.ensure_volume(self._settings, image)  # the push check's betterleaks
            harness = await sandbox_harness.ensure_volume(self._settings, image, self._harness_sha)
            run = docker_cli.run_args(
                spec.run_id, image, self._pool, spec.sandbox_args, cache, tools_volume=tools, harness_volume=harness
            )
            await docker_cli.docker_ok(run)
            await self._run(spec.run_id, CHECK_GIT, WORKSPACE, {})  # fact's own git runs from there
            await self._run(spec.run_id, AGENT_HELPER, WORKSPACE, _GIT_ENV)  # the agent's git: fact's ignores it
            if cache is not None:  # light: clones of the cache volume, while no refresh resets it
                async with docker_cache.lock(self._settings.workspaces_dir, cache):
                    branches = {repo.full_name: await self._worktree(spec, repo, blobless) for repo in spec.repos}
            else:
                branches = {repo.full_name: await self._clone(spec, repo, full_names) for repo in spec.repos}
            await self._write(spec.run_id, WORKSPACE / WORKSPACE_MD, workspace_md(spec, branches))
        except BaseException:
            await docker_cli.remove(spec.run_id)
            raise
        log.info("workspace_ready", run_id=spec.run_id, image=image, repos=[r.full_name for r in spec.repos])
        return self._handle(spec, branches)

    async def _clone(self, spec: WorkspaceSpec, repo: RepoCheckout, full_names: Sequence[str]) -> str:
        """
        Clone in full (LFS included) and check out the task branch: from `origin/<branch>` if pushed, else new.

        Each network command (the clone, the checkout that downloads LFS objects) gets its own fresh token, so a long
        prepare never outlives the one it started with. A shallow spec clones only each branch's tip, blobless, and
        skips LFS smudging, so its checkout downloads no LFS object.
        """
        run_id = spec.run_id
        clone = _clone(repo.full_name)
        url = self.remote_url(repo.full_name)
        depth = list(SHALLOW_CLONE) if spec.shallow else []
        argv = ["clone", "--no-checkout", *depth, url, str(clone)]
        await self._git(run_id, argv, WORKSPACE, await self._token_env(run_id, full_names))
        skip = ["--skip-smudge"] if spec.shallow else []  # a light clone leaves LFS files as pointers
        await self._git(run_id, [*lfs_hooks(clone), "lfs", "install", "--local", *skip], clone, {})
        remote_branch = f"refs/remotes/origin/{repo.branch}"
        try:
            await self._git(run_id, ["rev-parse", "--verify", "--quiet", remote_branch], clone, {})
            resumed = True
        except RunnerError:
            resumed = False
        start = f"origin/{repo.branch}" if resumed else f"origin/{repo.default_branch}"
        checkout = ["checkout", "--no-track", "-B", repo.branch, start]
        await self._git(run_id, checkout, clone, await self._token_env(run_id, full_names))  # LFS smudges here
        name, email = await commit_identity(self._github, self._settings)
        await self._git(run_id, ["config", "user.name", name], clone, {})
        await self._git(run_id, ["config", "user.email", email], clone, {})
        log.info("repo_cloned", repo=repo.full_name, branch=repo.branch, resumed=resumed)
        return repo.branch

    async def _worktree(self, spec: WorkspaceSpec, repo: RepoCheckout, blobless: Mapping[str, bool]) -> str:
        """Check the task branch out in a clone of the read-only cache at `/repos` sharing its objects (`repo_cache`)."""
        run_id, full_names = spec.run_id, [r.full_name for r in spec.repos]

        async def git(args: Sequence[str], cwd: PurePath, *, network: bool = False) -> str:
            env = await self._token_env(run_id, full_names) if network else {}
            return await self._git(run_id, args, PurePosixPath(cwd), env)

        identity = await commit_identity(self._github, self._settings)
        checkout = docker_cache.cached_checkout(spec, repo, self.remote_url(repo.full_name))
        resumed = await clone(git, checkout, identity, blobless=blobless[repo.full_name])
        log.info("repo_cache_cloned", repo=repo.full_name, branch=repo.branch, resumed=resumed)
        return repo.branch

    async def _write(self, run_id: str, path: PurePosixPath, text: str) -> None:
        """Write a file in the container and rename it into place, so a half-written one never counts."""
        partial = path.with_name(f".{path.name}.partial")
        await self._run(run_id, [SH, "-c", _WRITE_FILE, str(partial), str(path)], WORKSPACE, {"FACT_FILE_TEXT": text})

    async def _token_env(self, run_id: str, full_names: Sequence[str]) -> dict[str, str]:
        if self._github is None or not full_names:
            return {}
        return {TOKEN_ENV: await self._github.token(run_id, full_names, "read")}

    async def _run(self, run_id: str, argv: Sequence[str], cwd: PurePosixPath, env: Mapping[str, str]) -> str:
        """Run a command of fact's own; its output, or `RunnerError` with it unless it exits 0."""
        lines: list[str] = []
        code = -1
        async for item in self._exec(run_id, argv, cwd, env, ExecOptions(GIT_TIMEOUT)):
            if isinstance(item, ExecLine):
                lines.append(item.text)
            else:
                code = item.exit_code
        out = "\n".join(lines)
        if code != 0:
            log.warning("container_command_failed", run_id=run_id, argv=list(argv[:2]), exit_code=code, output=out)
            msg = f"{' '.join(argv[:2])} failed ({code}) in {container_name(run_id)}: {out}"
            raise RunnerError(msg)
        return out

    async def _git(self, run_id: str, args: Sequence[str], cwd: PurePosixPath, env: Mapping[str, str]) -> str:
        return (await self._run(run_id, FACT_GIT.argv(args), cwd, {**_GIT_ENV, **env})).strip()

    async def fact_harness(self, handle: WorkspaceHandle, sha: str) -> str | None:
        """Return the installed `fact-harness` of factory SHA `sha` in the run's container; None when it mounts none."""
        check_run_id(handle.run_id)
        if not await sandbox_harness.mounted(container_name(handle.run_id), sha):
            return None
        return str(sandbox_harness.EXECUTABLE)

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
        """
        Run `argv` in the run's container, in `cwd` under `/workspace`, with `env` plus a fresh read token.

        An `env` holding `GITHUB_TOKEN` (the push's write token) replaces it: no read token is minted for that command.
        """
        check_run_id(handle.run_id)
        if not argv:
            msg = "argv is empty"
            raise RunnerError(msg)
        options = ExecOptions(timeout, stdin, merge_stderr=merge_stderr)
        return self._exec_with_token(handle, argv, docker_cli.workdir(cwd), dict(env or {}), options)

    async def _exec_with_token(
        self,
        handle: WorkspaceHandle,
        argv: Sequence[str],
        cwd: PurePosixPath,
        env: dict[str, str],
        options: ExecOptions,
    ) -> AsyncIterator[ExecOutput]:
        token = {} if TOKEN_ENV in env else await self._token_env(handle.run_id, list(handle.repos))  # push: its own
        async for item in self._exec(handle.run_id, argv, cwd, {**token, **env}, options):  # the caller's env wins
            yield item

    async def _exec(
        self,
        run_id: str,
        argv: Sequence[str],
        cwd: PurePosixPath,
        env: Mapping[str, str],
        options: ExecOptions,
    ) -> AsyncIterator[ExecOutput]:
        container = container_name(run_id)
        await docker_cli.ensure_running(container)
        stream = docker_cli.exec_stream(
            container, argv, cwd, env, options.timeout, stdin=options.stdin, merge_stderr=options.merge_stderr
        )
        async for item in stream:
            yield item

    async def teardown(self, handle: WorkspaceHandle) -> None:
        async with run_lock(self._lock_path(handle.run_id)):
            await docker_cli.remove(handle.run_id)
        log.info("workspace_removed", run_id=handle.run_id)


def _clone(full_name: str) -> PurePosixPath:
    return WORKSPACE / folder(full_name)
