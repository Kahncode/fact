"""
The harness protocol's files, wherever the runner keeps them (`fact.core.harness_protocol`, `worker/README.md`).

Each agent step attempt gets its own folder of the workspace, `<root>/.fact-harness/<stage>-<attempt>/`, outside every
clone so nothing of it is committed: `request.json` (`FACT_HARNESS_REQUEST`), `events.jsonl` (`FACT_HARNESS_EVENTS`,
followed while the session runs) and `result.json` (`FACT_HARNESS_RESULT`). The session files a result names are
recorded in `<root>/.fact-harness/sessions/<session id>.json`, so `save_session` finds them later. A session that takes
a person's instructions while it runs reads them from `<root>/.fact-harness/steering/<stage>-<attempt>.jsonl`
(`FACT_HARNESS_STEERING`), beside the attempt's folder rather than in it, so `deliver_steering` may append to it before
the step made its folder afresh. On `local` all of it is on this machine; on `docker` in the container, read and
written through the runner.
"""

import asyncio
import base64
import binascii
import json
from pathlib import Path

from fact.core.harness_protocol import EVENTS_ENV, REQUEST_ENV, RESULT_ENV, HarnessResult, MessageEvent, parse_event
from fact.core.types import WorkspaceHandle
from fact.worker.runners.base import ExecExit, ExecLine, Runner, RunnerError
from fact.worker.step_protocol import local, prepare_folder, root_path, step_folder
from pydantic import ValidationError

HARNESS_DIR = ".fact-harness"
SESSIONS_DIR = "sessions"
STEERING_DIR = "steering"
REQUEST_FILE = "request.json"
EVENTS_FILE = "events.jsonl"
RESULT_FILE = "result.json"
IO_TIMEOUT_S = 120.0
_MISSING = 3
# `$0` the path, `$1` the byte offset to read from (1-based, as `tail -c +N`); base64 keeps the bytes exact
_READ = f'test -f "$0" || exit {_MISSING}; tail -c "+$1" "$0" | base64'
_WRITE = 'mkdir -p "$(dirname "$0")" && cat > "$0.partial" && mv "$0.partial" "$0"'
_APPEND = 'mkdir -p "$(dirname "$0")" && cat >> "$0"'


def attempt_folder(runner: Runner, handle: WorkspaceHandle, stage_id: str, attempt: int) -> str:
    return step_folder(runner, handle, stage_id, attempt, HARNESS_DIR)


def steering_path(runner: Runner, handle: WorkspaceHandle, stage_id: str, attempt: int) -> str:
    """Return the file of a person's instructions for the attempt's running session (`FACT_HARNESS_STEERING`)."""
    return root_path(runner, handle, HARNESS_DIR, STEERING_DIR, f"{stage_id}-{attempt}.jsonl")


def events_path(runner: Runner, folder: str) -> str:
    return _joiner(runner)(folder, EVENTS_FILE)


def result_path(runner: Runner, folder: str) -> str:
    return _joiner(runner)(folder, RESULT_FILE)


def model_settings_path(runner: Runner, folder: str) -> str:
    return _joiner(runner)(folder, "models.json")


def protocol_env(runner: Runner, folder: str) -> dict[str, str]:
    """Return the protocol's variables: the paths of the attempt's three files."""
    join = _joiner(runner)
    return {
        REQUEST_ENV: join(folder, REQUEST_FILE),
        EVENTS_ENV: join(folder, EVENTS_FILE),
        RESULT_ENV: join(folder, RESULT_FILE),
    }


def _joiner(runner: Runner):  # noqa: ANN202 - a path join in the runner's terms
    if local(runner):
        return lambda folder, name: str(Path(folder) / name)
    return lambda folder, name: f"{folder.rstrip('/')}/{name}"


async def prepare(runner: Runner, handle: WorkspaceHandle, folder: str, request_json: str) -> None:
    """Make the attempt's folder afresh with its request and an empty events file; `RunnerError` if it cannot."""
    await prepare_folder(runner, handle, folder, request_json, input_file=REQUEST_FILE, events_file=EVENTS_FILE)


async def read_bytes(runner: Runner, handle: WorkspaceHandle, path: str, offset: int = 0) -> bytes | None:
    """Return the bytes of `path` from `offset` on; None when there is no such file. `RunnerError` on a failure."""
    if local(runner):
        return await asyncio.to_thread(_read_local, Path(path), offset)
    out: list[str] = []
    err: list[str] = []
    code = -1
    argv = [runner.fact_sh, "-c", _READ, path, str(offset + 1)]
    async for item in runner.exec(handle, argv, timeout=IO_TIMEOUT_S, merge_stderr=False):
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
        return base64.b64decode("".join(out), validate=True)
    except binascii.Error as exc:
        msg = f"cannot read {path}: {exc}"
        raise RunnerError(msg) from exc


