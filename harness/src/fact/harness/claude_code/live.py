"""
A live Claude Code session: one `claude` kept alive between an interactive step's turns, and a turn sent to it.

A request with `keep_alive_s` (`fact.core.harness_protocol.HarnessRequest`) runs its turn here instead of in a batch
`claude -p`. The harness looks for the session's live process (`fact.core.live_sessions`: its record names a pid, a
port on `127.0.0.1` and a token) and, when it is there, of the same launch (`fingerprint`) and younger than
`MAX_AGE_S`, sends it the turn; otherwise it asks the process the record names to stop (`request_stop`, which ends
nothing that does not hold the record's token), removes the record and starts a new one, `--resume`-ing the saved
session as a batch turn would: the live process is only a speed cache.

The live process is a relay (`fact.harness.claude_code.live_relay`, started by `live_launch`): it holds `claude` between
turns and listens for one turn at a time. Its records are under the workspace root; its `claude` runs in the request's
working directory, which is part of the launch's fingerprint.

The harness reads the relayed lines exactly as a batch `claude`'s stdout (raw transcript, events, `Collector`), from
the echo of its own message (`isReplay`, same uuid) to the first `result` after it.
"""

import asyncio
import contextlib
import hashlib
import json
import secrets
import subprocess
import sys
import time
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from fact.core.harness_protocol import HarnessRequest, HarnessResult, ProgressEvent
from fact.core.live_sessions import (
    CONTROL,
    LiveRecord,
    read_record,
    relay_record,
    request_stop,
    session_record,
)
from fact.harness.claude_code import sessions
from fact.harness.claude_code.collector import Collector, parse_line, protocol_result
from fact.harness.claude_code.events import EventTranslator, is_partial
from fact.harness.claude_code.live_launch import MODULE
from fact.harness.claude_code.live_relay import _LIMIT, REQUEST_TIMEOUT_S, WATCH_INTERVAL_S
from fact.harness.process import lines
from fact.harness.protocol_io import Events

# A live `claude` keeps the environment of the turn that started it, a `docker` runner's GitHub read token included,
# which lasts an hour: an older process is ended and the turn starts a new one.
MAX_AGE_S = 40 * 60
# Minted per command by the runner: they change every turn and say nothing of how `claude` runs.
PER_COMMAND_ENV = frozenset({"GITHUB_TOKEN", "GH_TOKEN"})
RELAY_FLAGS = ("--input-format", "stream-json", "--replay-user-messages")
START_TIMEOUT_S = 60.0  # for the relay to start `claude` and listen
CONNECT_TIMEOUT_S = 10.0


def _control(line: str) -> dict[str, Any] | None:
    message = parse_line(line)
    found = message.get(CONTROL) if message is not None else None
    return found if isinstance(found, dict) else None


def relay_argv(argv: Sequence[str]) -> list[str]:
    """Return a batch `claude -p` command line with stream-json input and the echo of each message, after `-p`."""
    at = list(argv).index("-p") + 1
    return [*argv[:at], *RELAY_FLAGS, *argv[at:]]


def fingerprint(argv: Sequence[str], env: Mapping[str, str], cwd: Path) -> str:
    """
    How a `claude` was started, but which session it resumes: its command line, environment and folder, hashed.

    The folder counts: a live `claude` started in the workspace root does not take a turn meant for a clone.
    """
    args = list(argv)
    if "--resume" in args:
        at = args.index("--resume")
        del args[at : at + 2]
    kept = sorted((k, v) for k, v in env.items() if k.upper() not in PER_COMMAND_ENV)
    return hashlib.sha256(json.dumps([args, kept, str(cwd)]).encode("utf-8")).hexdigest()


# --- the turn, in the harness ---------------------------------------------------------------------------------------


