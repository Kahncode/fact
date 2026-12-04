"""
Codex's session files: its home in the workspace, where a session's file is, and what that file says of its usage.

Codex keeps each session (a thread) in `$CODEX_HOME/sessions/<yyyy>/<mm>/<dd>/rollout-<time>-<id>.jsonl`, and
`codex exec resume <id>` finds it there by its id, whatever else the home holds: a home holding only that file,
put back at the same path in a fresh workspace, resumes it. The home is under the workspace root, so a session never
reads another run's or this machine's own Codex state, and the result names the session's file.
"""

import json
from pathlib import Path

from fact.core.types import Usage

CODEX_HOME = ".codex-home"  # under the workspace root, on the run's volume in a container


def codex_home(cwd: Path) -> Path:
    """Return the Codex home of a session run in `cwd`, the workspace root."""
    return cwd / CODEX_HOME


def session_file(home: Path, session_id: str) -> Path | None:
    """Return the file holding session `session_id`, or None when the home holds none."""
    found = sorted((home / "sessions").glob(f"*/*/*/rollout-*-{session_id}.jsonl"))
    return found[-1] if found else None


def files_of(home: Path, session_id: str | None) -> list[str]:
    """Return the paths that hold the session, for the result: its file when it exists."""
    path = session_file(home, session_id) if session_id else None
    return [str(path)] if path is not None else []


def rollout_usage(path: Path | None) -> Usage | None:
    """
    Return the session's model calls (`turns`), its peak context and its tokens, from its file; None without one.

    Codex records a `token_count` event after each model call, its `last_token_usage` that call's and its
    `total_token_usage` the session's so far. The `exec` events carry only the totals, so the file is the only source
    of turns and peak context. A count repeated unchanged (a rate-limit update) is no new call.
    """
    if path is None:
        return None
    turns, peak, total = 0, None, None
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for line in lines:
        info = _token_info(line)
        if info is None or info.get("total_token_usage") == total:
            continue
        total = info.get("total_token_usage")
        turns += 1
        last = info.get("last_token_usage")
        if isinstance(last, dict) and isinstance(context := last.get("input_tokens"), int):
            peak = max(peak or 0, context)
    usage = tokens(total) if isinstance(total, dict) else Usage()
    return usage.model_copy(update={"turns": turns, "peak_context_tokens": peak})


def _token_info(line: str) -> dict | None:
    try:
        record = json.loads(line)
    except ValueError:
        return None
    payload = record.get("payload") if isinstance(record, dict) else None
    if not isinstance(payload, dict) or payload.get("type") != "token_count":
        return None
    info = payload.get("info")
    return info if isinstance(info, dict) else None


def tokens(usage: dict) -> Usage:
    """
    Return Codex's token counts as `Usage`, its cost unknown: Codex reports none.

    Its `input_tokens` already include the cached ones (`cached_input_tokens`) and the cache writes, and its
    `output_tokens` the reasoning ones, as fact counts them.
    """

    def count(key: str) -> int:
        value = usage.get(key)
        return value if isinstance(value, int) else 0

    return Usage(
        tokens_in=count("input_tokens"),
        tokens_out=count("output_tokens"),
        cache_read_tokens=count("cached_input_tokens"),
        cache_write_tokens=count("cache_write_input_tokens"),
    )
