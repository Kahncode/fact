"""
Live sessions: an interactive session's agent a harness keeps alive between turns, and how the runner ends them.

A harness declaring `live_session` (`fact.core.harness_spec.LIVE_SESSION`) may leave a process in the sandbox after a
turn whose request asked it (`HarnessRequest.keep_alive_s`), for the next turn to reach instead of resuming the
session. Each such process records itself in `<workspace root>/.fact-harness/live/`: `relay-<pid>.json` from its start,
and `<session id>.json` once the session is known, both a `LiveRecord`. The process is only a speed cache: nothing a
run needs lives only in it, and a turn that finds no record, or a dead process, resumes the saved session.

A chat's session prepared ahead of its first message (`fact.core.prepared_sessions`) starts its process before any turn
and records it as `prepared.json` too: the first turn whose launch matches takes it, and removes that record.

A process is ended by asking it (`request_stop`: a `stop` line with its token, on its port), never by the pid its
record names: a record outlives a process that died uncleanly (a reboot, the OOM killer, a container restarted) and its
pid may name another process by then. A process that answers ends itself and its agent (its own process group) before
it replies; one that does not answer is gone, or not ours, and only its records are removed. The runner asks every
recorded process when it removes a workspace that outlives its own processes (`end_all`, from `LocalRunner.teardown`);
a container's removal ends them with it. A process also ends itself once its `relay-<pid>.json` is gone, and after its
keep-alive without a turn.
"""

import contextlib
import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import psutil
from fact.core.process_records import process_alive
from pydantic import BaseModel, ConfigDict, ValidationError

LIVE_DIR = (".fact-harness", "live")  # under the workspace root, outside every clone
RELAY_PREFIX = "relay-"
PREPARED_RECORD = "prepared.json"  # the process a prepared session started, waiting for its first turn
CONTROL = "fact_live"  # the key of a live process's own lines (no stream-json line has it)
STOP_CONNECT_TIMEOUT_S = 2.0
STOP_REPLY_TIMEOUT_S = 10.0  # for the process to reply and end (its end closes the connection)
STOP_EXIT_TIMEOUT_S = 10.0  # for its process to be gone once it replied (Windows releases it after the connection)
STOP_EXIT_POLL_S = 0.02


class LiveRecord(BaseModel):
    """
    One live process: `pid` leads its process group (the agent is in it), reached on `127.0.0.1:port` with `token`.

    `fingerprint` names how its agent was started (a turn started otherwise does not reach it), `started_at` when
    (epoch seconds), `session_id` the session once known. `setup` names what its first turn gave it on top of its
    command line (its instructions and answer schema, hashed): None until a turn did, and a later turn giving other ones
    does not reach it.
    """

    model_config = ConfigDict(frozen=True)

    pid: int
    port: int
    token: str
    fingerprint: str
    started_at: float
    session_id: str | None = None
    setup: str | None = None


def live_dir(root: Path) -> Path:
    return root.joinpath(*LIVE_DIR)


def session_record(root: Path, session_id: str) -> Path:
    return live_dir(root) / f"{session_id}.json"


def relay_record(root: Path, pid: int) -> Path:
    return live_dir(root) / f"{RELAY_PREFIX}{pid}.json"


def prepared_record(root: Path) -> Path:
    return live_dir(root) / PREPARED_RECORD


def read_record(path: Path) -> LiveRecord | None:
    """Return the record at `path`, or None when there is none or it cannot be read."""
    try:
        return LiveRecord.model_validate_json(path.read_bytes())
    except OSError, ValidationError:
        return None


def write_record(path: Path, record: LiveRecord) -> None:
    """Write `record` whole, readable by its owner only (it holds the token)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.name}.partial")
    partial.write_text(record.model_dump_json(), encoding="utf-8")
    with contextlib.suppress(OSError):
        partial.chmod(0o600)
    partial.replace(path)


def end_process(pid: int) -> None:
    """
    Kill a process and its agent (its process group; its tree on Windows). Nothing when it is gone.

    Only for a live process ending itself (`os.getpid()`): a recorded pid may name another process by now.
    """
    if sys.platform == "win32":
        subprocess.run(  # noqa: S603 - a fixed command, the pid an int
            ["taskkill", "/PID", str(pid), "/T", "/F"],  # noqa: S607 - Windows' own
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, signal.SIGKILL)


def stop_line(token: str) -> bytes:
    return (json.dumps({"token": token, "stop": True}) + "\n").encode("utf-8")


def stopped_line() -> bytes:
    return (json.dumps({CONTROL: {"stopped": True}}) + "\n").encode("utf-8")


def request_stop(record: LiveRecord) -> bool:
    """
    Ask the live process `record` names to end, and wait for it to; whether it did.

    It ends only when it holds the record's token: a refused connection, a wrong process on the port or no reply
    ends nothing. It replies, then ends itself with its agent, which closes the connection; the connection closes
    before Windows releases the process, so the wait goes on until its process, taken before asking, is gone.
    """
    process = _process(record.pid)
    received = b""
    with (
        contextlib.suppress(OSError),  # refused, reset or timed out: gone, or not ours
        socket.create_connection(("127.0.0.1", record.port), timeout=STOP_CONNECT_TIMEOUT_S) as conn,
    ):
        conn.settimeout(STOP_REPLY_TIMEOUT_S)
        conn.sendall(stop_line(record.token))
        while chunk := conn.recv(4096):
            received += chunk
    stopped = stopped_line() in received
    if stopped and process is not None:
        _wait_gone(process)
    return stopped


def _process(pid: int) -> psutil.Process | None:
    """Return the process `pid` names now (its pid and create time), or None when there is none."""
    try:
        return psutil.Process(pid)
    except psutil.Error:
        return None


def _wait_gone(process: psutil.Process) -> None:
    """Wait up to `STOP_EXIT_TIMEOUT_S` for `process` to be gone (not a child of ours: nothing reaps it here)."""
    deadline = time.monotonic() + STOP_EXIT_TIMEOUT_S
    while process_alive(process) and time.monotonic() < deadline:
        time.sleep(STOP_EXIT_POLL_S)


def end_all(root: Path) -> list[int]:
    """Stop every live process recorded under the workspace `root` and remove the records; return the stopped pids."""
    folder = live_dir(root)
    if not folder.is_dir():
        return []
    asked: set[tuple[int, int]] = set()
    stopped: list[int] = []
    for path in sorted(folder.glob("*.json")):
        record = read_record(path)
        if record is not None and (record.pid, record.port) not in asked:
            asked.add((record.pid, record.port))
            if request_stop(record):
                stopped.append(record.pid)
        path.unlink(missing_ok=True)
    return stopped
