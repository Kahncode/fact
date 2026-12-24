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

import time
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path, PurePosixPath

from fact.core.activity_contract import runner_queue
from fact.core.factory_sha import factory_sha
from fact.core.logging import get_logger
from fact.core.runner_settings import RunnerPool
from fact.core.settings import Settings
from fact.core.types import WorkspaceHandle, WorkspaceSpec
from fact.worker.run_github import RunGitHub
from fact.worker.runners import docker_cache, docker_cli, docker_dry, docker_exec, sandbox_harness, sandbox_tools
from fact.worker.runners.base import ExecLine, ExecOutput, RunnerCapabilities, RunnerError
from fact.worker.runners.docker_cli import SH, WORKSPACE, container_name
from fact.worker.runners.docker_clones import DockerClones
from fact.worker.runners.docker_exec import ExecOptions
from fact.worker.runners.docker_sessions import DockerSessions
from fact.worker.runners.local import github_url
from fact.worker.runners.local_clones import commit_identity
from fact.worker.runners.sandbox_git import AGENT_HELPER, CHECK_GIT, FACT_GIT, TOKEN_ENV
from fact.worker.runners.workspace_files import WORKSPACE_MD, check_repos, check_run_id, run_lock, workspace_md

log = get_logger(__name__)

PROFILE = "docker"
GIT_TIMEOUT = 600.0
_GIT_ENV = {"GIT_TERMINAL_PROMPT": "0"}
_WRITE_FILE = 'printf %s "$FACT_FILE_TEXT" > "$0" && mv "$0" "$1"'


