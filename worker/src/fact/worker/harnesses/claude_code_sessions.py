"""
Claude Code's session files: read one out of a workspace, and write it back into a fresh one.

Claude Code keeps each session in `<config dir>/projects/<cwd, every character but letters and digits as ->/<id>.jsonl`;
`--resume <id>` reads it from there. A run in a long wait tears its workspace down, so the file is saved to the
artifact store first and written back once the next workspace is prepared, at the same root, so under the same folder.

In a container the config dir is on the run's volume (`CLAUDE_CONFIG_DIR`, gone with it): the file is read and written
through `Runner.exec`. On this machine it is your own (`CLAUDE_CONFIG_DIR`, else `~/.claude`), read and written here.
"""

import asyncio
import os
import re
from pathlib import Path, PurePosixPath

from fact.core.types import WorkspaceHandle
from fact.worker.runners.base import ExecExit, ExecLine, Runner

CONFIG_DIR = ".claude-config"  # in a container: under the workspace root, on the run's volume
_UNSAFE = re.compile(r"[^A-Za-z0-9]")
_READ = 'for f in "$0"/projects/*/"$1".jsonl; do [ -f "$f" ] && exec cat "$f"; done; exit 3'
_WRITE = 'mkdir -p "$(dirname "$0")" && cat > "$0.partial" && mv "$0.partial" "$0"'
NOT_FOUND = 3


def project_folder(root: str) -> str:
    """Return the folder Claude Code keeps the sessions of a cwd in: every character but letters and digits as `-`."""
    return _UNSAFE.sub("-", root)


def local_config_dir() -> Path:
    """Return this machine's Claude Code config dir: `CLAUDE_CONFIG_DIR`, else `~/.claude`."""
    configured = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(configured) if configured else Path.home() / ".claude"


async def read(runner: Runner, handle: WorkspaceHandle, session_id: str, *, in_container: bool) -> bytes | None:
    """Return session `session_id`'s file, from the container's config dir or this machine's; None if it has none."""
    if in_container:
        return await read_container(runner, handle, container_config_dir(handle), session_id)
    return await read_local(local_config_dir(), session_id)


async def write(runner: Runner, handle: WorkspaceHandle, session_id: str, data: bytes, *, in_container: bool) -> None:
    """Write session `session_id`'s file where `--resume` finds it from `handle`'s root."""
    if in_container:
        await write_container(runner, handle, container_config_dir(handle), session_id, data)
    else:
        await write_local(local_config_dir(), handle.root, session_id, data)


def container_config_dir(handle: WorkspaceHandle) -> str:
    """`CLAUDE_CONFIG_DIR` in the run's container: on its volume, so its sessions outlive a container restart."""
    return str(PurePosixPath(handle.root) / CONFIG_DIR)


async def read_local(config_dir: Path, session_id: str) -> bytes | None:
    """Return session `session_id`'s file from this machine's config dir, or None when there is none."""
    return await asyncio.to_thread(_read_local, config_dir, session_id)


def _read_local(config_dir: Path, session_id: str) -> bytes | None:
    found = sorted((config_dir / "projects").glob(f"*/{session_id}.jsonl"))
    return found[0].read_bytes() if found else None


async def write_local(config_dir: Path, root: str, session_id: str, data: bytes) -> None:
    """Write the session's file where Claude Code looks for it from `root` (resolved: the cwd it sees)."""
    await asyncio.to_thread(_write_local, config_dir, root, session_id, data)


def _write_local(config_dir: Path, root: str, session_id: str, data: bytes) -> None:
    path = config_dir / "projects" / project_folder(str(Path(root).resolve())) / f"{session_id}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.name}.partial")
    partial.write_bytes(data)
    partial.replace(path)


async def read_container(runner: Runner, handle: WorkspaceHandle, config_dir: str, session_id: str) -> bytes | None:
    """Return the session's file from the container's config dir, or None when there is none."""
    lines: list[str] = []
    code = -1
    async for item in runner.exec(handle, ["sh", "-c", _READ, config_dir, session_id], merge_stderr=False):
        if isinstance(item, ExecExit):
            code = item.exit_code
        elif not item.stderr:
            lines.append(item.text)
    if code == NOT_FOUND:
        return None
    if code != 0:
        msg = f"reading session {session_id} failed ({code})"
        raise OSError(msg)
    return "".join(f"{line}\n" for line in lines).encode("utf-8")


async def write_container(
    runner: Runner, handle: WorkspaceHandle, config_dir: str, session_id: str, data: bytes
) -> None:
    """Write the session's file into the container's config dir, under the folder of the workspace root."""
    path = PurePosixPath(config_dir) / "projects" / project_folder(handle.root) / f"{session_id}.jsonl"
    output: list[str] = []
    code = -1
    async for item in runner.exec(handle, ["sh", "-c", _WRITE, str(path)], stdin=data):
        if isinstance(item, ExecExit):
            code = item.exit_code
        elif isinstance(item, ExecLine):
            output.append(item.text)
    if code != 0:
        msg = f"writing session {session_id} failed ({code}): {' '.join(output)[-500:]}"
        raise OSError(msg)
