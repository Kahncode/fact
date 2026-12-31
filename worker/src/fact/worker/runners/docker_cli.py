"""
The `docker` CLI as the docker runner uses it: the run's container and volume, and commands inside it.

Values the container's commands get (a token among them) reach `docker exec` through the client's own environment, as
`--env NAME` without a value: never in argv, so never in a process listing, a log line or the container's config.

Commands inside the container run through `fact.worker.runners.docker_exec`.
"""

import asyncio
import os
import posixpath
import re
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

from fact.core.logging import get_logger
from fact.core.machine_docker import limits_help
from fact.core.sandboxes import container_name, volume_name
from fact.worker.runners.base import ExecExit, ExecLine, RunnerError
from fact.worker.runners.docker_failures import FAILURES, HUNG_S, refused_by_docker
from fact.worker.runners.process import spawn, stream

log = get_logger(__name__)

DOCKER = "docker"  # the CLI, found on PATH
REPOS = PurePosixPath("/repos")  # a light container's repository cache (`repo_cache`)
TOOLS = PurePosixPath("/opt/fact-runner/tools")  # the tools volume, read-only: fact's own betterleaks (`sandbox_tools`)
HARNESS = PurePosixPath("/opt/fact-runner/harness")  # the harness volume, read-only: `fact-harness` (`sandbox_harness`)
WORKSPACE = PurePosixPath("/workspace")
USER = "fact"
SH = "/bin/sh"
CLI_TIMEOUT = HUNG_S  # a container starts in under a second: past this, Docker hangs
REMOVE_TIMEOUT = 300.0  # deleting a whole workspace, or copying into one, waits on the disk
TIMED_OUT = -1  # the exit code of a command killed at its timeout
# what Docker, or its runtime, says when it lacks the controller of a limit: it refuses the CPU's, but starts the
# container without the memory's or the processes' ("discarded"). One on swap alone is no limit of fact's
_LIMIT_REFUSED = re.compile(
    r"cgroup is not mounted|requested cgroup controller|(cpu|memory|pids)\.max.*no such file", re.IGNORECASE
)
_LIMIT_DROPPED = re.compile(r"limit(ation)? discarded", re.IGNORECASE)
HOST_CWD = Path(tempfile.gettempdir())  # the client touches no file; any existing folder will do


def cache_container(run_id: str) -> str:
    """Name the short-lived container in which fact alone refreshes a run's repository cache (`docker_cache`)."""
    return f"{container_name(run_id)}-cache"


async def docker(args: Sequence[str], timeout: float = CLI_TIMEOUT) -> tuple[int, list[str]]:  # noqa: ASYNC109
    """
    Run `docker <args>`; return its exit code (`TIMED_OUT` past `timeout`) and merged output lines.

    One that hangs, or that Docker itself fails, is noted for the runner's watch (`docker_failures`).
    """
    try:
        proc = await spawn([DOCKER, *args], HOST_CWD, dict(os.environ))
    except FileNotFoundError as exc:
        msg = f"{DOCKER}: command not found; the docker runner pool needs the Docker CLI"
        raise RunnerError(msg) from exc
    lines: list[str] = []
    code = TIMED_OUT
    hung = asyncio.get_running_loop().call_later(HUNG_S, FAILURES.note, args, f"still running after {HUNG_S:.0f} s")
    try:
        async for item in stream(proc, timeout):
            if isinstance(item, ExecLine):
                lines.append(item.text)
            elif isinstance(item, ExecExit):
                code = item.exit_code
                if item.timed_out:
                    FAILURES.note(args, f"no answer in {timeout:.0f} s")
    finally:
        hung.cancel()
    if code != TIMED_OUT and refused_by_docker(args, code, lines):
        FAILURES.note(args, f"exit {code}: {' '.join(lines[-20:])}")
    return code, lines


async def runs(args: Sequence[str]) -> tuple[bool, list[str]]:
    """
    Return whether the throwaway container of `args` exits 0, and its output.

    `RunnerError` when Docker does not answer: that says nothing of what the container was to check.
    """
    code, lines = await docker(args)
    if code == TIMED_OUT:
        msg = f"docker {' '.join(args[:2])} did not answer in {CLI_TIMEOUT:.0f} s"
        raise RunnerError(msg)
    return code == 0, lines


async def docker_ok(args: Sequence[str], timeout: float = CLI_TIMEOUT) -> list[str]:  # noqa: ASYNC109
    """Run `docker <args>`; `RunnerError` with its output unless it exits 0."""
    code, lines = await docker(args, timeout)
    if code != 0:
        log.warning("docker_failed", args=list(args[:2]), exit_code=code, output=lines[-20:])
        msg = f"docker {' '.join(args[:2])} failed ({code}): {' '.join(lines[-20:])}"
        raise RunnerError(msg)
    return lines


async def docker_run(args: Sequence[str]) -> None:
    """
    Start the container of `args` (`run_args` and the like), never without one of its limits.

    `RunnerError` when Docker refuses it, and when it started it without a limit: the container is then removed. Both
    name the commands that let the account's Docker apply them (`fact.core.machine_docker`).
    """
    code, lines = await docker(args)
    lines = [line for line in lines if "swap limit" not in line]
    limit = any(_LIMIT_DROPPED.search(line) or (code != 0 and _LIMIT_REFUSED.search(line)) for line in lines)
    if code == 0 and not limit:
        return
    log.warning("docker_run_failed", exit_code=code, limit=limit, output=lines[-20:])
    if code == 0:
        await docker_ok(["rm", "--force", args[args.index("--name") + 1]])
    msg = f"docker run failed ({code}): {' '.join(lines[-20:])}"
    if limit:
        msg = f"Docker on this machine cannot apply the sandbox's limits (--cpus, --memory, --pids-limit): {msg}"
        if sys.platform == "linux":
            msg += f"\nOn the runner's machine, from an account that can use sudo:\n\n{limits_help()}"
    raise RunnerError(msg)


async def ensure_running(container: str) -> None:
    """Start the container when it is stopped (after a reboot or `docker stop`); `RunnerError` when it is gone."""
    lines = await docker_ok(["inspect", "--format", "{{.State.Running}}", container])
    if lines and lines[0].strip() == "true":
        return
    log.info("container_starting", container=container)
    await docker_ok(["start", container])


async def remove(run_id: str, timeout: float = REMOVE_TIMEOUT) -> None:  # noqa: ASYNC109
    """Remove the run's container, its cache container and its volume; each may already be gone."""
    await docker_ok(["rm", "--force", "--volumes", container_name(run_id), cache_container(run_id)], timeout)
    await docker_ok(["volume", "rm", "--force", volume_name(run_id)], timeout)


def workdir(cwd: Path | str | None, root: PurePosixPath = WORKSPACE) -> PurePosixPath:
    """Resolve `cwd` (relative to `root`, or a container path under it); `RunnerError` when it leaves it."""
    if cwd is None or str(cwd) in {"", "."}:
        return root
    raw = cwd.as_posix() if isinstance(cwd, Path) else str(cwd).replace("\\", "/")
    resolved = PurePosixPath(posixpath.normpath(posixpath.join(str(root), raw)))
    if not resolved.is_relative_to(root):
        msg = f"cwd {str(cwd)!r} is outside the workspace"
        raise RunnerError(msg)
    return resolved
