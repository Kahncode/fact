"""A Codex session's estimated cost: each model call of its file priced once, by its tokens, model and context."""

import json
from pathlib import Path

import pytest
from fact.harness.codex.sessions import rollout_usage

SOL, LUNA = "gpt-6.2-sol", "gpt-6-luna"
type Call = tuple[int, int, int, int]  # input (the cached and written tokens included), cached, cache writes, output


def cost(tmp_path: Path, *turns: tuple[str, list[Call]]) -> float | None:
    """Return the cost of a session file holding `turns`, each a model and its calls, every count repeated once."""
    keys = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens")
    total = dict.fromkeys(keys, 0)
    records = []
    for model, calls in turns:
        records.append({"type": "turn_context", "payload": {"model": model}})
        for call in calls:
            last = dict(zip(keys, call, strict=True))
            total = {key: total[key] + last[key] for key in keys}
            info = {"total_token_usage": total, "last_token_usage": last}
            records += [{"type": "event_msg", "payload": {"type": "token_count", "info": info}}] * 2
    path = tmp_path / "rollout.jsonl"
    path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
    usage = rollout_usage(path)
    assert usage is not None
    return usage.cost_usd


SHORT = (1000 * 2.00 + 100_000 * 0.10 + 5000 * 2.50 + 700 * 10.00) / 1e6


@pytest.mark.parametrize(
    ("turns", "dollars"),
    [
        ([(SOL, [(106_000, 100_000, 5000, 700)])], SHORT),
        ([(SOL, [(272_000, 0, 0, 0)])], 272_000 * 2.00 / 1e6),  # at the limit: still short
        # over it, every token of that call alone is at the long rates
        (
            [(SOL, [(106_000, 100_000, 5000, 700), (272_001, 270_000, 2000, 10)])],
            SHORT + (1 * 4.00 + 270_000 * 0.20 + 2000 * 5.00 + 10 * 15.00) / 1e6,
        ),
        ([(SOL, [(1000, 0, 0, 0)]), (LUNA, [(1000, 0, 0, 0)])], (1000 * 2.00 + 1000 * 0.10) / 1e6),  # each its model's
        ([(SOL, [(1000, 0, 0, 0)]), ("gpt-unlisted", [(1000, 0, 0, 0)])], None),  # never a part of the cost
        ([(SOL, [])], None),  # no call: unknown, not free
    ],
)
def test_each_call_is_priced_once_at_its_own_rates(
    tmp_path: Path, turns: list[tuple[str, list[Call]]], dollars: float | None
) -> None:
    assert cost(tmp_path, *turns) == (None if dollars is None else pytest.approx(dollars))
