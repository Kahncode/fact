"""
A live Claude Code session: one `claude` kept alive between an interactive step's turns, and a turn sent to it.

A request with `keep_alive_s` (`fact.core.harness_protocol.HarnessRequest`) runs its turn here instead of in a batch
`claude -p`. The harness looks for the session's live process (`fact.core.live_sessions`: its record names a pid, a
port on `127.0.0.1` and a token) and, when it is there, of the same launch (`fingerprint`) and younger than
`MAX_AGE_S`, sends it the turn; otherwise it asks the process the record names to stop (`request_stop`, which ends
nothing that does not hold the record's token), removes the record and starts a new one, `--resume`-ing the saved
session as a batch turn would: the live process is only a speed cache.

The live process is this module run as a relay (`python -m fact.harness.claude_code.live serve`, detached by a
`launch` step so the runner's kill of the harness does not reach it). It holds `claude -p --input-format stream-json
--replay-user-messages ...` and listens for one turn at a time: a connection sends a JSON line (`token`, `uuid`,
`message`, `keep_alive_s`), gets a `hello` line (`api_ms`, the running `duration_api_ms` before the turn), then every
line `claude` writes, as it writes it, until it disconnects. Control lines carry the key `fact_live`; no stream-json
line has it. The relay ends `claude` and itself after `keep_alive_s` without a turn, when its record file is removed,
when a client leaves before its turn's `result` (a canceled turn: at once, its own process group killed, `claude` and
its tools with it), on a `stop` line (`token`, `stop`: it replies `stopped`, then ends the same way) and when
`claude` exits.

The harness reads the relayed lines exactly as a batch `claude`'s stdout (raw transcript, events, `Collector`), from
the echo of its own message (`isReplay`, same uuid) to the first `result` after it.
"""

import asyncio
import contextlib
import hashlib
import json
import os
import secrets
import subprocess
import sys
import time
import uuid
from collections import deque
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from fact.core.harness_protocol import HarnessRequest, HarnessResult, ProgressEvent
from fact.core.live_sessions import (
    CONTROL,
    LiveRecord,
    end_process,
    read_record,
    relay_record,
    request_stop,
    session_record,
    stopped_line,
    write_record,
)
from fact.harness.claude_code import sessions
from fact.harness.claude_code.collector import Collector, parse_line, protocol_result
from fact.harness.claude_code.events import EventTranslator, is_partial
from fact.harness.process import lines
from fact.harness.protocol_io import Events

MODULE = "fact.harness.claude_code.live"
# A live `claude` keeps the environment of the turn that started it, a `docker` runner's GitHub read token included,
# which lasts an hour: an older process is ended and the turn starts a new one.
MAX_AGE_S = 40 * 60
# Minted per command by the runner: they change every turn and say nothing of how `claude` runs.
PER_COMMAND_ENV = frozenset({"GITHUB_TOKEN", "GH_TOKEN"})
RELAY_FLAGS = ("--input-format", "stream-json", "--replay-user-messages")
START_TIMEOUT_S = 60.0  # for the relay to start `claude` and listen
CONNECT_TIMEOUT_S = 10.0
REQUEST_TIMEOUT_S = 30.0  # for a connection's first line
WATCH_INTERVAL_S = 1.0  # how often the relay checks its keep-alive and its record; passed in its config
STOP_GRACE_S = 5.0  # between closing `claude`'s stdin and killing it
BUFFERED_LINES = 1000  # what `claude` writes between turns, for the next turn's raw transcript
STDERR_TAIL = 4096
_LIMIT = 1 << 26  # a stream-json line carries a whole tool result


def _control(line: str) -> dict[str, Any] | None:
    message = parse_line(line)
    found = message.get(CONTROL) if message is not None else None
    return found if isinstance(found, dict) else None


def _control_line(**fields: object) -> bytes:
    return (json.dumps({CONTROL: fields}) + "\n").encode("utf-8")


