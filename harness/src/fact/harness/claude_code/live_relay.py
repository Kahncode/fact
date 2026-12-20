"""
The relay of a live Claude Code session (`fact.harness.claude_code.live`): its own process, holding one `claude`.

The live process is `Relay` run by `fact.harness.claude_code.live_launch` (`python -m
fact.harness.claude_code.live_launch serve`, detached by a `launch` step so the runner's kill of the harness does not
reach it). It holds `claude -p --input-format stream-json --replay-user-messages ...` and listens for one turn at a
time: a connection sends a JSON line (`token`, `uuid`, `message`, `keep_alive_s`), gets a `hello` line (`api_ms`, the
running `duration_api_ms` before the turn), then every line `claude` writes, as it writes it, until it disconnects.
The first turn also gives `initialize` (Claude Code's own control request: the instructions as `appendSystemPrompt`,
the answer schema as `jsonSchema`) and `setup`, their hash, which the relay sends `claude` before the message and
then names in its records: so a `claude` can start before anyone knows its instructions (a prepared session).
Control lines carry the key `fact_live`; no stream-json line has it. The relay ends `claude` and itself after
`keep_alive_s` without a turn, when its record file is removed, when a client leaves before its turn's `result` (a
canceled turn: at once, its own process group killed, `claude` and its tools with it), on a `stop` line (`token`,
`stop`: it replies `stopped`, then ends the same way) and when `claude` exits.
"""

import asyncio
import contextlib
import json
import os
import secrets
import sys
import time
from collections import deque
from pathlib import Path
from typing import Any

from fact.core.live_sessions import (
    CONTROL,
    LiveRecord,
    end_process,
    read_record,
    relay_record,
    session_record,
    stopped_line,
    write_record,
)
from fact.harness.claude_code.collector import parse_line
from fact.harness.process import lines

REQUEST_TIMEOUT_S = 30.0  # for a connection's first line
WATCH_INTERVAL_S = 1.0  # how often the relay checks its keep-alive and its record; passed in its config
STOP_GRACE_S = 5.0  # between closing `claude`'s stdin and killing it
BUFFERED_LINES = 1000  # what `claude` writes between turns, for the next turn's raw transcript
STDERR_TAIL = 4096
_LIMIT = 1 << 26  # a stream-json line carries a whole tool result


def _control_line(**fields: object) -> bytes:
    return (json.dumps({CONTROL: fields}) + "\n").encode("utf-8")


# --- the relay, in its own process ----------------------------------------------------------------------------------


