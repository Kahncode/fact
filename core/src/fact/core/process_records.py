"""
The records `fact dev` keeps of the processes it starts, in `<data_dir>/run/<name>.json`, read by the CLI and the API.

A record names the process's role, build, pid and process start time; the process is alive while that pid runs and
started when recorded (within `START_TIME_TOLERANCE_S`), so a reused pid is never taken for it.
"""

import json
from dataclasses import dataclass
from pathlib import Path

import psutil

RUN_SUBDIR = "run"
START_TIME_TOLERANCE_S = 1.0  # start times are read from the OS clock; a reused pid starts later than this
UPGRADE_FILE = "upgrade.json"  # a breaking upgrade in progress (`fact.cli.breaking`), not a process record


@dataclass(frozen=True)
class ProcessRecord:
    role: str
    build: str
    pid: int
    started: float  # process start time, seconds since the epoch
    port: int | None
    command: list[str]


def run_dir(data_dir: Path) -> Path:
    return data_dir / RUN_SUBDIR


def recorded(directory: Path) -> dict[str, ProcessRecord | None]:
    """Every process record in `directory` by name, None for an unreadable one; nothing is changed."""
    found: dict[str, ProcessRecord | None] = {}
    for path in sorted(directory.glob("*.json")):
        if path.name == UPGRADE_FILE:
            continue
        try:
            found[path.stem] = ProcessRecord(**json.loads(path.read_text(encoding="utf-8")))
        except OSError, ValueError, TypeError:
            found[path.stem] = None
    return found


def find_process(record: ProcessRecord) -> psutil.Process | None:
    """Return the record's process if its pid is alive and started when recorded, else None."""
    try:
        proc = psutil.Process(record.pid)
        if abs(proc.create_time() - record.started) > START_TIME_TOLERANCE_S:
            return None
        if proc.status() == psutil.STATUS_ZOMBIE:
            return None
    except psutil.Error:
        return None
    return proc


def live_records(directory: Path) -> dict[str, ProcessRecord]:
    """Return the recorded processes still alive."""
    return {n: r for n, r in recorded(directory).items() if r is not None and find_process(r) is not None}
