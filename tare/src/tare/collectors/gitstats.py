"""The day's git activity on the measured branch: commits, lines added and removed, net growth."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

from tare.gitutil import git
from tare.paths import spec

MARK = "@commit "


def collect(repo: Path, ref: str, day: date, exclude: tuple[str, ...] = ()) -> dict[str, Any]:
    """
    The commits reachable from `ref` committed on `day` (UTC), merges left out (their changes are their parents'),
    with the lines they add and remove outside the excluded paths; binary files count no lines.
    """
    start = f"{day.isoformat()}T00:00:00Z"
    end = f"{(day + timedelta(days=1)).isoformat()}T00:00:00Z"
    output = git(
        repo, "log", ref, "--no-merges", "--no-renames", "--numstat", f"--format={MARK}%H",
        f"--since={start}", f"--until={end}",
    )  # fmt: skip
    excluded = spec(exclude)
    commits = 0
    added = removed = 0
    files: set[str] = set()
    largest = 0
    current = 0
    for line in output.splitlines():
        if line.startswith(MARK):
            commits += 1
            largest = max(largest, current)
            current = 0
            continue
        parts = line.split("\t")
        if len(parts) != 3 or excluded.match_file(parts[2]):  # noqa: PLR2004 (added, removed, path)
            continue
        plus, minus, path = parts
        lines_in = int(plus) if plus.isdigit() else 0
        lines_out = int(minus) if minus.isdigit() else 0
        added += lines_in
        removed += lines_out
        current += lines_in + lines_out
        files.add(path)
    return {
        "commits": commits,
        "added": added,
        "removed": removed,
        "net": added - removed,
        "files_changed": len(files),
        "largest_commit": max(largest, current),
    }
