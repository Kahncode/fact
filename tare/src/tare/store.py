"""tare's only store: one JSON file per UTC day, `<data>/YYYY-MM-DD.json`."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import date
from pathlib import Path
from typing import Any


def path_of(data: Path, day: date) -> Path:
    return data / f"{day.isoformat()}.json"


def has(data: Path, day: date) -> bool:
    return path_of(data, day).is_file()


def read(data: Path, day: date) -> dict[str, Any] | None:
    path = path_of(data, day)
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def write(data: Path, day: date, record: dict[str, Any]) -> Path:
    """Write a day's record whole or not at all: a run stopped midway leaves no half file to resume from."""
    data.mkdir(parents=True, exist_ok=True)
    target = path_of(data, day)
    handle, temporary = tempfile.mkstemp(prefix=f".{day.isoformat()}-", suffix=".json", dir=data)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as file:
            json.dump(record, file, indent=2, ensure_ascii=False)
            file.write("\n")
        Path(temporary).chmod(0o644)  # mkstemp's file is private; a record is not
        Path(temporary).replace(target)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    return target


def days(data: Path) -> list[date]:
    """The days stored, oldest first."""
    found = []
    for path in data.glob("*.json"):
        try:
            found.append(date.fromisoformat(path.stem))
        except ValueError:
            continue
    return sorted(found)
