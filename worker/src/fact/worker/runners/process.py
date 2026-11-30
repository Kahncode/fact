"""Subprocess helpers: the inherited environment, streaming output and stdin, killing a whole process tree."""

import asyncio
import contextlib
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from fact.worker.runners.base import ExecExit, ExecLine, ExecOutput

LINE_LIMIT = 1 << 26  # one line of Claude Code's stream-json carries a whole tool result
DROPPED_LINE = '{"type":"fact_dropped_line","reason":"line too long"}'
STDERR_GRACE = 5.0  # seconds stderr may stay open after stdout closed and the process exited
_CHUNK = 1 << 16
_QUEUED = 1024  # lines read ahead of the consumer
_IS_WINDOWS = sys.platform == "win32"


# Set by a Claude Code session the worker was started from (`CLAUDE_CODE_ENTRYPOINT=cli`): passed on, it would label
# every session the worker runs, so only a caller that means it (the `claude_entrypoint` experiment) sets it.
NOT_INHERITED = frozenset({"CLAUDE_CODE_ENTRYPOINT"})


def build_env(extra: Mapping[str, str] | None) -> dict[str, str]:
    """
    Return the worker's own environment plus what the caller passes: a local machine is a trusted environment.

    The variables in `NOT_INHERITED` come only from the caller, never from the worker's environment.
    """
    inherited = {k: v for k, v in os.environ.items() if k.upper() not in NOT_INHERITED}
    return {**inherited, **(extra or {})}


async def kill_tree(proc: asyncio.subprocess.Process) -> None:
    """Kill the process and every descendant. On Windows a descendant of an already-dead leader is not reachable."""
    if _IS_WINDOWS:
        if proc.returncode is None:
            killer = await asyncio.create_subprocess_exec(
                "taskkill",
                "/PID",
                str(proc.pid),
                "/T",
                "/F",
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            await killer.wait()
    else:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)  # the group outlives its leader while any member runs
    with contextlib.suppress(ProcessLookupError):
        proc.kill()


def resolve(argv0: str, env: Mapping[str, str]) -> str:
    """
    Return `argv0` found on the `PATH` of `env`, or unchanged when it holds a directory part or nothing matches.

    Windows `CreateProcess` adds only `.exe` to a bare name, so a `.cmd` or `.bat` shim (`pnpm`, `npm`) is found
    only by this lookup, which tries every `PATHEXT` extension. A name found nowhere is passed on as it is, so the
    OS error says what is missing.
    """
    if Path(argv0).name != argv0:
        return argv0
    path = next((v for k, v in env.items() if k.upper() == "PATH"), None) if _IS_WINDOWS else env.get("PATH")
    if path is None:
        return argv0
    found = shutil.which(argv0, path=path)
    # on Windows `which` also looks in the worker's own folder first, which is not the command's
    return found if found is not None and Path(found).is_absolute() else argv0


