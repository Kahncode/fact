"""
A chat's workspace on `DockerRunner` (`WorkspaceSpec.chat`: planning, AI edit): a session folder in a shared container.

`docs/spec/planning-sessions.md`, Light sessions share a sandbox per pool, and nothing waits on disk. Instead of a
container of its own, a chat's run gets the folder `/workspace/<run_id>` in its pool's shared light container
(`fact.core.light_sandbox`, started on first use by `docker_light.ensure`), its clones there cloned from the read-only
repository cache as a light run's are; every command of the run (`Runner.exec`, the harness and its live process) runs
in that container with that folder as its root. Its teardown ends the session's processes and deletes the folder
(`docker_light.end_session`), never the container, which the runner stops once unused (`docker_light.stop_idle`). Each
session's start logs whether the container was already running and how long the folder took (`light_session_ready`).
"""

import time
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from fact.core.light_sandbox import LIGHT_PREFIX, SESSION_MARKER, light_container, session_root
from fact.core.logging import get_logger
from fact.core.pools import pool_slug
from fact.core.sandboxes import repos_volume
from fact.core.types import WorkspaceHandle, WorkspaceSpec
from fact.worker.runners import (
    docker_cache,
    docker_light,
    docker_logins,
    docker_run_args,
    sandbox_harness,
    sandbox_tools,
)
from fact.worker.runners.base import RunnerError
from fact.worker.runners.docker_cli import SH, WORKSPACE, container_name
from fact.worker.runners.workspace_files import WORKSPACE_MD, check_run_id, run_lock, workspace_md

if TYPE_CHECKING:
    from fact.worker.runners.docker import DockerRunner

log = get_logger(__name__)

# `$0` the session folder, made afresh (a retry after a crash mid-prepare finds its half-made one), with the marker `$1`
_NEW_FOLDER = 'rm -rf "$0" && mkdir -p "$0" && : > "$0/$1"'


class DockerSessions:
    """
    The chats of `DockerRunner`, which subclasses it with `DockerClones`.

    It gives their git and set-up (`_run`, `_set_up`, `_write`, `_token_env`), the clones (`_worktree`,
    `_finished_workspace`, `_handle`), its settings, pool, harness SHA, `remote_url` and clock (`_clock`).
    """

    def _light_container(self: DockerRunner, spec: WorkspaceSpec, image: str) -> str:
        """Name the pool's shared light container a session of `spec` runs in: one per pool, image and mounts."""
        cache = repos_volume(self._pool.name, [repo.full_name for repo in spec.repos])
        logins = docker_logins.pool_mounts(self._pool.name)
        return light_container(self._pool.name, [image, cache, self._harness_sha, *logins, *spec.sandbox_args])

    def _target(self: DockerRunner, handle: WorkspaceHandle) -> tuple[str, PurePosixPath]:
        """
        Return the container a handle's commands run in and their root.

        The root comes from the run id, never from the handle; a shared container only of this runner's pool.
        """
        check_run_id(handle.run_id)
        if handle.container is None:
            return container_name(handle.run_id), WORKSPACE
        if not handle.container.startswith(f"{LIGHT_PREFIX}{pool_slug(self._pool.name)}-"):
            msg = f"container {handle.container!r} is not a shared light container of pool {self._pool.name}"
            raise RunnerError(msg)
        return handle.container, session_root(handle.run_id)

    async def _prepare_session(self: DockerRunner, spec: WorkspaceSpec, image: str) -> WorkspaceHandle:
        """Create the chat's session folder and clones, or return those an earlier attempt of this run finished."""
        container, root = self._light_container(spec, image), session_root(spec.run_id)
        async with run_lock(self._lock_path(spec.run_id)):
            handle = await self._finished_workspace(spec, container, root)
            if handle is not None:
                log.info("workspace_reused", run_id=spec.run_id, container=container, branches=handle.branches)
                return handle
            return await self._create_session(spec, image, container, root)

    async def _create_session(
        self: DockerRunner, spec: WorkspaceSpec, image: str, container: str, root: PurePosixPath
    ) -> WorkspaceHandle:
        started = time.monotonic()
        full_names = [repo.full_name for repo in spec.repos]

        async def token_env() -> dict[str, str]:
            return await self._token_env(spec.run_id, full_names)

        locks = self._settings.workspaces_dir
        cache, blobless = await docker_cache.refresh(
            spec, image, self._pool, self.remote_url, token_env, lock_dir=locks
        )
        tools = await sandbox_tools.ensure_volume(self._settings, image)
        harness = await sandbox_harness.ensure_volume(self._settings, image, self._harness_sha)
        args = docker_run_args.light_run_args(
            container,
            image,
            self._pool,
            spec.sandbox_args,
            cache,
            tools_volume=tools,
            harness_volume=harness,
            login_mounts=docker_logins.pool_mounts(self._pool.name),
        )
        running = await docker_light.ensure(
            container, pool=self._pool.name, args=args, lock_dir=locks, set_up=self._set_up, now=self._clock()
        )
        folder_started = time.monotonic()
        try:
            await self._run(container, [SH, "-c", _NEW_FOLDER, str(root), SESSION_MARKER], WORKSPACE, {})
            async with docker_cache.lock(locks, cache):  # clones of the cache volume, while no refresh resets it
                branches = {
                    repo.full_name: await self._worktree(spec, repo, blobless, container, root) for repo in spec.repos
                }
            await self._write(container, root / WORKSPACE_MD, workspace_md(spec, branches))
        except BaseException:
            try:
                await docker_light.end_session(container, root)
            except RunnerError as exc:
                log.warning("light_session_cleanup_failed", run_id=spec.run_id, container=container, error=str(exc))
            raise
        done = time.monotonic()
        log.info(
            "light_session_ready",
            run_id=spec.run_id,
            container=container,
            container_running=running,
            folder_s=round(done - folder_started, 2),
            total_s=round(done - started, 2),
            repos=full_names,
        )
        return self._handle(spec, branches, root, container)

    async def _end_session(self: DockerRunner, handle: WorkspaceHandle) -> None:
        """End the chat's processes and delete its folder; the shared container stays, marked used now."""
        container, root = self._target(handle)
        async with run_lock(self._lock_path(handle.run_id)):
            pids = await docker_light.end_session(container, root)
            docker_light.mark_used(self._settings.workspaces_dir, container, self._clock())
        log.info("light_session_ended", run_id=handle.run_id, container=container, pids=pids)