def _read_local(path: Path, offset: int) -> bytes | None:
    try:
        with path.open("rb") as f:
            f.seek(offset)
            return f.read()
    except FileNotFoundError:
        return None
    except OSError as exc:
        msg = f"cannot read {path}: {exc}"
        raise RunnerError(msg) from exc


async def write_bytes(runner: Runner, handle: WorkspaceHandle, path: str, data: bytes) -> None:
    """Write `path` whole (its folders made), through a partial file; `RunnerError` when it cannot."""
    if local(runner):
        await asyncio.to_thread(_write_local, Path(path), data)
        return
    output: list[str] = []
    code = -1
    async for item in runner.exec(handle, [runner.fact_sh, "-c", _WRITE, path], timeout=IO_TIMEOUT_S, stdin=data):
        if isinstance(item, ExecExit):
            code = item.exit_code
        elif isinstance(item, ExecLine):
            output.append(item.text)
    if code != 0:
        msg = f"cannot write {path} ({code}): {' '.join(output)[-500:]}"
        raise RunnerError(msg)


async def append_bytes(runner: Runner, handle: WorkspaceHandle, path: str, data: bytes) -> None:
    """Append `data` to `path` (made with its folders when missing); `RunnerError` when it cannot."""
    if local(runner):
        await asyncio.to_thread(_append_local, Path(path), data)
        return
    output: list[str] = []
    code = -1
    async for item in runner.exec(handle, [runner.fact_sh, "-c", _APPEND, path], timeout=IO_TIMEOUT_S, stdin=data):
        if isinstance(item, ExecExit):
            code = item.exit_code
        elif isinstance(item, ExecLine):
            output.append(item.text)
    if code != 0:
        msg = f"cannot append to {path} ({code}): {' '.join(output)[-500:]}"
        raise RunnerError(msg)


def _append_local(path: Path, data: bytes) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("ab") as f:
            f.write(data)
    except OSError as exc:
        msg = f"cannot append to {path}: {exc}"
        raise RunnerError(msg) from exc


def _write_local(path: Path, data: bytes) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(f"{path.name}.partial")
        partial.write_bytes(data)
        partial.replace(path)
    except OSError as exc:
        msg = f"cannot write {path}: {exc}"
        raise RunnerError(msg) from exc


async def read_result(runner: Runner, handle: WorkspaceHandle, folder: str) -> HarnessResult | str:
    """Return the attempt's result, or why there is none (missing, unreadable, not the protocol's)."""
    path = _joiner(runner)(folder, RESULT_FILE)
    try:
        data = await read_bytes(runner, handle, path)
    except RunnerError as exc:
        return str(exc)
    if data is None:
        return f"the harness wrote no result to {RESULT_ENV}"
    try:
        return HarnessResult.model_validate_json(data)
    except ValidationError as exc:
        return f"{RESULT_ENV} is not a harness result: {exc}"


class EventsFollower:
    """Reads the attempt's events file as it grows: each `poll` returns the complete lines added since the last."""

    def __init__(self, runner: Runner, handle: WorkspaceHandle, folder: str) -> None:
        self._runner, self._handle = runner, handle
        self._path = events_path(runner, folder)
        self._offset = 0

    async def poll(self) -> list[str]:
        data = await read_bytes(self._runner, self._handle, self._path, self._offset) or b""
        complete = data[: data.rfind(b"\n") + 1]  # a line still being written waits for the next poll
        self._offset += len(complete)
        return [line for line in complete.decode("utf-8", errors="replace").splitlines() if line.strip()]


def delivered_steering(lines: list[str]) -> list[str]:
    """Return the ids of the instructions the session took, from events lines: its `user` messages' `steering_id`."""
    ids: list[str] = []
    for line in lines:
        if '"steering_id"' not in line:  # most lines: no parse
            continue
        try:
            event = parse_event(line)
        except ValueError:
            continue
        if isinstance(event, MessageEvent) and event.role == "user" and event.steering_id:
            ids.append(event.steering_id)
    return ids


def _manifest(runner: Runner, handle: WorkspaceHandle, session_id: str) -> str:
    return root_path(runner, handle, HARNESS_DIR, SESSIONS_DIR, f"{session_id}.json")


async def record_session_files(runner: Runner, handle: WorkspaceHandle, session_id: str, paths: list[str]) -> None:
    """Record the paths that hold session `session_id`, as its result named them."""
    await write_bytes(runner, handle, _manifest(runner, handle, session_id), json.dumps(paths).encode("utf-8"))


async def session_files(runner: Runner, handle: WorkspaceHandle, session_id: str) -> list[str] | None:
    """Return the paths recorded for session `session_id`, or None when the workspace knows no such session."""
    data = await read_bytes(runner, handle, _manifest(runner, handle, session_id))
    if data is None:
        return None
    try:
        paths = json.loads(data)
    except ValueError as exc:
        msg = f"session {session_id}'s record is no JSON: {exc}"
        raise RunnerError(msg) from exc
    return [p for p in paths if isinstance(p, str)] if isinstance(paths, list) else []
