"""
Run an agent CLI as a child of the harness: its prompt on stdin, its stdout line by line, the tail of its stderr.

The child stays in the harness's process group, so when the runner kills the harness's tree (a stop, a timeout) the
agent goes with it. The runner's signal to stop (`fact.harness.stopping`) stops the agent alone: it is terminated, and
killed if it still runs `STOP_GRACE_S` later, its output read to the end either way. A line over `LINE_LIMIT` bytes is replaced by `DROPPED_LINE`.
"""

import asyncio
import contextlib
import re
import sys
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from pathlib import Path

from fact.harness.stopping import on_stop

LINE_LIMIT = 1 << 26  # one line of a stream-json carries a whole tool result
DROPPED_LINE = '{"type":"fact_dropped_line","reason":"line too long"}'
STDERR_TAIL = 4096
STOP_GRACE_S = 10.0  # between terminating the agent and killing it, well within the runner's own grace
BATCH_SUFFIXES = frozenset({".cmd", ".bat"})
CMD_SPECIAL = frozenset('"&|<>^%!\r\n')
_CHUNK = 1 << 16
VERSION_TIMEOUT_S = 10.0  # how long an agent CLI's `--version` may take
VERSION_RE = re.compile(r"\d+\.\d+(?:\.\d+)?(?:[-+][0-9A-Za-z.+-]*)?")  # `0.46.0`, `2.1.331`, `1.0.0-beta.2`


class UnsafeBatchArgumentError(OSError):
    """A `.cmd`/`.bat` would get an argument cmd.exe re-parses: refused rather than escaped."""


def check_batch_args(argv: Sequence[str]) -> None:
    """Raise `UnsafeBatchArgumentError` when `argv[0]` is a `.cmd`/`.bat` and an argument holds a cmd.exe metacharacter."""
    if Path(argv[0]).suffix.lower() not in BATCH_SUFFIXES:
        return
    for arg in argv[1:]:
        if any(c in CMD_SPECIAL for c in arg):
            msg = f"argument {arg!r} is unsafe for {Path(argv[0]).name}: cmd.exe would re-parse it"
            raise UnsafeBatchArgumentError(msg)


async def lines(reader: asyncio.StreamReader) -> AsyncIterator[str]:
    """Split output into lines; a line over `LINE_LIMIT` bytes is dropped whole and replaced by `DROPPED_LINE`."""
    limit = LINE_LIMIT  # read at each call, so a test can lower it
    buf = bytearray()
    dropping = False
    while chunk := await reader.read(_CHUNK):
        buf += chunk
        while (nl := buf.find(b"\n")) >= 0:
            line = bytes(buf[:nl])
            del buf[: nl + 1]
            if dropping:
                dropping = False
            elif len(line) > limit:
                yield DROPPED_LINE
            else:
                yield line.decode("utf-8", errors="replace").removesuffix("\r")
        if len(buf) > limit and not dropping:
            yield DROPPED_LINE
            dropping = True
        if dropping:
            buf.clear()
    if buf and not dropping:
        yield bytes(buf).decode("utf-8", errors="replace").removesuffix("\r")


