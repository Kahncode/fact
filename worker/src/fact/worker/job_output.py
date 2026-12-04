"""
What a GitHub runners job prints (`docs/spec/09-runners-and-harnesses.md`, GitHub runners: Public logs).

Anyone can read an Actions log on a public repository, and GitHub masks only registered secrets, not the tokens the
job fetches. So in job mode (`job_output`) the process's file descriptors 1 and 2, `sys.stdout` and `sys.stderr`, and
every structured log line go to the job's log file, which the job uploads to the artifact store
(`github_job_role.py`): a command a subprocess runs, inheriting them, writes there too. Only `PublicLog` writes to the
job's real stdout, and only the events of `PUBLIC_EVENTS`, each with the fields listed there and nothing else, every
value an identifier (`_SAFE`) that holds no secret (`fact.core.secrets`, one scan per line) or `?`: the run id, step
names, outcomes and exit codes.
"""

import logging
import os
import re
import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import TextIO

from fact.core.logging import configure_logging
from fact.core.secrets import SecretsError, scan

# event -> the fields its public line carries
PUBLIC_EVENTS: Mapping[str, tuple[str, ...]] = {
    "github_job_started": ("run_id",),
    "step_started": ("stage_id", "attempt"),
    "step_finished": ("stage_id", "outcome"),
    "github_job_ended": ("run_id", "reason", "exit_code"),
}
_SAFE = re.compile(r"^[A-Za-z0-9_.:+-]{1,64}$")


def _text(value: object) -> str:
    text = str(value.value if hasattr(value, "value") else value)
    return text if _SAFE.match(text) else "?"


def _without_secrets(values: list[str]) -> list[str]:
    """Each value, or `?` where a scan finds a secret in it (every value when the scan fails: nothing unscanned)."""
    try:
        found = {finding.line for finding in scan("\n".join(values), {})}
    except SecretsError:
        return ["?"] * len(values)
    return ["?" if i + 1 in found else value for i, value in enumerate(values)]


def public_line(event: Mapping[str, object]) -> str | None:
    """Return the public line of a log event, None for an event that has none."""
    name = event.get("event")
    fields = PUBLIC_EVENTS.get(name) if isinstance(name, str) else None
    if fields is None:
        return None
    keys = [key for key in fields if event.get(key) is not None]
    values = _without_secrets([_text(event[key]) for key in keys])
    return " ".join([str(name), *(f"{key}={value}" for key, value in zip(keys, values, strict=True))])


class PublicLog(logging.Handler):
    """Writes the public line of each structured event to the job's real stdout."""

    def __init__(self, stream: TextIO) -> None:
        super().__init__()
        self._stream = stream

    def emit(self, record: logging.LogRecord) -> None:
        event = record.msg if isinstance(record.msg, dict) else None
        line = public_line(event) if event is not None else None
        if line is not None:
            self._stream.write(f"fact: {line}\n")
            self._stream.flush()


@contextmanager
def job_output(log_path: Path, env: str) -> Iterator[TextIO]:
    """Send every output of the process to `log_path` until the block ends; yield the job's real stdout."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    for stream in (sys.stdout, sys.stderr):
        stream.flush()
    saved = os.dup(1), os.dup(2)
    streams = sys.stdout, sys.stderr
    public = os.fdopen(os.dup(saved[0]), "w", encoding="utf-8", buffering=1)
    with log_path.open("a", encoding="utf-8", buffering=1) as file:
        os.dup2(file.fileno(), 1)
        os.dup2(file.fileno(), 2)
        sys.stdout = sys.stderr = file
        handler = PublicLog(public)
        try:
            configure_logging(env)  # its handler writes to `sys.stdout`: the file
            logging.getLogger().addHandler(handler)
            yield public
        finally:
            logging.getLogger().removeHandler(handler)
            file.flush()
            sys.stdout, sys.stderr = streams
            os.dup2(saved[0], 1)
            os.dup2(saved[1], 2)
            for fd in saved:
                os.close(fd)
            public.close()
            configure_logging(env)  # back on the restored stdout: the file is closed next
