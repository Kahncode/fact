"""
Claude Code's session files: where a session's file is, and putting a restored one where `--resume` looks.

Claude Code keeps each session in `<config dir>/projects/<cwd, every character but letters and digits as ->/<id>.jsonl`;
`--resume <id>` reads it from there. The result names that file, so fact saves it over a long wait and puts it back
at the same path. A session saved by another run's workspace (a planning draft resumed by the next run) comes back
under that workspace's folder: before resuming, the file is moved under the current one.

In a container the config dir is on the run's volume (`CLAUDE_CONFIG_DIR` under the workspace root, gone with it); on
the runner's own machine it is your own (`CLAUDE_CONFIG_DIR`, else `~/.claude`).
"""

import os
import re
import shutil
from pathlib import Path

CONFIG_DIR = ".claude-config"  # in a container: under the workspace root, on the run's volume
_UNSAFE = re.compile(r"[^A-Za-z0-9]")


def project_folder(root: str) -> str:
    """Return the folder Claude Code keeps the sessions of a cwd in: every character but letters and digits as `-`."""
    return _UNSAFE.sub("-", root)


def config_dir(cwd: Path, *, in_container: bool) -> Path:
    """Return the config dir sessions are kept in: on the run's volume in a container, else this machine's own."""
    if in_container:
        return cwd / CONFIG_DIR
    configured = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(configured) if configured else Path.home() / ".claude"


def session_file(config: Path, cwd: Path, session_id: str) -> Path:
    """Where `--resume <session_id>` reads the session from, run in `cwd`."""
    return config / "projects" / project_folder(str(cwd)) / f"{session_id}.jsonl"


def files_of(config: Path, cwd: Path, session_id: str | None) -> list[str]:
    """Return the paths that hold the session, for the result: its file when it exists."""
    if session_id is None:
        return []
    path = session_file(config, cwd, session_id)
    return [str(path)] if path.is_file() else []


def put_in_place(config: Path, cwd: Path, session_id: str) -> None:
    """Before a resume: copy the session's file from another workspace's folder when the current one lacks it."""
    target = session_file(config, cwd, session_id)
    if target.is_file():
        return
    found = sorted((config / "projects").glob(f"*/{session_id}.jsonl"))
    if found:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(found[0], target)
