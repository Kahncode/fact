"""The harness side of the protocol's files: read the request, append events, write the result, each at its path."""

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import IO

from fact.core.harness_protocol import (
    EVENTS_ENV,
    REQUEST_ENV,
    RESULT_ENV,
    STEERING_ENV,
    HarnessRequest,
    HarnessResult,
    SteeringMessage,
    event_line,
)
from pydantic import BaseModel


class ProtocolError(RuntimeError):
    """The protocol's variables or request are missing or invalid: the harness cannot run at all."""


def _path(name: str) -> Path:
    value = os.environ.get(name)
    if not value:
        msg = f"{name} is not set: a harness runs only as fact starts it"
        raise ProtocolError(msg)
    return Path(value)


def read_request() -> HarnessRequest:
    path = _path(REQUEST_ENV)
    try:
        return HarnessRequest.model_validate_json(path.read_bytes())
    except (OSError, ValueError) as exc:
        msg = f"cannot read the request {path}: {exc}"
        raise ProtocolError(msg) from exc


def agent_folder(root: Path, request: HarnessRequest) -> Path:
    """
    Return the folder the agent CLI starts in: the request's `working_directory` under `root`, else `root` itself.

    `ValueError` for one that is absolute or leaves `root`. The harness keeps running in `root`, where the session's
    files stay: only the agent moves.
    """
    raw = request.working_directory
    if not raw or raw == ".":
        return root
    relative = PurePosixPath(raw.replace("\\", "/"))
    if relative.is_absolute() or ".." in relative.parts or ":" in raw:  # `C:/x` is absolute on Windows
        msg = f"working directory {raw!r} is not a folder under the workspace root"
        raise ValueError(msg)
    return root.joinpath(*relative.parts)


INSTRUCTIONS_DIR = (".fact-harness", "instructions")  # under the workspace root, outside every clone


def instructions_file(root: Path, text: str) -> Path:
    """
    Write the request's instructions to a file under the workspace root, named by their content; return its path.

    The agent CLI reads them from there (a command line is too short for them on Windows). The name follows the text,
    so the same instructions give the same command line, and a live agent started with others does not take the turn.
    """
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]
    path = root.joinpath(*INSTRUCTIONS_DIR, f"{digest}.md")
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(f"{path.name}.partial")
        partial.write_text(text, encoding="utf-8", newline="")
        partial.replace(path)
    return path


def steering_file() -> Path | None:
    """Return the file of a person's instructions `FACT_HARNESS_STEERING` names; None for a session that takes none."""
    value = os.environ.get(STEERING_ENV)
    return Path(value) if value else None


class Inbox:
    """Reads the instructions file as the runner appends to it: each `new` returns the complete lines added since."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._offset = 0

    def new(self) -> list[SteeringMessage]:
        try:
            with self._path.open("rb") as f:
                f.seek(self._offset)
                data = f.read()
        except OSError:  # not appended to yet
            return []
        complete = data[: data.rfind(b"\n") + 1]  # a line still being written waits for the next call
        self._offset += len(complete)
        found = []
        for line in complete.decode("utf-8", errors="replace").splitlines():
            try:
                found.append(SteeringMessage.model_validate_json(line))
            except ValueError:
                continue
        return found


class Events:
    """Appends fact's events to the file `FACT_HARNESS_EVENTS` names, each line flushed as it is written."""

    def __init__(self, file: IO[str]) -> None:
        self._file = file

    @classmethod
    def open(cls) -> Events:
        return cls(_path(EVENTS_ENV).open("a", encoding="utf-8", newline="\n"))

    def write(self, event: BaseModel) -> None:
        if getattr(event, "at", None) is None:
            event = event.model_copy(update={"at": datetime.now(UTC)})
        self._file.write(event_line(event) + "\n")
        self._file.flush()  # the runner follows the file while the session runs

    def close(self) -> None:
        self._file.close()


def write_result(result: HarnessResult) -> None:
    """Write the result whole, through a partial file, so the runner never reads half of one."""
    path = _path(RESULT_ENV)
    partial = path.with_name(f"{path.name}.partial")
    partial.write_text(json.dumps(result.model_dump(mode="json")), encoding="utf-8")
    partial.replace(path)
