"""
A `docker` pool's shared light container (`fact.core.light_sandbox`): started on first use, stopped once unused.

Every chat of a pool (planning, AI edit) is a session folder `/workspace/<run_id>` in the pool's shared light container,
with its own agent process. The runner starts the container on a session's first use (`ensure`: made, or started when
stopped) and runs fact's own set-up in a new one; each prepare and teardown of a session marks it used, in a file of
the runner's disk (`<workspaces_dir>/.light/<container>`, the time as epoch seconds). Once it holds no session folder and
nothing used it for `interactive.idle_stop`, it is stopped (`stop_idle`); the next session starts it again. A session's
end runs `END_SESSION` there (`end_session`): its agent processes end and its folder goes. A runner that starts removes
the folders of runs that ended (`sweep`), starting a stopped container to reach them (after a reboot).

The container's lock on the runner's disk (`workspace_files.cache_lock`, beside the marker's folder) makes the start and
the idle stop take turns, so a session prepared meanwhile is never stopped under it.
"""

from collections.abc import Awaitable, Callable, Collection
from pathlib import Path, PurePosixPath

from fact.core.light_sandbox import END_SESSION, LABEL_LIGHT, SESSIONS
from fact.core.logging import get_logger
from fact.worker.runners import docker_cli
from fact.worker.runners.base import RunnerError
from fact.worker.runners.docker_cache import run
from fact.worker.runners.docker_cli import SH, WORKSPACE
from fact.worker.runners.workspace_files import cache_lock, is_run_id, run_lock
from filelock import AsyncFileLock

log = get_logger(__name__)

USED_DIR = ".light"  # under `workspaces_dir`: when each shared container was last used
_LIST = 'ls -1A "$0"'

SetUp = Callable[[str], Awaitable[None]]  # fact's own set-up of a new container (its git checked, the agent's helper)
Ended = Callable[[str], Awaitable[bool]]  # whether a run (by id) has ended


def _used(lock_dir: Path, container: str) -> Path:
    return lock_dir / USED_DIR / container


def mark_used(lock_dir: Path, container: str, now: float) -> None:
    """Record that a session used the container at `now` (epoch seconds)."""
    path = _used(lock_dir, container)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(repr(now), encoding="utf-8")


def last_used(lock_dir: Path, container: str) -> float | None:
    """Return when a session last used the container; None when the runner has no record of it."""
    try:
        return float(_used(lock_dir, container).read_text(encoding="utf-8"))
    except OSError, ValueError:
        return None


def lock(lock_dir: Path, container: str) -> AsyncFileLock:
    """Return the container's lock: its start and its idle stop take turns."""
    return cache_lock(lock_dir / USED_DIR / container)


async def state(container: str) -> str | None:
    """Return the container's state (`running`, `exited`, ...); None when there is none."""
    code, lines = await docker_cli.docker(["container", "inspect", "--format", "{{.State.Status}}", container])
    return lines[0].strip() if code == 0 and lines else None


async def ensure(  # noqa: PLR0913 - the container, then how it is made and where its lock is
    container: str, *, pool: str, args: list[str], lock_dir: Path, set_up: SetUp, now: float
) -> bool:
    """
    Start the shared container: made from `args` (`docker_run_args.light_run_args`) and set up, or started when stopped.

    Return whether it was already running. It is marked used, under its lock, so no idle stop takes it meanwhile.
    """
    async with lock(lock_dir, container):
        found = await state(container)
        mark_used(lock_dir, container, now)
        if found == "running":
            return True
        if found is not None:
            log.info("light_container_starting", container=container, state=found)
            await docker_cli.docker_ok(["start", container])
            return False
        log.info("light_container_creating", container=container)
        await docker_cli.docker_ok(["volume", "create", "--label", f"{LABEL_LIGHT}={pool}", container])
        try:
            await docker_cli.docker_run(args)
            await set_up(container)
        except BaseException:
            await remove(container)
            raise
        return False


async def remove(container: str) -> None:
    """Remove the shared container and its volume; either may be gone."""
    await docker_cli.docker(["rm", "--force", "--volumes", container])
    await docker_cli.docker(["volume", "rm", "--force", container])


async def end_session(container: str, root: PurePosixPath) -> list[str]:
    """End the session's processes and delete its folder (`END_SESSION`); return the pids ended. Nothing without it."""
    found = await state(container)
    if found is None:
        return []
    if found != "running":  # a folder survives a stop (a reboot): start it to delete it
        await docker_cli.docker_ok(["start", container])
    out = await run(container, [SH, "-c", END_SESSION, str(root)], WORKSPACE, {})
    return [line.strip() for line in out.splitlines() if line.strip()]


async def sessions(container: str) -> list[str]:
    """Return the run ids of the session folders in the running container."""
    out = await run(container, [SH, "-c", _LIST, str(SESSIONS)], WORKSPACE, {})
    return [name for name in (line.strip() for line in out.splitlines()) if is_run_id(name)]


async def containers(pools: Collection[str]) -> dict[str, str]:
    """Return the shared light containers of `pools` (their keys), each with its state."""
    fmt = f'{{{{.Names}}}}\t{{{{.Label "{LABEL_LIGHT}"}}}}\t{{{{.State}}}}'
    lines = await docker_cli.docker_ok(["ps", "--all", "--filter", f"label={LABEL_LIGHT}", "--format", fmt])
    found: dict[str, str] = {}
    for line in lines:
        name, pool, status = [*line.split("\t"), "", ""][:3]
        if pool in pools:
            found[name] = status
    return found


async def stop_idle(lock_dir: Path, pools: Collection[str], idle_stop: float, now: float) -> list[str]:
    """Stop each running shared container of `pools` that holds no session and no session used for `idle_stop`."""
    stopped: list[str] = []
    for container, status in (await containers(pools)).items():
        if status != "running":
            continue
        async with lock(lock_dir, container):
            used = last_used(lock_dir, container)
            if used is None:  # unknown to this runner: its idle time counts from now
                mark_used(lock_dir, container, now)
                continue
            if now - used < idle_stop or await sessions(container):
                continue
            await docker_cli.docker_ok(["stop", container])
        log.info("light_container_stopped", container=container, idle_s=round(now - used))
        stopped.append(container)
    return stopped


async def sweep(lock_dir: Path, pools: Collection[str], ended: Ended) -> list[str]:
    """Remove every session folder of an ended run from the shared containers of `pools`; return their run ids."""
    removed: list[str] = []
    for container, status in (await containers(pools)).items():
        try:
            if status != "running":
                await docker_cli.docker_ok(["start", container])
            for run_id in await sessions(container):
                if not await ended(run_id):
                    continue
                async with run_lock(lock_dir / run_id):
                    pids = await end_session(container, SESSIONS / run_id)
                log.info("light_session_swept", container=container, run_id=run_id, pids=pids)
                removed.append(run_id)
        except RunnerError as exc:
            log.warning("light_sweep_failed", container=container, error=str(exc))
    return removed
