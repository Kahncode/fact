"""
Read a file of a run's clone wherever the clone is: on the host with `LocalRunner`, in the container with `DockerRunner`.

`WorkspaceHandle.repos` paths are the runner's own (container paths on `docker`), so a step that needs a file of the
clone (a prompt, `.fact/repo.yaml`) reads it here rather than opening the path on the host.
"""

import asyncio
import base64
import binascii
from pathlib import Path, PurePosixPath

from fact.core.types import WorkspaceHandle
from fact.worker.runners.base import ExecExit, ExecLine, Runner, RunnerError

READ_TIMEOUT_S = 60.0
_MISSING = 3
# `$0` is the path; base64 keeps the bytes exact through the line-based exec stream
_READ = f'test -f "$0" || exit {_MISSING}; base64 "$0"'


async def read_text(runner: Runner, handle: WorkspaceHandle, worktree: str, relative: str) -> str | None:
    """
    Return the UTF-8 text of `relative` (a posix path) in the clone at `worktree`; None when the file does not exist.

    `RunnerError` when it exists but cannot be read; `UnicodeDecodeError` when it is not UTF-8.
    """
    if runner.capabilities().isolation == "none":  # the clone is on this machine
        path = Path(worktree, *PurePosixPath(relative).parts)
        try:
            return await asyncio.to_thread(path.read_text, encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as exc:
            msg = f"cannot read {path}: {exc}"
            raise RunnerError(msg) from exc
    path = str(PurePosixPath(worktree, relative))
    out: list[str] = []
    err: list[str] = []
    code = -1
    stream = runner.exec(handle, [runner.fact_sh, "-c", _READ, path], timeout=READ_TIMEOUT_S, merge_stderr=False)
    async for item in stream:
        if isinstance(item, ExecLine):
            (err if item.stderr else out).append(item.text)
        elif isinstance(item, ExecExit):
            code = item.exit_code
    if code == _MISSING:
        return None
    if code != 0:
        msg = f"cannot read {path} ({code}): {' '.join(err)[-500:]}"
        raise RunnerError(msg)
    try:
        return base64.b64decode("".join(out), validate=True).decode("utf-8")
    except binascii.Error as exc:
        msg = f"cannot read {path}: {exc}"
        raise RunnerError(msg) from exc
