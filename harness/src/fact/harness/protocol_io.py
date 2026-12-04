"""The harness side of the protocol's files: read the request, append events, write the result, each at its path."""

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import IO

from fact.core.harness_protocol import (
    EVENTS_ENV,
    REQUEST_ENV,
    RESULT_ENV,
    HarnessRequest,
    HarnessResult,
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
