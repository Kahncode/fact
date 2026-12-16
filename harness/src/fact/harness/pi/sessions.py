"""
Pi's session files: each session in its own folder under the workspace root, where fact saves and restores it.

A session's folder is `<workspace root>/.pi-sessions/<session id>/`, given to Pi as `--session-dir`, so Pi writes the
session there as `<timestamp>_<session id>.jsonl`. fact's extension (`fact.harness.pi.extension`) is written beside it,
so the folder holds the session and the extension it ran with, and the result names both. A new session gets its id
from the harness (`--session-id`); a resume opens the file by path (`--session`).

Pi runs a resumed session in the working directory its header names, and exits when that directory is gone: before a
resume, a header naming another directory (a session restored into another workspace, or started in the workspace
root and now resumed in its clone) is pointed at the one `pi` runs in.
"""

import json
import re
from pathlib import Path

SESSIONS_DIR = ".pi-sessions"  # under the workspace root, on the run's volume in a container
# what Pi accepts as a session id, and nothing that could leave the sessions' folder
SESSION_ID = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?$")


def folder(root: Path, session_id: str) -> Path:
    """Return the session's folder under the workspace `root`: `ValueError` for an id Pi would refuse or another folder."""
    if not SESSION_ID.match(session_id) or ".." in session_id:
        msg = f"{session_id!r} is not a Pi session id"
        raise ValueError(msg)
    return root / SESSIONS_DIR / session_id


def session_file(session_folder: Path, session_id: str) -> Path | None:
    """Return the session's file in its folder, the newest when there are several; None when Pi wrote none."""
    found = sorted(session_folder.glob(f"*_{session_id}.jsonl"))
    return found[-1] if found else None


def files_of(session_folder: Path, session_id: str, extension: Path) -> list[str]:
    """Return the paths that hold the session, for the result: its file and the extension, when the file exists."""
    file = session_file(session_folder, session_id)
    if file is None:
        return []
    return [str(file), *([str(extension)] if extension.is_file() else [])]


def point_at(file: Path, cwd: Path) -> None:
    """Before a resume: make the session header's working directory `cwd` when it names another one."""
    lines = file.read_text(encoding="utf-8").splitlines(keepends=True)
    if not lines:
        return
    try:
        header = json.loads(lines[0])
    except ValueError:
        return
    if not isinstance(header, dict) or header.get("type") != "session" or header.get("cwd") == str(cwd):
        return
    lines[0] = json.dumps({**header, "cwd": str(cwd)}, separators=(",", ":")) + "\n"
    file.write_text("".join(lines), encoding="utf-8")
