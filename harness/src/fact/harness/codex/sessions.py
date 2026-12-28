"""
Codex's session files: its home in the workspace, where a session's file is, and what that file says of its usage.

Codex keeps each session (a thread) in `$CODEX_HOME/sessions/<yyyy>/<mm>/<dd>/rollout-<time>-<id>.jsonl`, and
`codex exec resume <id>` finds it there by its id, whatever else the home holds: a home holding only that file,
put back at the same path in a fresh workspace, resumes it. The home is under the workspace root, so a session never
reads another run's or this machine's own Codex state, and the result names the session's file.
"""

import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from fact.core.types import Usage
from fact.harness.codex.prices import call_cost

CODEX_HOME = ".codex-home"  # under the workspace root, on the run's volume in a container


def codex_home(root: Path) -> Path:
    """Return the Codex home of a session in the workspace `root`, wherever in it `codex` runs."""
    return root / CODEX_HOME


def session_file(home: Path, session_id: str) -> Path | None:
    """Return the file holding session `session_id`, or None when the home holds none."""
    found = sorted((home / "sessions").glob(f"*/*/*/rollout-*-{session_id}.jsonl"))
    return found[-1] if found else None


@dataclass(frozen=True)
class Earlier:
    """What a resumed session's file held before this invocation: its line count and its last token totals."""

    lines: int = 0
    total: dict | None = None


def _lines(path: Path) -> list[str] | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None


def lines_since(path: Path, earlier: Earlier | None) -> list[str]:
    """Return the lines of a session's file this invocation wrote: those after the ones `earlier` counted."""
    return (_lines(path) or [])[earlier.lines if earlier is not None else 0 :]


def earlier_of(path: Path | None) -> Earlier | None:
    """
    Return what the file of a session about to resume already holds, None without one.

    `codex exec resume` appends to the session's file, and its `turn.completed` usage is the thread's whole, so a
    resumed invocation counts only what comes after this and subtracts these totals.
    """
    lines = _lines(path) if path is not None else None
    if lines is None:
        return None
    total = None
    for line in lines:
        if (info := _token_info(_record(line))) is not None:
            total = info.get("total_token_usage")
    return Earlier(lines=len(lines), total=total if isinstance(total, dict) else None)


def since(usage: dict, earlier: Earlier | None) -> dict:
    """Return Codex's token totals `usage` less the earlier invocations' (`earlier`), each count at least zero."""
    before = earlier.total if earlier is not None and earlier.total else {}
    return {
        key: max(value - before[key], 0) if isinstance(value, int) and isinstance(before.get(key), int) else value
        for key, value in usage.items()
    }


def rollout_usage(path: Path | None, earlier: Earlier | None = None) -> Usage | None:
    """
    Return this invocation's model calls (`turns`), its peak context, tokens and cost, from the session's file.

    None without one. Codex records a `token_count` event after each model call, its `last_token_usage` that call's
    and its `total_token_usage` the session's so far. The `exec` events carry only the totals, so the file is the only
    source of turns and peak context. A count repeated unchanged (a rate-limit update) is no new call. On a resume,
    the lines `earlier` counted are the earlier invocations' and its totals are subtracted.

    The cost is estimated: each call priced by itself (`call_cost`), on the model of the turn it is in. It is None once
    one call cannot be priced, its model not in the table or its own counts missing.
    """
    if path is None:
        return None
    lines = _lines(path)
    if lines is None:
        return None
    turns, peak, model = 0, None, None
    cost: Decimal | None = Decimal(0)
    total = earlier.total if earlier is not None else None
    for line in lines[earlier.lines if earlier is not None else 0 :]:
        record = _record(line)
        model = _turn_model(record) or model
        info = _token_info(record)
        if info is None or info.get("total_token_usage") == total:
            continue
        total = info.get("total_token_usage")
        turns += 1
        last = info.get("last_token_usage")
        if isinstance(last, dict) and isinstance(context := last.get("input_tokens"), int):
            peak = max(peak or 0, context)
            priced = call_cost(model, tokens(last))
        else:
            priced = None
        cost = None if cost is None or priced is None else cost + priced
    usage = tokens(since(total, earlier)) if turns and isinstance(total, dict) else Usage()
    dollars = float(cost) if turns and cost is not None else None
    return usage.model_copy(update={"turns": turns, "peak_context_tokens": peak, "cost_usd": dollars})


def rollout_model(path: Path | None, earlier: Earlier | None = None) -> str | None:
    """
    Return the model this invocation's turns ran on, from the session's file: the last `turn_context` record's `model`.

    None without a file or a turn that names one (Codex's `exec` events name no model). On a resume, only the lines
    after those `earlier` counted are read.
    """
    lines = _lines(path) if path is not None else None
    model = None
    for line in (lines or [])[earlier.lines if earlier is not None else 0 :]:
        model = _turn_model(_record(line)) or model
    return model


def _record(line: str) -> dict:
    """Return a line's record, empty when it holds none."""
    try:
        record = json.loads(line)
    except ValueError:
        return {}
    return record if isinstance(record, dict) else {}


def _turn_model(record: dict) -> str | None:
    """Return the model a `turn_context` record names, None for any other record."""
    payload = record.get("payload")
    found = payload.get("model") if record.get("type") == "turn_context" and isinstance(payload, dict) else None
    return found if isinstance(found, str) and found else None


def _token_info(record: dict) -> dict | None:
    payload = record.get("payload")
    if not isinstance(payload, dict) or payload.get("type") != "token_count":
        return None
    info = payload.get("info")
    return info if isinstance(info, dict) else None


def tokens(usage: dict) -> Usage:
    """
    Return Codex's token counts as `Usage`, without a cost: Codex reports none (`rollout_usage` estimates it).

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