class _Turn:
    """
    A connection to a relay, its turn sent: `api_ms` is the relay's running `duration_api_ms` before it.

    `reused`: the session's live process took the turn (a warm turn), not one started for it.
    """

    def __init__(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, message_id: str, api_ms: float
    ) -> None:
        self.reader, self.writer, self.message_id, self.api_ms = reader, writer, message_id, api_ms
        self.reused = False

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


def _spawn(config: bytes, env: Mapping[str, str], root: Path) -> dict[str, Any]:
    """Start a relay through `launch` (which exits at once, leaving it detached); return its ready line."""
    launcher = subprocess.Popen(  # noqa: S603 - this interpreter, this module
        [sys.executable, "-P", "-m", MODULE, "launch"],
        cwd=root,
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


async def _start(  # noqa: PLR0913 - the relay's parts
    argv: Sequence[str], env: Mapping[str, str], request: HarnessRequest, print_: str, *, root: Path, cwd: Path
) -> LiveRecord | str:
    """
    Start a relay running `argv` (with `--resume` when the request resumes); its record, or why it did not start.

    Its `claude` runs in `cwd`, its records are under the workspace root `root`.
    """
    token = secrets.token_hex(16)
    config = {
        "argv": relay_argv(argv),
        "root": str(root),
        "cwd": str(cwd),
        "token": token,
        "fingerprint": print_,
        "keep_alive_s": request.keep_alive_s,
        "watch_interval_s": WATCH_INTERVAL_S,
    }
    try:
        ready = await asyncio.wait_for(
            asyncio.to_thread(_spawn, json.dumps(config).encode("utf-8"), env, root), START_TIMEOUT_S
        )
    except (OSError, TimeoutError) as exc:
        return f"cannot start the live session's relay: {exc}"
    if "error" in ready or not isinstance(ready.get("port"), int) or not isinstance(ready.get("pid"), int):
        return str(ready.get("error") or ready)
    return LiveRecord(
        pid=ready["pid"], port=ready["port"], token=token, fingerprint=print_, started_at=float(ready["started_at"])
    )


async def _reach(  # noqa: PLR0913 - the turn's parts
    request: HarnessRequest, events: Events, argv: Sequence[str], env: Mapping[str, str], *, root: Path, cwd: Path
) -> _Turn | str:
    """Send the turn to the session's live process, else to a new one; the open turn, or why there is none."""
    print_ = fingerprint(argv, env, cwd)
    message_id = str(uuid.uuid4())
    sid = request.resume_session_id
    found = read_record(session_record(root, sid)) if sid else None
    if found is not None:
        fresh = found.fingerprint == print_ and time.time() - found.started_at < MAX_AGE_S
        turn = await _open_turn(found, request, message_id) if fresh else None
        if turn is not None:
            events.write(ProgressEvent(text=f"live session {sid}: its claude (relay pid {found.pid}) takes the turn"))
            turn.reused = True
            return turn
        why = "another launch or too old" if not fresh else "gone or busy"
        events.write(ProgressEvent(text=f"live session {sid}: {why}; resuming it in a new claude"))
        await asyncio.to_thread(_forget, root, found)
    if sid:
        config = sessions.config_dir(root, in_container=request.isolation == "container")
        sessions.put_in_place(config, cwd, sid)
    started = await _start(argv, env, request, print_, root=root, cwd=cwd)
    if isinstance(started, str):
        return started
    turn = await _open_turn(started, request, message_id)
    if turn is None:
        await asyncio.to_thread(_forget, root, started)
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
        if message is not None and not echoed:  # the `init` of the turn comes before its echo
            collector.take_init(message)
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
    root: Path,
    cwd: Path,
    config: Path,
) -> HarnessResult:
    """
    Run one turn through the session's live `claude` (started when there is none) and return its result.

    `root` is the workspace root, which holds the live records; `claude` runs in `cwd`.
    """
    reached = await _reach(request, events, argv, env, root=root, cwd=cwd)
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
    done = protocol_result(result, sessions.files_of(config, cwd, result.session_id))
    return done.model_copy(update={"live_reused": reached.reused})
