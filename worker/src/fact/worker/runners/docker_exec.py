"""
Commands run inside the run's container (`docker exec`), and how one is stopped there.

Every `docker exec` process is already the leader of its own process group. The command runs under a small `/bin/sh`
wrapper (by its absolute path: the agent can put its own `sh` on `PATH`) that writes its pid (so the group id) to a file
in the container's `/tmp` and stays the group's leader. When the command ends, a second `docker exec` kills that group,
since killing the `docker` client stops nothing inside: on timeout or cancel to stop the command, and after a normal exit
too, so background children (`server &`) die with the command as they do with the local runner. A timeout with a grace
first sends the group SIGTERM: the wrapper traps it, so it outlives the signal until its command ended.
"""

import os
import uuid
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

from fact.core.logging import get_logger
from fact.worker.runners import docker_cli
from fact.worker.runners.base import ExecExit, ExecOutput
from fact.worker.runners.process import spawn, stream

log = get_logger(__name__)

KILL_TIMEOUT = 30.0
# `$0` is the pid file, left for the kill to read and remove; the wrapper stays the group's leader so the group id is
# its pid
_WRAPPER = 'echo $$ > "$0"; trap : TERM; "$@"; exit $?'
_TERM_GROUP = '[ -s "$0" ] && kill -TERM -- "-$(cat "$0")" 2>/dev/null; true'
_KILL_GROUP = '[ -s "$0" ] && kill -KILL -- "-$(cat "$0")" 2>/dev/null; rm -f "$0"; true'
# a stopped or canceled command may not have written its pid yet: wait up to 5 s for it
_KILL = 'i=0; while [ ! -s "$0" ] && [ $i -lt 50 ]; do sleep 0.1; i=$((i+1)); done; ' + _KILL_GROUP


@dataclass(frozen=True)
class ExecOptions:
    """How a command runs in the container: its timeout and grace, its standard input, stderr merged or not."""

    timeout: float | None = None
    stdin: bytes | None = None
    merge_stderr: bool = True
    grace: float = 0.0  # seconds between asking the command to stop at its timeout and killing it


async def exec_stream(
    container: str, argv: Sequence[str], workdir: PurePosixPath, env: Mapping[str, str], options: ExecOptions
) -> AsyncIterator[ExecOutput]:
    """
    Run `argv` in the running container; when it ends (exit, timeout or cancel) kill its process group inside.

    With `stdin`, the command reads it on its standard input (`docker exec --interactive`); without, its stdin is
    closed. Without a TTY `docker exec` keeps the command's stderr apart, so `merge_stderr=False` gets it as such.
    """
    pidfile = f"/tmp/fact-exec-{uuid.uuid4().hex}.pid"  # noqa: S108 - the container's own /tmp
    names = [flag for name in sorted(env) for flag in ("--env", name)]
    stdin = options.stdin
    interactive = ["--interactive"] if stdin is not None else []
    wrapped = [container, docker_cli.SH, "-c", _WRAPPER, pidfile, *argv]
    args = [docker_cli.DOCKER, "exec", *interactive, "--workdir", str(workdir), *names, *wrapped]
    proc = await spawn(
        args,
        docker_cli.HOST_CWD,
        {**os.environ, **env},
        pipe_stdin=stdin is not None,
        merge_stderr=options.merge_stderr,
    )

    async def ask_to_stop() -> None:
        await _signal_group(container, pidfile, _TERM_GROUP)

    ended = False
    try:
        async for item in stream(proc, options.timeout, stdin=stdin, grace=options.grace, stop=ask_to_stop):
            if isinstance(item, ExecExit):
                # after a normal exit the pid file is written (or never will be): no need to wait for it
                await _signal_group(container, pidfile, _KILL if item.timed_out else _KILL_GROUP)
                ended = True
            yield item
    finally:
        if not ended:  # canceled, or the caller stopped reading
            await _signal_group(container, pidfile, _KILL)


async def _signal_group(container: str, pidfile: str, script: str) -> None:
    code, lines = await docker_cli.docker(["exec", container, docker_cli.SH, "-c", script, pidfile], KILL_TIMEOUT)
    if code != 0:
        log.warning("exec_signal_failed", container=container, exit_code=code, output=lines[-5:])
