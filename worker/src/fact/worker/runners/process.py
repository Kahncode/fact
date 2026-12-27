"""Subprocess helpers: the inherited environment, streaming output and stdin, stopping a whole process tree."""

import asyncio
import contextlib
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from fact.worker.runners.base import ExecExit, ExecLine, ExecOutput

LINE_LIMIT = 1 << 26  # one line of an agent's raw stream carries a whole tool result
DROPPED_LINE = '{"type":"fact_dropped_line","reason":"line too long"}'
STDERR_GRACE = 5.0  # seconds stderr may stay open after stdout closed and the process exited
DRAIN_S = 5.0  # seconds to read what a command killed at its timeout had written
_CHUNK = 1 << 16
_QUEUED = 1024  # lines read ahead of the consumer
_IS_WINDOWS = sys.platform == "win32"


def build_env(extra: Mapping[str, str] | None) -> dict[str, str]:
    """
    Return the worker's own environment plus what the caller passes: a local machine is a trusted environment.
    """
    return {**os.environ, **(extra or {})}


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


async def ask_to_stop(proc: asyncio.subprocess.Process) -> None:
    """
    Ask the process and its group to stop: SIGTERM, on Windows Ctrl-Break.

    Windows sends it only from a process with a console, to one sharing it: without, nothing is asked and the kill after
    the grace ends the tree.
    """
    with contextlib.suppress(OSError, ValueError):
        if sys.platform == "win32":
            proc.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            os.killpg(proc.pid, signal.SIGTERM)


# cmd.exe re-parses these in the arguments of a `.cmd`/`.bat`, and `list2cmdline` does not escape them
CMD_SPECIAL = frozenset('"&|<>^%!\r\n')
BATCH_SUFFIXES = frozenset({".cmd", ".bat"})


class UnsafeBatchArgumentError(OSError):
    """A `.cmd`/`.bat` would get an argument cmd.exe re-parses: refused rather than escaped (see docs/as-built/harness-adapters.md)."""


def resolve(argv0: str, env: Mapping[str, str], cwd: Path) -> str:
    """
    Return `argv0` found on the `PATH` of `env`, or unchanged when it holds a directory part or nothing matches.

    Windows `CreateProcess` adds only `.exe` to a bare name, so a `.cmd` or `.bat` shim (`pnpm`, `npm`) is found
    only by this lookup, which tries every `PATHEXT` extension. Each entry is searched on its own, a relative one
    under `cwd` (the command's folder, not the worker's), and the worker's own folder is never searched. A name found
    nowhere is passed on as it is, so the OS error says what is missing.
    """
    if Path(argv0).name != argv0:
        return argv0
    path = next((v for k, v in env.items() if k.upper() == "PATH"), None) if _IS_WINDOWS else env.get("PATH")
    for entry in (path or "").split(os.pathsep):
        # a name with a folder part: `which` checks just that folder, with PATHEXT, and never the current directory
        if entry and (found := shutil.which(os.path.join(cwd, entry, argv0))) is not None:  # noqa: PTH118
            return found
    return argv0


def check_batch_args(argv: Sequence[str]) -> None:
    """Raise `UnsafeBatchArgumentError` when `argv[0]` is a `.cmd`/`.bat` and an argument holds a cmd.exe metacharacter."""
    if Path(argv[0]).suffix.lower() not in BATCH_SUFFIXES:
        return
    for arg in argv[1:]:
        if any(c in CMD_SPECIAL for c in arg):
            msg = f"argument {arg!r} is unsafe for {Path(argv[0]).name}: cmd.exe would re-parse it"
            raise UnsafeBatchArgumentError(msg)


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

    On Windows a bare `argv[0]` is looked up on the `PATH` of `env` (see `resolve`); elsewhere `exec` does that
    itself after moving to `cwd`. A `.cmd`/`.bat` runs through cmd.exe, so an argument it would re-parse raises
    `UnsafeBatchArgumentError`, an `OSError`: the command does not start.

    By default stdin is closed and stderr is merged into stdout; `pipe_stdin` and `merge_stderr=False` give separate
    pipes instead.
    """
    group: dict[str, Any] = (
        {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if _IS_WINDOWS else {"start_new_session": True}
    )
    executable = argv[0]
    if _IS_WINDOWS:
        executable = resolve(executable, env, cwd)
        check_batch_args([executable, *argv[1:]])
    return await asyncio.create_subprocess_exec(
        executable,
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
        assert proc.stdout is not None  # noqa: S101 - always piped
        self._proc = proc
        self._remaining = remaining
        self._queue: asyncio.Queue[ExecLine | bool] = asyncio.Queue(_QUEUED)
        self._open = {False} | ({True} if proc.stderr is not None else set())
        self._grace_until: float | None = None
        self.tasks = [asyncio.create_task(_pump(proc.stdout, self._queue, stderr=False))]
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


async def _stop_at(timeout: float, stop: Callable[[], Awaitable[None]]) -> None:  # noqa: ASYNC109 - when, not how long
    await asyncio.sleep(timeout)
    await stop()


async def stream(
    proc: asyncio.subprocess.Process,
    timeout: float | None,  # noqa: ASYNC109
    *,
    stdin: bytes | None = None,
    grace: float = 0.0,
    stop: Callable[[], Awaitable[None]] | None = None,
) -> AsyncIterator[ExecOutput]:
    """
    Yield output lines, then an `ExecExit`. On timeout or cancellation the whole tree is killed.

    With `grace`, the timeout first asks the command to stop (`stop`, by default `ask_to_stop`) and kills the tree only
    `grace` seconds later; the exit says `timed_out` either way. What a command killed at its timeout had written is
    read before the exit.

    `stdin` is written to the process (spawned with `pipe_stdin`) while its output is read. A process spawned with
    `merge_stderr=False` yields its stderr lines with `ExecLine.stderr` set.
    """
    started = time.monotonic()
    deadline = None if timeout is None else started + timeout + grace
    timed_out = False

    def remaining() -> float | None:
        return None if deadline is None else max(deadline - time.monotonic(), 0.0)

    lines = _Lines(proc, remaining)
    tasks = [*lines.tasks, *([asyncio.create_task(_feed(proc, stdin))] if stdin is not None else [])]
    asking: asyncio.Task[None] | None = None
    if timeout is not None and grace > 0:
        asking = asyncio.create_task(_stop_at(timeout, stop or (lambda: ask_to_stop(proc))))
        tasks.append(asking)
    try:
        try:
            async for item in lines:
                yield item
            await asyncio.wait_for(proc.wait(), remaining())  # stdout can close while the process keeps running
            timed_out = asking is not None and timeout is not None and time.monotonic() - started >= timeout
        except TimeoutError:
            timed_out = True
            await kill_tree(proc)
            deadline = time.monotonic() + DRAIN_S
            with contextlib.suppress(TimeoutError):
                async for item in lines:
                    yield item
    finally:
        await kill_tree(proc)  # also runs when the consumer stops early or the task is canceled
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    await proc.wait()
    yield ExecExit(exit_code=-1 if timed_out else proc.returncode or 0, timed_out=timed_out)