class Child:
    """
    A running agent CLI: iterate `stdout()`, then `wait()` for its exit code; `stderr_tail` keeps its last bytes.

    Its stdin gets `stdin` and is closed, unless `keep_open`: then `send` writes more and `close_stdin` closes it.
    """

    def __init__(self, proc: asyncio.subprocess.Process, stdin: bytes, *, keep_open: bool = False) -> None:
        self._proc = proc
        self.stderr_tail = ""
        self._keep_open = keep_open
        self._fed = asyncio.create_task(self._feed(stdin))
        self._tasks = [self._fed, asyncio.create_task(self._stderr())]
        self._killing: asyncio.TimerHandle | None = None
        self._forget_stop = on_stop(self.stop)

    @classmethod
    async def start(
        cls, argv: Sequence[str], cwd: Path, env: Mapping[str, str], stdin: bytes, *, keep_open: bool = False
    ) -> Child:
        if sys.platform == "win32":
            check_batch_args(argv)
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=cwd,
            env=dict(env),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        return cls(proc, stdin, keep_open=keep_open)

    async def _feed(self, data: bytes) -> None:
        stdin = self._proc.stdin
        assert stdin is not None  # noqa: S101
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            stdin.write(data)
            await stdin.drain()
        if not self._keep_open:
            self.close_stdin()

    async def send(self, data: bytes) -> bool:
        """Write more to a kept-open stdin, after what came before; False when the agent no longer reads it."""
        stdin = self._proc.stdin
        await self._fed
        if stdin is None or stdin.is_closing():
            return False
        try:
            stdin.write(data)
            await stdin.drain()
        except BrokenPipeError, ConnectionResetError:
            return False
        return True

    def close_stdin(self) -> None:
        with contextlib.suppress(OSError):
            if self._proc.stdin is not None:
                self._proc.stdin.close()

    async def _stderr(self) -> None:
        assert self._proc.stderr is not None  # noqa: S101
        with contextlib.suppress(OSError):
            async for text in lines(self._proc.stderr):
                self.stderr_tail = (self.stderr_tail + text + "\n")[-STDERR_TAIL:]

    def stdout(self) -> AsyncIterator[str]:
        assert self._proc.stdout is not None  # noqa: S101
        return lines(self._proc.stdout)

    async def wait(self) -> int:
        code = await self._proc.wait()
        self._ended()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        return code

    def stop(self) -> None:
        """Ask the agent to end, and kill it if it does not within `STOP_GRACE_S`; its output is still read whole."""
        with contextlib.suppress(ProcessLookupError):
            self._proc.terminate()
        self._killing = asyncio.get_running_loop().call_later(STOP_GRACE_S, self._kill)

    def _kill(self) -> None:
        with contextlib.suppress(ProcessLookupError):
            self._proc.kill()

    def _ended(self) -> None:
        self._forget_stop()
        if self._killing is not None:
            self._killing.cancel()

    def kill(self) -> None:
        self._ended()
        self._kill()
        for task in self._tasks:
            task.cancel()


async def cli_version(binary: Sequence[str], cwd: Path, env: Mapping[str, str]) -> str | None:
    """
    Return the version an agent CLI reports (`<binary> --version`), or None when it reports none.

    The version is the first version number in its output (`codex-cli 0.46.0` gives `0.46.0`); a CLI that cannot
    start, fails, prints no such number or takes over `VERSION_TIMEOUT_S` gives None, never a guess.
    """
    argv = [*binary, "--version"]
    try:
        child = await Child.start(argv, cwd, env, b"")
    except OSError:
        return None
    out: list[str] = []
    try:
        async with asyncio.timeout(VERSION_TIMEOUT_S):
            out = [line async for line in child.stdout()]
            code = await child.wait()
    except TimeoutError:
        child.kill()
        return None
    if code != 0:
        return None
    match = VERSION_RE.search("\n".join(out))
    return match.group(0) if match else None


async def ask_once[T](  # noqa: PLR0913 - the question's parts
    argv: Sequence[str],
    cwd: Path,
    env: Mapping[str, str],
    question: bytes,
    answer: Callable[[str], T | None],
    *,
    within_s: float,
) -> T | None:
    """
    Start `argv`, give it `question` on stdin (then closed) and return the first of its lines `answer` reads.

    None when it cannot start, answers nothing, or takes over `within_s` seconds: then it is killed, and waited for.
    """
    try:
        child = await Child.start(argv, cwd, env, question)
    except OSError:
        return None
    found: T | None = None
    try:
        async with asyncio.timeout(within_s):
            async for line in child.stdout():
                if found is None:
                    found = answer(line)
            await child.wait()
    except TimeoutError:
        child.kill()
        await child.wait()
    except BaseException:
        child.kill()
        raise
    return found


__all__ = [
    "DROPPED_LINE",
    "LINE_LIMIT",
    "Child",
    "UnsafeBatchArgumentError",
    "ask_once",
    "check_batch_args",
    "cli_version",
]
