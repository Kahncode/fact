"""
A live Claude Code session's process, as the harness sees it: how it is started, named and reached for a turn.

`fingerprint` names a launch (command line, environment, folder); `initialize` and `setup_of` what its first turn gives
it on top (`fact.harness.claude_code.live`, which runs the turn); `start` starts a relay (`live_launch`), `open_turn`
connects to one and sends a turn, `forget` stops one that cannot take it and removes its records.
"""

import asyncio
import contextlib
import hashlib
import json
import secrets
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from fact.core.harness_protocol import HarnessRequest
from fact.core.live_sessions import (
    CONTROL,
    LiveRecord,
    prepared_record,
    read_record,
    relay_record,
    request_stop,
    session_record,
)
from fact.harness.claude_code.collector import parse_line
from fact.harness.claude_code.live_launch import MODULE
from fact.harness.claude_code.live_relay import _LIMIT, REQUEST_TIMEOUT_S, WATCH_INTERVAL_S

# A live `claude` keeps the environment of the turn that started it, a `docker` runner's GitHub read token included,
# which lasts an hour: an older process is ended and the turn starts a new one.
MAX_AGE_S = 40 * 60
# Minted per command by the runner: they change every turn and say nothing of how `claude` runs.
PER_COMMAND_ENV = frozenset({"GITHUB_TOKEN", "GH_TOKEN"})
RELAY_FLAGS = ("--input-format", "stream-json", "--replay-user-messages")
START_TIMEOUT_S = 60.0  # for the relay to start `claude` and listen
CONNECT_TIMEOUT_S = 10.0


def control_fields(line: str) -> dict[str, Any] | None:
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


def initialize(request: HarnessRequest) -> dict[str, Any]:
    """Return what a live `claude` gets in its `initialize` request: the instructions and the answer schema."""
    fields: dict[str, Any] = {}
    if request.instructions is not None:
        fields["appendSystemPrompt"] = request.instructions
    if request.answer_schema is not None:
        fields["jsonSchema"] = request.answer_schema
    return fields


def setup_of(fields: Mapping[str, Any]) -> str:
    """Name an `initialize` request's fields: the same instructions and schema, the same name."""
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode("utf-8")).hexdigest()


# --- the turn, in the harness ---------------------------------------------------------------------------------------


class Turn:
    """
    A connection to a relay, its turn sent: `api_ms` is the relay's running `duration_api_ms` before it.

    `reused`: the session's live process took the turn (a warm turn), not one started for it; `prepared`: that process
    was started ahead, by a prepared session.
    """

    def __init__(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, message_id: str, api_ms: float
    ) -> None:
        self.reader, self.writer, self.message_id, self.api_ms = reader, writer, message_id, api_ms
        self.reused = False
        self.prepared = False

    def is_echo(self, message: dict[str, Any]) -> bool:
        """Whether `message` is `claude`'s echo of this turn's message: the turn starts there."""
        return (
            message.get("type") == "user" and bool(message.get("isReplay")) and message.get("uuid") == self.message_id
        )

    def close(self) -> None:
        with contextlib.suppress(OSError, RuntimeError):
            self.writer.close()


async def open_turn(record: LiveRecord, request: HarnessRequest, message_id: str) -> Turn | None:
    """
    Connect to the relay and send the turn; None when it is gone, refuses or is busy with another turn.

    A process no turn has set up yet gets the request's `initialize` with it.
    """
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection("127.0.0.1", record.port, limit=_LIMIT), CONNECT_TIMEOUT_S
        )
    except OSError, TimeoutError:
        return None
    message = {"type": "user", "uuid": message_id, "message": {"role": "user", "content": request.prompt}}
    turn: dict[str, Any] = {
        "token": record.token,
        "uuid": message_id,
        "message": json.dumps(message),
        "keep_alive_s": request.keep_alive_s,
        "watch_interval_s": WATCH_INTERVAL_S,
    }
    if record.setup is None:
        fields = initialize(request)
        turn |= {"initialize": fields, "setup": setup_of(fields)}
    try:
        writer.write((json.dumps(turn) + "\n").encode("utf-8"))
        await writer.drain()
        hello = control_fields(
            (await asyncio.wait_for(reader.readline(), REQUEST_TIMEOUT_S)).decode("utf-8", "replace")
        )
    except OSError, TimeoutError, ValueError:
        hello = None
    if hello is None or not hello.get("hello"):
        with contextlib.suppress(OSError, RuntimeError):
            writer.close()
        return None
    api_ms = hello.get("api_ms")
    return Turn(reader, writer, message_id, float(api_ms) if isinstance(api_ms, int | float) else 0.0)


def forget(root: Path, record: LiveRecord) -> None:
    """Stop a live process that cannot take the turn, if it is still the one recorded, and remove its records."""
    request_stop(record)
    relay_record(root, record.pid).unlink(missing_ok=True)
    if record.session_id:
        session_record(root, record.session_id).unlink(missing_ok=True)
    found = read_record(prepared_record(root))
    if found is not None and found.pid == record.pid:
        prepared_record(root).unlink(missing_ok=True)


def takes(record: LiveRecord, print_: str, setup: str) -> bool:
    """Whether a live process may take a turn of this launch and setup: the same, and not too old."""
    same = record.fingerprint == print_ and record.setup in {None, setup}
    return same and time.time() - record.started_at < MAX_AGE_S


def spawn(config: bytes, env: Mapping[str, str], root: Path) -> dict[str, Any]:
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


async def start(  # noqa: PLR0913 - the relay's parts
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
            asyncio.to_thread(spawn, json.dumps(config).encode("utf-8"), env, root), START_TIMEOUT_S
        )
    except (OSError, TimeoutError) as exc:
        return f"cannot start the live session's relay: {exc}"
    if "error" in ready or not isinstance(ready.get("port"), int) or not isinstance(ready.get("pid"), int):
        return str(ready.get("error") or ready)
    return LiveRecord(
        pid=ready["pid"], port=ready["port"], token=token, fingerprint=print_, started_at=float(ready["started_at"])
    )