class DockerRunner(DockerClones, DockerSessions):
    """
    Implements `Runner` for a project version whose pool its runner runs `docker`; its handles name the pool's queue.

    `images` maps each sandbox name of that version to its image tag (`sandboxes.py`); `WorkspaceSpec.sandbox` picks
    one. `remote_url` maps `owner/repo` to the URL cloned inside the container; tests point it at a bare repository
    inside their image. Without `github` (the runner's GitHub through the API), commands get no token. `harness_sha`
    is the factory SHA whose `fact-harness` its containers mount (default: the one this process runs; tests pass
    `unknown`, which mounts none).

    It keeps no coordination state in memory: a run's `prepare` and `teardown` take turns on the same lock file as
    the local runner's, beside where its folder would be (nothing of the run is written there).
    """

    fact_git = FACT_GIT
    fact_sh = SH
    fact_betterleaks = staticmethod(sandbox_tools.docker_betterleaks)

    def __init__(  # noqa: PLR0913 - the options are keyword-only
        self,
        settings: Settings,
        images: Mapping[str, str],
        pool: RunnerPool,
        *,
        remote_url: Callable[[str], str] = github_url,
        github: RunGitHub | None = None,
        task_queue: str | None = None,
        job_started_at: datetime | None = None,
        harness_sha: str | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._settings = settings
        self._images = dict(images)
        self._pool = pool
        self.remote_url = remote_url
        self._github = github
        self.task_queue = task_queue or runner_queue(pool.name)  # its machine's queue on the pool, when given
        self.job_started_at = job_started_at  # a GitHub runners job's start, which its handles carry
        self._harness_sha = factory_sha() if harness_sha is None else harness_sha
        self._clock = clock  # when a shared light container was last used (`docker_light`)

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
        """
        Create the run's container and clones, or return those an earlier attempt of this run finished.

        A chat's (`WorkspaceSpec.chat`) is a session folder in its pool's shared light container (`DockerSessions`).
        """
        check_repos(spec)
        image = self._image(spec)
        if spec.chat and spec.light:
            return await self._prepare_session(spec, image)
        async with run_lock(self._lock_path(spec.run_id)):
            handle = await self._finished_workspace(spec, container_name(spec.run_id))
            if handle is not None:
                log.info("workspace_reused", run_id=spec.run_id, branches=handle.branches)
                return handle
            return await self._create(spec, image)

    async def _create(self, spec: WorkspaceSpec, image: str) -> WorkspaceHandle:
        await docker_cli.remove(spec.run_id)  # a retry after a crash mid-prepare finds this run's half-made one
        try:
            volume = docker_cli.volume_name(spec.run_id)
            await docker_cli.docker_ok(["volume", "create", "--label", f"{docker_cli.LABEL_RUN}={spec.run_id}", volume])
            full_names = [repo.full_name for repo in spec.repos]
            cache, blobless, dry_branches = await self._before_start(spec, image, full_names)
            tools = await sandbox_tools.ensure_volume(self._settings, image)  # the push check's betterleaks
            harness = await sandbox_harness.ensure_volume(self._settings, image, self._harness_sha)
            run = docker_cli.run_args(
                spec.run_id, image, self._pool, spec.sandbox_args, cache, tools_volume=tools, harness_volume=harness
            )
            started = time.monotonic()
            await docker_cli.docker_run(run)
            container_start_ms = round((time.monotonic() - started) * 1000)
            container = container_name(spec.run_id)
            await self._set_up(container)
            if dry_branches is not None:  # made before the container started, which never mounts the cache
                branches = dry_branches
            elif cache is not None:  # light: clones of the cache volume, while no refresh resets it
                async with docker_cache.lock(self._settings.workspaces_dir, cache):
                    branches = {
                        repo.full_name: await self._worktree(spec, repo, blobless, container) for repo in spec.repos
                    }
            else:
                branches = {repo.full_name: await self._clone(spec, repo, full_names) for repo in spec.repos}
            await self._write(container, WORKSPACE / WORKSPACE_MD, workspace_md(spec, branches))
        except BaseException:
            await docker_cli.remove(spec.run_id)
            raise
        log.info("workspace_ready", run_id=spec.run_id, image=image, repos=[r.full_name for r in spec.repos])
        handle = self._handle(spec, branches)
        return handle.model_copy(update={"container_start_ms": container_start_ms})

    async def _before_start(
        self, spec: WorkspaceSpec, image: str, full_names: Sequence[str]
    ) -> tuple[str | None, dict[str, bool], dict[str, str] | None]:
        """
        Refresh a light run's cache, or make a dry run's clones, before any sandbox sees them.

        Return the cache volume the run's container mounts (light), whether each repository is blobless, and a dry
        run's branches (its clones made already, `docker_dry`), else None.
        """

        async def token_env() -> dict[str, str]:
            return await self._token_env(spec.run_id, full_names)

        locks = self._settings.workspaces_dir
        if spec.dry:
            identity = await commit_identity(self._github, self._settings)
            args = (spec, image, self._pool, self.remote_url, token_env, identity)
            return None, {}, await docker_dry.dry_clones(*args, lock_dir=locks)
        if spec.light:
            cache, blobless = await docker_cache.refresh(
                spec, image, self._pool, self.remote_url, token_env, lock_dir=locks
            )
            return cache, blobless, None
        return None, {}, None

    async def _set_up(self, container: str) -> None:
        """Fact's own set-up of a new container: its git checked, and the agent's credential helper."""
        await self._run(container, CHECK_GIT, WORKSPACE, {})  # fact's own git runs from there
        await self._run(container, AGENT_HELPER, WORKSPACE, _GIT_ENV)  # the agent's git: fact's ignores it

    async def _write(self, container: str, path: PurePosixPath, text: str) -> None:
        """Write a file in the container and rename it into place, so a half-written one never counts."""
        partial = path.with_name(f".{path.name}.partial")
        argv = [SH, "-c", _WRITE_FILE, str(partial), str(path)]
        await self._run(container, argv, WORKSPACE, {"FACT_FILE_TEXT": text})

    async def _token_env(self, run_id: str, full_names: Sequence[str]) -> dict[str, str]:
        if self._github is None or not full_names:
            return {}
        return {TOKEN_ENV: await self._github.token(run_id, full_names, "read")}

    async def _run(self, container: str, argv: Sequence[str], cwd: PurePosixPath, env: Mapping[str, str]) -> str:
        """Run a command of fact's own in `container`; its output, or `RunnerError` with it unless it exits 0."""
        lines: list[str] = []
        code = -1
        async for item in self._exec(container, argv, cwd, env, ExecOptions(GIT_TIMEOUT)):
            if isinstance(item, ExecLine):
                lines.append(item.text)
            else:
                code = item.exit_code
        out = "\n".join(lines)
        if code != 0:
            log.warning(
                "container_command_failed", container=container, argv=list(argv[:2]), exit_code=code, output=out
            )
            msg = f"{' '.join(argv[:2])} failed ({code}) in {container}: {out}"
            raise RunnerError(msg)
        return out

    async def _git(
        self, container: str, args: Sequence[str], cwd: PurePosixPath, env: Mapping[str, str] | None = None
    ) -> str:
        return (await self._run(container, FACT_GIT.argv(args), cwd, {**_GIT_ENV, **(env or {})})).strip()

    async def fact_harness(self, handle: WorkspaceHandle, sha: str) -> str | None:
        """Return the installed `fact-harness` of factory SHA `sha` in the run's container; None when it mounts none."""
        container, _ = self._target(handle)
        if not await sandbox_harness.mounted(container, sha):
            return None
        return str(sandbox_harness.EXECUTABLE)

    async def fact_tool(self, handle: WorkspaceHandle, sha: str, name: str) -> str | None:
        """Return fact's SDK command `name` of factory SHA `sha`, beside the mounted harness; None when none is."""
        container, _ = self._target(handle)
        if not await sandbox_harness.mounted(container, sha):
            return None
        return str(sandbox_harness.BIN / name)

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
        """
        Run `argv` in the run's container, in `cwd` under its root, with `env` plus a fresh read token.

        The root is `/workspace` in the run's own container, a chat's session folder in its pool's shared one. An `env`
        holding `GITHUB_TOKEN` (the push's write token) replaces it: no read token is minted for that command.
        """
        container, root = self._target(handle)
        if not argv:
            msg = "argv is empty"
            raise RunnerError(msg)
        options = ExecOptions(timeout, stdin, merge_stderr=merge_stderr, grace=grace)
        return self._exec_with_token(handle, container, argv, docker_cli.workdir(cwd, root), dict(env or {}), options)

    async def _exec_with_token(  # noqa: PLR0913, PLR0917 - where, what, then how
        self,
        handle: WorkspaceHandle,
        container: str,
        argv: Sequence[str],
        cwd: PurePosixPath,
        env: dict[str, str],
        options: ExecOptions,
    ) -> AsyncIterator[ExecOutput]:
        # a push brings its own; a dry run's commands get none (`WorkspaceHandle.dry`)
        token = {} if TOKEN_ENV in env or handle.dry else await self._token_env(handle.run_id, list(handle.repos))
        async for item in self._exec(container, argv, cwd, {**token, **env}, options):  # the caller's env wins
            yield item

    async def _exec(
        self,
        container: str,
        argv: Sequence[str],
        cwd: PurePosixPath,
        env: Mapping[str, str],
        options: ExecOptions,
    ) -> AsyncIterator[ExecOutput]:
        await docker_cli.ensure_running(container)
        stream = docker_exec.exec_stream(container, argv, cwd, env, options)
        async for item in stream:
            yield item

    async def teardown(self, handle: WorkspaceHandle) -> None:
        if handle.container is not None:  # a chat: its session folder and processes, never the shared container
            await self._end_session(handle)
            return
        async with run_lock(self._lock_path(handle.run_id)):
            await docker_cli.remove(handle.run_id)
        log.info("workspace_removed", run_id=handle.run_id)