def relay_argv(argv: Sequence[str]) -> list[str]:
    """Return a batch `claude -p` command line with stream-json input and the echo of each message, after `-p`."""
    at = list(argv).index("-p") + 1
    return [*argv[:at], *RELAY_FLAGS, *argv[at:]]


def fingerprint(argv: Sequence[str], env: Mapping[str, str]) -> str:
    """How a `claude` was started, but which session it resumes: its command line and its environment, hashed."""
    args = list(argv)
    if "--resume" in args:
        at = args.index("--resume")
        del args[at : at + 2]
    kept = sorted((k, v) for k, v in env.items() if k.upper() not in PER_COMMAND_ENV)
    return hashlib.sha256(json.dumps([args, kept]).encode("utf-8")).hexdigest()


# --- the turn, in the harness ---------------------------------------------------------------------------------------


class _Turn:
    """A connection to a relay, its turn sent: `api_ms` is the relay's running `duration_api_ms` before it."""

    def __init__(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, message_id: str, api_ms: float
    ) -> None:
        self.reader, self.writer, self.message_id, self.api_ms = reader, writer, message_id, api_ms

    def is_echo(self, message: dict[str, Any]) -> bool:
        """Whether `message` is `claude`'s echo of this turn's message: the turn starts there."""
        return (
            message.get("type") == "user" and bool(message.get("isReplay")) and message.get("uuid") == self.message_id
        )

    def close(self) -> None:
        with contextlib.suppress(OSError, RuntimeError):
            self.writer.close()


async def _open_turn(record: LiveRecord, request: HarnessRequest, message_id: str) -> _Turn | None:
    """Connect to the relay and send the turn; None when it is gone, refuses or is busy with another turn."""
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection("127.0.0.1", record.port, limit=_LIMIT), CONNECT_TIMEOUT_S
        )
    except OSError, TimeoutError:
        return None
    message = {"type": "user", "uuid": message_id, "message": {"role": "user", "content": request.prompt}}
    turn = {
        "token": record.token,
        "uuid": message_id,
        "message": json.dumps(message),
        "keep_alive_s": request.keep_alive_s,
        "watch_interval_s": WATCH_INTERVAL_S,
    }
    try:
        writer.write((json.dumps(turn) + "\n").encode("utf-8"))
        await writer.drain()
        hello = _control((await asyncio.wait_for(reader.readline(), REQUEST_TIMEOUT_S)).decode("utf-8", "replace"))
    except OSError, TimeoutError, ValueError:
        hello = None
    if hello is None or not hello.get("hello"):
        with contextlib.suppress(OSError, RuntimeError):
            writer.close()
        return None
    api_ms = hello.get("api_ms")
    return _Turn(reader, writer, message_id, float(api_ms) if isinstance(api_ms, int | float) else 0.0)


def _forget(root: Path, record: LiveRecord) -> None:
    """Stop a live process that cannot take the turn, if it is still the one recorded, and remove its records."""
    request_stop(record)
    relay_record(root, record.pid).unlink(missing_ok=True)
    if record.session_id:
        session_record(root, record.session_id).unlink(missing_ok=True)


