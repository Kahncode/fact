"""
Live sessions: an interactive session's agent a harness keeps alive between turns, and how the runner ends them.

A harness declaring `live_session` (`fact.core.harness_spec.LIVE_SESSION`) may leave a process in the sandbox after a
turn whose request asked it (`HarnessRequest.keep_alive_s`), for the next turn to reach instead of resuming the
session. Each such process records itself in `<workspace root>/.fact-harness/live/`: `relay-<pid>.json` from its start,
and `<session id>.json` once the session is known, both a `LiveRecord`. The process is only a speed cache: nothing a
run needs lives only in it, and a turn that finds no record, or a dead process, resumes the saved session.

The runner ends every recorded process when it removes a workspace that outlives its own processes (`end_all`, from
`LocalRunner.teardown`); a container's removal ends them with it. A process also ends itself once its `relay-<pid>.json`
is gone, and after its keep-alive without a turn.
"""

import contextlib
import os
import signal
import subprocess
import sys
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

LIVE_DIR = (".fact-harness", "live")  # under the workspace root, outside every clone
RELAY_PREFIX = "relay-"


class LiveRecord(BaseModel):
    """
    One live process: `pid` leads its process group (the agent is in it), reached on `127.0.0.1:port` with `token`.

    `fingerprint` names how its agent was started (a turn started otherwise does not reach it), `started_at` when
    (epoch seconds), `session_id` the session once known.
    """

    model_config = ConfigDict(frozen=True)

    pid: int
    port: int
    token: str
    fingerprint: str
    started_at: float
    session_id: str | None = None


def live_dir(root: Path) -> Path:
    return root.joinpath(*LIVE_DIR)


def session_record(root: Path, session_id: str) -> Path:
    return live_dir(root) / f"{session_id}.json"


def relay_record(root: Path, pid: int) -> Path:
    return live_dir(root) / f"{RELAY_PREFIX}{pid}.json"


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
    """Kill a live process and its agent (its process group; its tree on Windows). Nothing when it is gone."""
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


def end_all(root: Path) -> list[int]:
    """End every live process recorded under the workspace `root` and remove the records; return their pids."""
    folder = live_dir(root)
    if not folder.is_dir():
        return []
    pids: list[int] = []
    for path in sorted(folder.glob("*.json")):
        record = read_record(path)
        if record is not None and record.pid not in pids:
            pids.append(record.pid)
            end_process(record.pid)
        path.unlink(missing_ok=True)
    return pids
