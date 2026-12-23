"""
The `docker` CLI as the docker runner uses it: the run's container and volume, and commands inside it.

Values the container's commands get (a token among them) reach `docker exec` through the client's own environment, as
`--env NAME` without a value: never in argv, so never in a process listing, a log line or the container's config.

Every `docker exec` process is already the leader of its own process group. The command runs under a small `/bin/sh`
wrapper (by its absolute path: the agent can put its own `sh` on `PATH`) that writes its pid (so the group id) to a file in the container's `/tmp` and stays the group's leader. When
the command ends, a second `docker exec` kills that group, since killing the `docker` client stops nothing inside: on
timeout or cancel to stop the command, and after a normal exit too, so background children (`server &`) die with the
command as they do with the local runner.
"""

import os
import posixpath
import re
import sys
import tempfile
import uuid
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from fact.core.light_sandbox import LABEL_LIGHT
from fact.core.logging import get_logger
from fact.core.machine_docker import limits_help
from fact.core.runner_settings import RunnerPool
from fact.core.sandboxes import LABEL_RUN, container_name, volume_name
from fact.worker.runners.base import ExecExit, ExecLine, ExecOutput, RunnerError
from fact.worker.runners.process import spawn, stream

log = get_logger(__name__)

DOCKER = "docker"  # the CLI, found on PATH
REPOS = PurePosixPath("/repos")  # a light container's repository cache (`repo_cache`)
TOOLS = PurePosixPath("/opt/fact-runner/tools")  # the tools volume, read-only: fact's own betterleaks (`sandbox_tools`)
HARNESS = PurePosixPath("/opt/fact-runner/harness")  # the harness volume, read-only: `fact-harness` (`sandbox_harness`)
WORKSPACE = PurePosixPath("/workspace")
USER = "fact"
SH = "/bin/sh"
CLI_TIMEOUT = 300.0  # `docker run` may wait on a busy daemon
KILL_TIMEOUT = 30.0
# `$0` is the pid file, left for the kill to read and remove; the wrapper stays the group's leader so the group id is
# its pid
_WRAPPER = 'echo $$ > "$0"; "$@"'
_KILL_GROUP = '[ -s "$0" ] && kill -KILL -- "-$(cat "$0")" 2>/dev/null; rm -f "$0"; true'
# a stopped or canceled command may not have written its pid yet: wait up to 5 s for it
_KILL = 'i=0; while [ ! -s "$0" ] && [ $i -lt 50 ]; do sleep 0.1; i=$((i+1)); done; ' + _KILL_GROUP
# what Docker, or its runtime, says when it lacks the controller of a limit: it refuses the CPU's, but starts the
# container without the memory's or the processes' ("discarded"). One on swap alone is no limit of fact's
_LIMIT_REFUSED = re.compile(
    r"cgroup is not mounted|requested cgroup controller|(cpu|memory|pids)\.max.*no such file", re.IGNORECASE
)
_LIMIT_DROPPED = re.compile(r"limit(ation)? discarded", re.IGNORECASE)
_HOST_CWD = Path(tempfile.gettempdir())  # the client touches no file; any existing folder will do


@dataclass(frozen=True)
class ExecOptions:
    """How the docker runner runs a command in the container: its timeout, its standard input, stderr merged or not."""

    timeout: float | None = None
    stdin: bytes | None = None
    merge_stderr: bool = True


def _hardening(pool: RunnerPool) -> list[str]:
    return [
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--memory", pool.memory,
        "--cpus", str(pool.cpus),
        "--pids-limit", str(pool.pids),
    ]  # fmt: skip


def run_args(  # noqa: PLR0913 - the run, its image and its pool's and workflow's arguments, and its volumes
    run_id: str,
    image: str,
    pool: RunnerPool,
    sandbox_args: Sequence[str],
    repos_volume: str | None = None,
    *,
    tools_volume: str | None = None,
    harness_volume: str | None = None,
) -> list[str]:
    """
    `docker run` arguments: fact's hardening, then the pool's `run_args`, then the workflow's, so the most specific wins.

    `RunnerError` when the pool refuses one of the workflow's arguments (`RunnerPool.refused_sandbox_args`): the version
    was refused when it loaded, and this checks again just before the container starts.

    The only mounts are the run's named volume, the tools volume read-only (`sandbox_tools`: the push check's
    betterleaks), the harness volume read-only (`sandbox_harness`: `fact-harness` at the factory SHA, which a later run
    executes too) and, for a light workspace, its repository cache volume at `/repos`, read-only (`repo_cache`): no
    bind mount, no Docker socket.
    """
    _check_sandbox_args(pool, sandbox_args)
    own = _own(container_name(run_id), f"{LABEL_RUN}={run_id}", volume_name(run_id))
    own += _read_only(tools_volume, harness_volume, repos_volume)
    return ["run", "--detach", *_hardening(pool), *own, *pool.run_args, *sandbox_args, image, "sleep", "infinity"]


def light_run_args(  # noqa: PLR0913 - the container, its image and its pool's and workflow's arguments, and its volumes
    name: str,
    image: str,
    pool: RunnerPool,
    sandbox_args: Sequence[str],
    repos_volume: str,
    *,
    tools_volume: str | None = None,
    harness_volume: str | None = None,
) -> list[str]:
    """
    `docker run` arguments of a pool's shared light container (`fact.core.light_sandbox`): as a run's, but its own.

    Labeled with the pool's key instead of a run, its volume (named as it) at `/workspace` holding one folder per
    session; the same read-only mounts as a light run's container, and the same check of the workflow's arguments.
    """
    _check_sandbox_args(pool, sandbox_args)
    own = _own(name, f"{LABEL_LIGHT}={pool.name}", name)
    own += _read_only(tools_volume, harness_volume, repos_volume)
    return ["run", "--detach", *_hardening(pool), *own, *pool.run_args, *sandbox_args, image, "sleep", "infinity"]