def _spawn(config: bytes, env: Mapping[str, str], cwd: Path) -> dict[str, Any]:
    """Start a relay through `launch` (which exits at once, leaving it detached); return its ready line."""
    launcher = subprocess.Popen(  # noqa: S603 - this interpreter, this module
        [sys.executable, "-P", "-m", MODULE, "launch"],
        cwd=cwd,
        env=dict(env),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    assert launcher.stdin is not None  # noqa: S101
    assert launcher.stdout is not None  # noqa: S101
    with launcher.stdin:
        launcher.stdin.write(config)
    with launcher.stdout:
        line = launcher.stdout.readline()  # the relay's, once it listens; empty when it failed
    launcher.wait()
    ready = parse_line(line.decode("utf-8", "replace"))
    return ready or {"error": "the live session's relay did not start"}


async def _start(
    argv: Sequence[str], env: Mapping[str, str], cwd: Path, request: HarnessRequest, print_: str
) -> LiveRecord | str:
    """Start a relay running `argv` (with `--resume` when the request resumes); its record, or why it did not start."""
    token = secrets.token_hex(16)
    config = {
        "argv": relay_argv(argv),
        "root": str(cwd),
        "token": token,
        "fingerprint": print_,
        "keep_alive_s": request.keep_alive_s,
        "watch_interval_s": WATCH_INTERVAL_S,
    }
    try:
        ready = await asyncio.wait_for(
            asyncio.to_thread(_spawn, json.dumps(config).encode("utf-8"), env, cwd), START_TIMEOUT_S
        )
    except (OSError, TimeoutError) as exc:
        return f"cannot start the live session's relay: {exc}"
    if "error" in ready or not isinstance(ready.get("port"), int) or not isinstance(ready.get("pid"), int):
        return str(ready.get("error") or ready)
    return LiveRecord(
        pid=ready["pid"], port=ready["port"], token=token, fingerprint=print_, started_at=float(ready["started_at"])
    )


async def _reach(
    request: HarnessRequest, events: Events, argv: Sequence[str], env: Mapping[str, str], cwd: Path
) -> _Turn | str:
    """Send the turn to the session's live process, else to a new one; the open turn, or why there is none."""
    print_ = fingerprint(argv, env)
    message_id = str(uuid.uuid4())
    sid = request.resume_session_id
    found = read_record(session_record(cwd, sid)) if sid else None
    if found is not None:
        fresh = found.fingerprint == print_ and time.time() - found.started_at < MAX_AGE_S
        turn = await _open_turn(found, request, message_id) if fresh else None
        if turn is not None:
            events.write(ProgressEvent(text=f"live session {sid}: its claude (relay pid {found.pid}) takes the turn"))
            return turn
        why = "another launch or too old" if not fresh else "gone or busy"
        events.write(ProgressEvent(text=f"live session {sid}: {why}; resuming it in a new claude"))
        await asyncio.to_thread(_forget, cwd, found)
    if sid:
        config = sessions.config_dir(cwd, in_container=request.isolation == "container")
        sessions.put_in_place(config, cwd, sid)
    started = await _start(argv, env, cwd, request, print_)
    if isinstance(started, str):
        return started
    turn = await _open_turn(started, request, message_id)
    if turn is None:
        await asyncio.to_thread(_forget, cwd, started)
        return "the live session's relay started but refused the turn"
    events.write(ProgressEvent(text=f"live session: a new claude (relay pid {started.pid}) takes the turn"))
    return turn


def _write_raw(line: str) -> None:
    sys.stdout.buffer.write(line.encode("utf-8") + b"\n")
    sys.stdout.buffer.flush()


async def _read_turn(turn: _Turn, collector: Collector, events: Events) -> tuple[int, str]:
    """
    Read the relayed lines as a batch `claude`'s stdout, from the echo of the turn's message to its `result`.

    Return the exit code and stderr to build the result with: 0 at the `result`, `claude`'s own when it exited first.
    """
    translator = EventTranslator(collector)
    echoed = False
    async for line in lines(turn.reader):
        if (control := _control(line)) is not None:
            if "exited" in control:  # `claude` exited before the turn's result
                return int(control.get("exited") or -1), str(control.get("stderr") or "")
            continue
        message = parse_line(line)
        if not is_partial(message):
            _write_raw(line)
        echoed = echoed or (message is not None and turn.is_echo(message))
        if message is None or not echoed:  # what came before the echo of this turn's message is not this turn's
            continue
        collector.add(message)
        for event in translator.events(message):
            events.write(event)
        if message.get("type") == "result":
            return 0, ""
    return -1, "the live session's relay closed the turn before its result"


async def run_live_turn(  # noqa: PLR0913 - the turn's parts
    request: HarnessRequest,
    events: Events,
    argv: Sequence[str],
    env: Mapping[str, str],
    *,
    cwd: Path,
    config: Path,
) -> HarnessResult:
    """Run one turn through the session's live `claude` (started when there is none) and return its result."""
    reached = await _reach(request, events, argv, env, cwd)
    if isinstance(reached, str):
        return HarnessResult(end="error", final_message=reached)
    collector = Collector(
        fresh=False
    )  # a live `claude`'s totals run over every turn it took, a resume's over earlier ones
    try:
        code, stderr = await _read_turn(reached, collector, events)
    finally:
        reached.close()
    result = collector.build(code, stderr)
    if collector.results and isinstance(api := collector.results[-1].get("duration_api_ms"), int | float):
        # a running total in a live process: the turn's own is what it added
        result = result.model_copy(update={"model_ms": api - reached.api_ms if api >= reached.api_ms else float(api)})
    return protocol_result(result, sessions.files_of(config, cwd, result.session_id))


# --- the relay, in its own process ----------------------------------------------------------------------------------


class Relay:
    """Holds one `claude` and relays one turn at a time; see the module's docstring."""

    def __init__(self, config: dict[str, Any]) -> None:
        self.argv: list[str] = config["argv"]
        self.root = Path(config["root"])
        self.token: str = config["token"]
        self.fingerprint: str = config["fingerprint"]
        self.keep_alive_s = float(config["keep_alive_s"])
        self.watch_interval_s = float(config.get("watch_interval_s", WATCH_INTERVAL_S))
        self.started_at = time.time()
        self.pid = os.getpid()
        self.port = 0
        self.proc: asyncio.subprocess.Process | None = None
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
        )

    async def run(self) -> None:
        self.proc = await asyncio.create_subprocess_exec(
            *self.argv,
            cwd=self.root,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=_LIMIT,
        )
        self.stdin = self.proc.stdin
        server = await asyncio.start_server(self._connection, "127.0.0.1", 0, limit=_LIMIT)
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
        """Remove the records and kill the process group this relay leads, `claude` and its tools with it."""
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