async def spawn(
    argv: Sequence[str],
    cwd: Path,
    env: Mapping[str, str],
    *,
    pipe_stdin: bool = False,
    merge_stderr: bool = True,
) -> asyncio.subprocess.Process:
    """
    Start `argv` in its own process group so the tree can be killed.

    A bare `argv[0]` is looked up on the `PATH` of `env` (see `resolve`).

    By default stdin is closed and stderr is merged into stdout; `pipe_stdin` and `merge_stderr=False` give separate
    pipes instead.
    """
    group: dict[str, Any] = (
        {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if _IS_WINDOWS else {"start_new_session": True}
    )
    return await asyncio.create_subprocess_exec(
        resolve(argv[0], env),
        *argv[1:],
        cwd=cwd,
        env=dict(env),
        stdin=asyncio.subprocess.PIPE if pipe_stdin else subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT if merge_stderr else asyncio.subprocess.PIPE,
        **group,
    )


async def _lines(reader: asyncio.StreamReader) -> AsyncIterator[str]:
    """Split output into lines. A line over `LINE_LIMIT` bytes is dropped whole and replaced by `DROPPED_LINE`."""
    limit = LINE_LIMIT  # read at each call, so a test can lower it
    buf = bytearray()
    dropping = False  # inside an over-long line whose marker was already yielded
    while chunk := await reader.read(_CHUNK):
        buf += chunk
        while (nl := buf.find(b"\n")) >= 0:
            line = bytes(buf[:nl]).removesuffix(b"\r")
            del buf[: nl + 1]
            if dropping:
                dropping = False
            elif len(line) > limit:
                yield DROPPED_LINE
            else:
                yield _decode(line)
        if len(buf) > limit and not dropping:
            yield DROPPED_LINE
            dropping = True
        if dropping:
            buf.clear()
    if buf and not dropping:
        yield _decode(bytes(buf))


def _decode(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace").removesuffix("\r")


async def _pump(reader: asyncio.StreamReader, queue: asyncio.Queue[ExecLine | bool], *, stderr: bool) -> None:
    """Put every line of `reader` on `queue`, then `stderr` itself to say which pipe closed."""
    with contextlib.suppress(OSError):  # a pipe that breaks ends like one that closes
        async for text in _lines(reader):
            await queue.put(ExecLine(text, stderr=stderr))
    await queue.put(stderr)


async def _feed(proc: asyncio.subprocess.Process, data: bytes) -> None:
    """Write `data` to the process's stdin and close it; the process may exit before reading it all."""
    assert proc.stdin is not None  # noqa: S101
    with contextlib.suppress(BrokenPipeError, ConnectionResetError):
        proc.stdin.write(data)
        await proc.stdin.drain()
    proc.stdin.close()


class _Lines:
    """Lines of a process's stdout and (when apart) stderr, until both close; stderr gets a grace after stdout."""

    def __init__(self, proc: asyncio.subprocess.Process, remaining: Callable[[], float | None]) -> None:
        self._proc = proc
        self._remaining = remaining
        self._queue: asyncio.Queue[ExecLine | bool] = asyncio.Queue(_QUEUED)
        self._open = {False} | ({True} if proc.stderr is not None else set())
        self._grace_until: float | None = None
        self.tasks = [asyncio.create_task(_pump(proc.stdout, self._queue, stderr=False))]  # type: ignore[arg-type]
        if proc.stderr is not None:
            self.tasks.append(asyncio.create_task(_pump(proc.stderr, self._queue, stderr=True)))

    async def __aiter__(self) -> AsyncIterator[ExecLine]:
        while self._open:
            if False not in self._open and self._grace_until is None:
                # stdout closed: once the process is gone, a descendant may still hold stderr open (Windows)
                await asyncio.wait_for(self._proc.wait(), self._remaining())
                self._grace_until = time.monotonic() + STDERR_GRACE
            try:
                item = await asyncio.wait_for(self._queue.get(), self._wait())
            except TimeoutError:
                if self._grace_until is not None and time.monotonic() >= self._grace_until:
                    return
                raise
            if isinstance(item, bool):
                self._open.discard(item)
            else:
                yield item

    def _wait(self) -> float | None:
        remaining = self._remaining()
        if self._grace_until is None:
            return remaining
        grace = max(self._grace_until - time.monotonic(), 0.0)
        return grace if remaining is None else min(grace, remaining)


async def stream(
    proc: asyncio.subprocess.Process,
    timeout: float | None,  # noqa: ASYNC109
    *,
    stdin: bytes | None = None,
) -> AsyncIterator[ExecOutput]:
    """
    Yield output lines, then an `ExecExit`. On timeout or cancellation the whole tree is killed.

    `stdin` is written to the process (spawned with `pipe_stdin`) while its output is read. A process spawned with
    `merge_stderr=False` yields its stderr lines with `ExecLine.stderr` set.
    """
    deadline = None if timeout is None else time.monotonic() + timeout
    timed_out = False

    def remaining() -> float | None:
        return None if deadline is None else max(deadline - time.monotonic(), 0.0)

    lines = _Lines(proc, remaining)
    tasks = [*lines.tasks, *([asyncio.create_task(_feed(proc, stdin))] if stdin is not None else [])]
    try:
        try:
            async for item in lines:
                yield item
            await asyncio.wait_for(proc.wait(), remaining())  # stdout can close while the process keeps running
        except TimeoutError:
            timed_out = True
    finally:
        await kill_tree(proc)  # also runs when the consumer stops early or the task is cancelled
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    await proc.wait()
    yield ExecExit(exit_code=-1 if timed_out else proc.returncode or 0, timed_out=timed_out)