def _check_sandbox_args(pool: RunnerPool, sandbox_args: Sequence[str]) -> None:
    if refused := pool.refused_sandbox_args(sandbox_args):
        msg = f"runner pool {pool.name} refuses the workflow's sandbox_args: {', '.join(map(str, refused))}"
        raise RunnerError(msg)


def _own(name: str, label: str, volume: str) -> list[str]:
    return [
        "--name", name,
        "--init",
        "--user", USER,
        "--label", label,
        "--mount", f"type=volume,source={volume},target={WORKSPACE}",
        "--workdir", str(WORKSPACE),
    ]  # fmt: skip


def _read_only(tools_volume: str | None, harness_volume: str | None, repos_volume: str | None) -> list[str]:
    own: list[str] = []
    if tools_volume is not None:
        own += ["--mount", f"type=volume,source={tools_volume},target={TOOLS},readonly"]
    if harness_volume is not None:
        own += ["--mount", f"type=volume,source={harness_volume},target={HARNESS},readonly"]
    if repos_volume is not None:
        own += ["--mount", f"type=volume,source={repos_volume},target={REPOS},readonly"]
    return own


def cache_container(run_id: str) -> str:
    """Name the short-lived container in which fact alone refreshes a run's repository cache (`docker_cache`)."""
    return f"{container_name(run_id)}-cache"


def cache_run_args(
    run_id: str, image: str, pool: RunnerPool, repos_volume: str, workspace_volume: str | None = None
) -> list[str]:
    """
    `docker run` arguments of the cache container: the run's hardening and the pool's `run_args`, the cache writable.

    It mounts nothing else and takes none of the workflow's `sandbox_args`; it runs only fact's own git commands. A
    dry run's (`workspace_volume`) mounts the run's volume at `/workspace` too, where it makes the run's clones
    (`docker_dry`), so the run's own container never mounts the cache.
    """
    own = [
        "--name", cache_container(run_id),
        "--init",
        "--user", USER,
        "--label", f"{LABEL_RUN}={run_id}",
        "--mount", f"type=volume,source={repos_volume},target={REPOS}",
        "--workdir", str(REPOS),
    ]  # fmt: skip
    if workspace_volume is not None:
        own += ["--mount", f"type=volume,source={workspace_volume},target={WORKSPACE}"]
    return ["run", "--detach", *_hardening(pool), *own, *pool.run_args, image, "sleep", "infinity"]


async def docker(args: Sequence[str], timeout: float = CLI_TIMEOUT) -> tuple[int, list[str]]:  # noqa: ASYNC109
    """Run `docker <args>`; return its exit code and merged output lines."""
    try:
        proc = await spawn([DOCKER, *args], _HOST_CWD, dict(os.environ))
    except FileNotFoundError as exc:
        msg = f"{DOCKER}: command not found; the docker runner pool needs the Docker CLI"
        raise RunnerError(msg) from exc
    lines: list[str] = []
    code = -1
    async for item in stream(proc, timeout):
        if isinstance(item, ExecLine):
            lines.append(item.text)
        elif isinstance(item, ExecExit):
            code = item.exit_code
    return code, lines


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


async def remove(run_id: str) -> None:
    """Remove the run's container, its cache container and its volume; each may already be gone."""
    await docker_ok(["rm", "--force", "--volumes", container_name(run_id), cache_container(run_id)])
    await docker_ok(["volume", "rm", "--force", volume_name(run_id)])


async def exec_stream(  # noqa: PLR0913 - options are keyword-only
    container: str,
    argv: Sequence[str],
    workdir: PurePosixPath,
    env: Mapping[str, str],
    timeout: float | None,  # noqa: ASYNC109 - enforced by `stream`
    *,
    stdin: bytes | None = None,
    merge_stderr: bool = True,
) -> AsyncIterator[ExecOutput]:
    """
    Run `argv` in the running container; when it ends (exit, timeout or cancel) kill its process group inside.

    With `stdin`, the command reads it on its standard input (`docker exec --interactive`); without, its stdin is
    closed. Without a TTY `docker exec` keeps the command's stderr apart, so `merge_stderr=False` gets it as such.
    """
    pidfile = f"/tmp/fact-exec-{uuid.uuid4().hex}.pid"  # noqa: S108 - the container's own /tmp
    names = [flag for name in sorted(env) for flag in ("--env", name)]
    interactive = ["--interactive"] if stdin is not None else []
    wrapped = [container, SH, "-c", _WRAPPER, pidfile, *argv]
    args = [DOCKER, "exec", *interactive, "--workdir", str(workdir), *names, *wrapped]
    proc = await spawn(args, _HOST_CWD, {**os.environ, **env}, pipe_stdin=stdin is not None, merge_stderr=merge_stderr)
    ended = False
    try:
        async for item in stream(proc, timeout, stdin=stdin):
            if isinstance(item, ExecExit):
                # after a normal exit the pid file is written (or never will be): no need to wait for it
                await _kill_group(container, pidfile, wait=item.timed_out)
                ended = True
            yield item
    finally:
        if not ended:  # canceled, or the caller stopped reading
            await _kill_group(container, pidfile, wait=True)


async def _kill_group(container: str, pidfile: str, *, wait: bool) -> None:
    script = _KILL if wait else _KILL_GROUP
    code, lines = await docker(["exec", container, SH, "-c", script, pidfile], KILL_TIMEOUT)
    if code != 0:
        log.warning("exec_kill_failed", container=container, exit_code=code, output=lines[-5:])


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