def _ready(fields: dict[str, Any]) -> None:
    """Print the ready line for the harness, then let go of the pipe it reads."""
    sys.stdout.write(json.dumps(fields) + "\n")
    sys.stdout.flush()
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, sys.stdout.fileno())
    os.close(devnull)


def _launch() -> int:
    """Start the relay detached (its own session, or process group on Windows) and exit, its stdout passed on."""
    config = sys.stdin.buffer.read()
    if sys.platform == "win32":
        detach: dict[str, Any] = {
            "creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
        }
    else:
        detach = {"start_new_session": True}
    relay = subprocess.Popen(  # noqa: S603 - this interpreter, this module
        [sys.executable, "-P", "-m", MODULE, "serve"],
        stdin=subprocess.PIPE,
        stdout=sys.stdout.fileno(),
        stderr=subprocess.DEVNULL,
        **detach,
    )
    assert relay.stdin is not None  # noqa: S101
    with relay.stdin:
        relay.stdin.write(config)
    relay.returncode = 0  # it lives on, detached: nothing here waits for it
    return 0


def _serve() -> int:
    config = json.loads(sys.stdin.buffer.read())
    relay = Relay(config)
    try:
        asyncio.run(relay.run())
    except OSError as exc:  # `claude` or the socket could not start: said on the ready line, if not yet printed
        with contextlib.suppress(OSError, ValueError):
            sys.stdout.write(json.dumps({"error": f"cannot start the live session: {exc}"}) + "\n")
            sys.stdout.flush()
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    mode = (argv if argv is not None else sys.argv[1:])[:1]
    if mode == ["launch"]:
        return _launch()
    if mode == ["serve"]:
        return _serve()
    sys.stderr.write(f"usage: python -m {MODULE} launch|serve\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