class Relay:
    """Holds one `claude` and relays one turn at a time; see the module's docstring."""

    def __init__(self, config: dict[str, Any]) -> None:
        self.argv: list[str] = config["argv"]
        self.root = Path(config["root"])  # the workspace root: the relay's records
        self.cwd = Path(config.get("cwd") or config["root"])  # where `claude` runs
        self.token: str = config["token"]
        self.fingerprint: str = config["fingerprint"]
        self.keep_alive_s = float(config["keep_alive_s"])
        self.watch_interval_s = float(config.get("watch_interval_s", WATCH_INTERVAL_S))
        self.started_at = time.time()
        self.pid = os.getpid()
        self.port = 0
        self.proc: asyncio.subprocess.Process | None = None
        self.server: asyncio.Server | None = None
        self.stdin: asyncio.StreamWriter | None = None
        self.client: asyncio.StreamWriter | None = None
        self.buffer: deque[str] = deque(maxlen=BUFFERED_LINES)
        self.message_id: str | None = None
        self.echoed = False
        self.turn_done = True
        self.api_ms = 0.0
        self.sessions: set[str] = set()
        self.deadline = time.monotonic() + self.keep_alive_s
        self.stderr_tail = ""
        self.setup: str | None = None  # what the first turn initialized `claude` with, hashed
        self.exited: bytes | None = None  # `claude` exited: the line that says so, for the turn
        self.stopping = asyncio.Event()

    def record(self, session_id: str | None = None) -> LiveRecord:
        return LiveRecord(
            pid=self.pid,
            port=self.port,
            token=self.token,
            fingerprint=self.fingerprint,
            started_at=self.started_at,
            session_id=session_id,
            setup=self.setup,
        )

    async def run(self) -> None:
        self.proc = await asyncio.create_subprocess_exec(
            *self.argv,
            cwd=self.cwd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=_LIMIT,
        )
        self.stdin = self.proc.stdin
        self.server = server = await asyncio.start_server(self._connection, "127.0.0.1", 0, limit=_LIMIT)
        self.port = server.sockets[0].getsockname()[1]
        write_record(relay_record(self.root, self.pid), self.record())
        _ready({"pid": self.pid, "port": self.port, "started_at": self.started_at})
        out, err = self.proc.stdout, self.proc.stderr
        if out is None or err is None:  # piped above
            return
        tasks = [asyncio.create_task(t) for t in (self._stdout(self.proc, out), self._stderr(err), self._watch())]
        try:
            await self.stopping.wait()
        finally:
            server.close()
            for task in tasks:
                task.cancel()
            await self._end_claude()
            self._remove_records()

    def _remove_records(self) -> None:
        relay_record(self.root, self.pid).unlink(missing_ok=True)
        for sid in self.sessions:
            path = session_record(self.root, sid)
            found = read_record(path)
            if found is not None and found.pid == self.pid:
                path.unlink(missing_ok=True)

    async def _end_claude(self) -> None:
        proc = self.proc
        if proc is None or proc.returncode is not None:
            return
        if proc.stdin is not None:
            with contextlib.suppress(OSError, RuntimeError):
                proc.stdin.close()
        try:
            await asyncio.wait_for(proc.wait(), STOP_GRACE_S)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()

    async def _watch(self) -> None:
        """End on the keep-alive passing without a turn, or the relay's record removed (a teardown)."""
        while True:
            await asyncio.sleep(self.watch_interval_s)
            idle = self.client is None and time.monotonic() > self.deadline
            if idle or not relay_record(self.root, self.pid).is_file():
                self.stopping.set()
                return

    async def _stderr(self, stderr: asyncio.StreamReader) -> None:
        async for text in lines(stderr):
            self.stderr_tail = (self.stderr_tail + text + "\n")[-STDERR_TAIL:]

    async def _stdout(self, proc: asyncio.subprocess.Process, stdout: asyncio.StreamReader) -> None:
        async for line in lines(stdout):
            self._observe(parse_line(line))
            await self._send(line.encode("utf-8") + b"\n", line)
        code = await proc.wait()
        self.exited = _control_line(exited=code, stderr=self.stderr_tail)
        if self.client is not None:
            await self._send(self.exited, None)
            self.stopping.set()
            return
        await asyncio.sleep(STOP_GRACE_S)  # a turn connecting meanwhile hears why (a resume that failed), then ends it
        if self.client is None:
            self.stopping.set()

    def _observe(self, message: dict[str, Any] | None) -> None:
        if message is None:
            return
        sid = message.get("session_id")
        if isinstance(sid, str) and sid not in self.sessions:
            self.sessions.add(sid)
            write_record(session_record(self.root, sid), self.record(sid))
        if message.get("type") == "user" and message.get("isReplay") and message.get("uuid") == self.message_id:
            self.echoed = True
        elif message.get("type") == "result":
            if self.echoed:
                self.turn_done = True  # before the line goes out: the client may leave once it has it
            if isinstance(api := message.get("duration_api_ms"), int | float):
                self.api_ms = float(api)

    async def _send(self, data: bytes, line: str | None) -> None:
        client = self.client
        if client is None:
            if line is not None:
                self.buffer.append(line)
            return
        with contextlib.suppress(OSError, RuntimeError):
            client.write(data)
            await client.drain()

    async def _connection(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            request = parse_line((await asyncio.wait_for(reader.readline(), REQUEST_TIMEOUT_S)).decode("utf-8"))
        except OSError, TimeoutError, ValueError:
            request = None
        token = request.get("token") if request else None
        if request is None or not isinstance(token, str) or not secrets.compare_digest(token, self.token):
            writer.close()
            return
        if request.get("stop"):
            await self._stop(writer)
            return
        if self.client is not None or not self.turn_done:
            writer.write(_control_line(busy=True))
            with contextlib.suppress(OSError, RuntimeError):
                await writer.drain()
            writer.close()
            return
        await self._turn(request, reader, writer)

    async def _stop(self, writer: asyncio.StreamWriter) -> None:
        """Reply `stopped`, then end with `claude` and its tools: the process group this relay leads."""
        with contextlib.suppress(OSError, RuntimeError):
            writer.write(stopped_line())
            await writer.drain()
        self._end_now()

    def _end_now(self) -> None:
        """
        Stop listening, remove the records and kill the process group this relay leads, `claude` and its tools with it.

        The port is closed first: a process killed closes its sockets in no set order (on Windows the asking side's
        connection may close before the listener), and whoever saw its connection close must find the port closed.
        """
        if self.server is not None:
            self.server.close()  # closes the listening socket now
        self._remove_records()
        end_process(self.pid)  # its own pid: its connections close as it dies, which an asking side waits for
        self.stopping.set()  # not the group's leader (never, once launched): end as on an idle stop

    async def _turn(self, request: dict[str, Any], reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        stdin = self.stdin
        if isinstance(keep := request.get("keep_alive_s"), int | float) and keep > 0:
            self.keep_alive_s = float(keep)
        self.client, self.message_id, self.echoed, self.turn_done = writer, str(request.get("uuid")), False, False
        writer.write(_control_line(hello=True, api_ms=self.api_ms))
        while self.buffer:  # what `claude` wrote since the last turn, for this one's raw transcript
            writer.write(self.buffer.popleft().encode("utf-8") + b"\n")
        if self.exited is not None:
            writer.write(self.exited)
        try:
            await writer.drain()
            if self.exited is not None or stdin is None:
                return
            if isinstance(initialize := request.get("initialize"), dict) and self.setup is None:
                stdin.write(_initialize_line(initialize))
                self._set_up(str(request.get("setup") or ""))
            stdin.write(str(request.get("message")).encode("utf-8") + b"\n")
            await stdin.drain()
            while await reader.read(1 << 16):  # the client sends nothing more: it leaves once it has its result
                pass
        except OSError, RuntimeError:
            pass
        finally:
            self.client = None
            writer.close()
            self.deadline = time.monotonic() + self.keep_alive_s
            if not self.turn_done:  # canceled mid-turn: never answer it to a later turn, which resumes instead
                self._end_now()

    def _set_up(self, setup: str) -> None:
        """Name the setup `claude` was given in every record of this relay."""
        self.setup = setup
        write_record(relay_record(self.root, self.pid), self.record())
        for sid in self.sessions:
            write_record(session_record(self.root, sid), self.record(sid))


def _initialize_line(fields: dict[str, Any]) -> bytes:
    """Claude Code's `initialize` control request, with the turn's instructions and answer schema."""
    request = {"subtype": "initialize", **fields}
    return (
        json.dumps({"type": "control_request", "request_id": "fact-initialize", "request": request}) + "\n"
    ).encode()


def _ready(fields: dict[str, Any]) -> None:
    """Print the ready line for the harness, then let go of the pipe it reads."""
    sys.stdout.write(json.dumps(fields) + "\n")
    sys.stdout.flush()
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, sys.stdout.fileno())
    os.close(devnull)
