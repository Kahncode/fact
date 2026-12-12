"""
Claude Code's usage reports as `Usage`: from the `result` messages, or summed from `assistant` messages.

Only what Claude Code reported: the stream carries tokens per message but no cost, so a cut-short session's cost
stays None.

A `result`'s `modelUsage` and `total_cost_usd` are running totals of the session, not of the process: a resumed
session continues from the totals its transcript saved, so its first `result` already carries the earlier processes'
usage, and a live `claude` adds each turn to the same totals. What this process counted is each `result`'s
`model_usage_since_last_result` (per model, cost included, since the process's previous `result`), summed.
"""

from collections.abc import Iterable
from typing import Any

from fact.core.types import Usage

_TOKEN_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
_INPUT_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
# `modelUsage` names of the `usage` keys
_MODEL_KEYS = {
    "inputTokens": "input_tokens",
    "cacheCreationInputTokens": "cache_creation_input_tokens",
    "cacheReadInputTokens": "cache_read_input_tokens",
    "outputTokens": "output_tokens",
}
# a `result`'s per-model usage and cost of the calls this process counted since its previous `result`
SINCE_LAST_RESULT = "model_usage_since_last_result"


class StreamUsage:
    """
    Usage of a session from its `assistant` messages: tokens for a session cut short, peak context for every session.

    Claude Code sends one `assistant` message per content block, all with the same `message.id` and usage, so the
    last usage seen per id counts once. Claude Code reports no cost per message, so the cost stays unknown (None).
    These are the counts the messages carried: `output_tokens` may be a snapshot from the start of a message and lower
    than its final count. With no `assistant` message the session never ran: `Usage()`, not marked partial.

    Peak context and turns count only the main session's messages: a subagent's carry a `parent_tool_use_id`.
    """

    def __init__(self) -> None:
        self._by_id: dict[str, dict[str, Any]] = {}
        self._anonymous: list[dict[str, Any]] = []
        self._main_ids: set[str] = set()
        self._main_anonymous = 0
        self.peak_context: int | None = None

    def add(self, message: dict[str, Any]) -> None:
        inner = message.get("message")
        if message.get("type") != "assistant" or not isinstance(inner, dict):
            return
        usage = inner.get("usage")
        if not isinstance(usage, dict):
            return
        message_id = inner.get("id")
        if isinstance(message_id, str):
            self._by_id[message_id] = usage
        else:
            self._anonymous.append(usage)
        if message.get("parent_tool_use_id"):
            return
        if isinstance(message_id, str):
            self._main_ids.add(message_id)
        else:
            self._main_anonymous += 1
        context = sum(int(usage.get(key) or 0) for key in _INPUT_KEYS)
        self.peak_context = max(self.peak_context or 0, context)

    def usage(self) -> Usage:
        reported = [*self._by_id.values(), *self._anonymous]
        if not reported:
            return Usage()
        turns = len(self._main_ids) + self._main_anonymous
        return usage_from(_sum(reported), cost_usd=None, partial=True, turns=turns, peak_context=self.peak_context)


def _sum(usages: Iterable[dict[str, Any]]) -> dict[str, int]:
    totals: dict[str, int] = dict.fromkeys(_TOKEN_KEYS, 0)
    for u in usages:
        for key in _TOKEN_KEYS:
            totals[key] += int(u.get(key) or 0)
    return totals


def process_usage(
    results: list[dict[str, Any]], stream: StreamUsage, *, fresh: bool, turns: int | None = None
) -> Usage:
    """
    Return what this process consumed, from its `result` messages: never a session's total it did not count itself.

    Every `result` stating `model_usage_since_last_result`: their sum. Otherwise (an older Claude Code, an error result
    it numbered by hand) a `fresh` process, one that started the session and whose messages were all read, has the last
    `result`'s running totals as its own; any other (a resume, a live turn) keeps the tokens of its own `assistant`
    messages, its cost unknown and the usage partial, rather than count the earlier processes' again.
    """
    peak = stream.peak_context
    deltas = [r.get(SINCE_LAST_RESULT) for r in results]
    if results and all(isinstance(d, dict) for d in deltas):
        models = [m for d in deltas if isinstance(d, dict) for m in d.values() if isinstance(m, dict)]
        return usage_from(_model_tokens(models), _model_cost(models), turns=turns, peak_context=peak)
    if fresh and results:
        last = results[-1]
        return usage_from(session_tokens(last), result_cost(last), turns=turns, peak_context=peak)
    own = stream.usage()
    if not results:
        return own
    # what the stream showed; with no `assistant` message, nothing known, so partial rather than a known zero
    return own.model_copy(update={"partial": True, "turns": turns, "peak_context_tokens": peak})


def result_cost(result: dict[str, Any]) -> float | None:
    """Return the `result`'s `total_cost_usd`: the session's running total, None when it reports none."""
    cost = result.get("total_cost_usd")
    return float(cost) if isinstance(cost, int | float) else None


def _model_tokens(models: list[dict[str, Any]]) -> dict[str, int]:
    return _sum({usage_key: m.get(key) for key, usage_key in _MODEL_KEYS.items()} for m in models)


def _model_cost(models: list[dict[str, Any]]) -> float | None:
    """Return the models' `costUSD` summed; None when one reports none. No model: nothing was counted, 0."""
    costs = [m.get("costUSD") for m in models]
    if not all(isinstance(c, int | float) for c in costs):
        return None
    return float(sum(c for c in costs if isinstance(c, int | float)))


def session_tokens(result: dict[str, Any]) -> dict[str, int]:
    """
    Tokens of the whole session from a `result` message, in `usage` keys.

    `modelUsage` (summed over its models) covers the whole session; `usage` covers only the last part of a session
    Claude Code woke again, so it is the fallback when `modelUsage` is missing.
    """
    models = result.get("modelUsage")
    if isinstance(models, dict) and (per_model := [m for m in models.values() if isinstance(m, dict)]):
        return _model_tokens(per_model)
    u = result.get("usage")
    return _sum([u] if isinstance(u, dict) else [])


def usage_from(
    u: dict[str, Any],
    cost_usd: float | None,
    *,
    partial: bool = False,
    turns: int | None = None,
    peak_context: int | None = None,
) -> Usage:
    """`tokens_in` counts every prompt token the model read: fresh input plus cache writes and cache reads."""
    cache_read = int(u.get("cache_read_input_tokens") or 0)
    cache_write = int(u.get("cache_creation_input_tokens") or 0)
    return Usage(
        tokens_in=int(u.get("input_tokens") or 0) + cache_read + cache_write,
        tokens_out=int(u.get("output_tokens") or 0),
        cache_read_tokens=cache_read,
        cache_write_tokens=cache_write,
        cost_usd=cost_usd,
        partial=partial,
        turns=turns,
        peak_context_tokens=peak_context,
    )
