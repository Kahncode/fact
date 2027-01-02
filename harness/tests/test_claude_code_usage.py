"""
Claude Code usage: a cost the result does not report stays None; a cut-short stream counts each message once.

A resumed session's `result` carries the running totals of every process before it: a step records only what its own
process counted (`model_usage_since_last_result`), else its own messages' tokens, partial and without a cost.

A woken session (two `result` messages) counts its whole session: turns over every `result`, tokens from the final
`result`'s `modelUsage`, peak context from the main session's `assistant` messages.
"""

from pathlib import Path
from typing import Any

from claude_results import result_from_messages
from fact.core.types import Usage
from fact.harness.claude_code.collector import parse_line
from fact.harness.claude_code.usage import StreamUsage

FIXTURES = Path(__file__).parent / "fixtures"
OK_STREAM = FIXTURES / "claude_stream_ok.jsonl"
WOKEN_STREAM = FIXTURES / "claude_stream_woken.jsonl"  # error_max_turns (101 turns), woken again, success (9 turns)
WOKEN_PEAK = 4 + 50_000 + 6_000  # msg_c; the subagent's larger turn does not count


def _messages(path: Path) -> list[dict[str, Any]]:
    return [m for line in path.read_text(encoding="utf-8").splitlines() if (m := parse_line(line)) is not None]


def test_a_result_without_a_cost_reports_none_not_zero() -> None:
    messages = _messages(OK_STREAM)
    result_message = next(m for m in messages if m.get("type") == "result")
    del result_message["total_cost_usd"]
    for model in result_message["model_usage_since_last_result"].values():
        del model["costUSD"]
    assert result_from_messages(messages, exit_code=0).usage.cost_usd is None


def test_stream_usage_counts_each_message_once_and_reports_no_cost() -> None:
    def assistant(message_id: str | None, **usage: int) -> dict[str, Any]:
        inner: dict[str, Any] = {"usage": usage} | ({"id": message_id} if message_id else {})
        return {"type": "assistant", "message": inner}

    stream = StreamUsage()
    for message in [
        assistant("m1", input_tokens=3, output_tokens=1),  # first content block of m1
        assistant("m1", input_tokens=3, cache_read_input_tokens=50, output_tokens=9),  # its last block: the one kept
        assistant(None, input_tokens=1, cache_creation_input_tokens=7, output_tokens=2),
        {"type": "user", "message": {"usage": {"input_tokens": 999}}},
    ]:
        stream.add(message)
    assert stream.usage() == Usage(
        tokens_in=3 + 50 + 1 + 7,
        tokens_out=9 + 2,
        cache_read_tokens=50,
        cache_write_tokens=7,
        cost_usd=None,
        partial=True,
        turns=2,
        peak_context_tokens=3 + 50,
    )


def test_a_woken_session_counts_the_whole_session() -> None:
    result = result_from_messages(_messages(WOKEN_STREAM), exit_code=0)
    assert result.num_turns == 101 + 9
    assert [(p.stop_reason, p.num_turns, p.cost_usd) for p in result.parts] == [
        ("error_max_turns", 101, 1.5),
        ("success", 9, 2.3),
    ]
    assert (result.stop_reason, result.is_error, result.final_message) == ("success", False, "done")
    # the final result's modelUsage over both models, not its `usage` (the last part only)
    assert result.usage == Usage(
        tokens_in=(9 + 3) + (133_000 + 90_000) + (11_000 + 9_000),
        tokens_out=1_120 + 50,
        cache_read_tokens=133_000 + 90_000,
        cache_write_tokens=11_000 + 9_000,
        cost_usd=2.3,
        turns=110,
        peak_context_tokens=WOKEN_PEAK,
    )


def test_a_result_without_model_usage_falls_back_to_its_usage() -> None:
    messages = _messages(OK_STREAM)
    result_message = next(m for m in messages if m.get("type") == "result")
    del result_message["modelUsage"], result_message["model_usage_since_last_result"]
    assert result_from_messages(messages, exit_code=0).usage.tokens_in == 2 + 19489 + 13121


def test_a_session_cut_short_keeps_its_peak_context() -> None:
    messages = [m for m in _messages(WOKEN_STREAM) if m.get("type") != "result"]
    usage = result_from_messages(messages, exit_code=1).usage
    assert (usage.partial, usage.turns, usage.peak_context_tokens) == (True, 3, WOKEN_PEAK)


def test_a_stream_without_assistant_messages_reports_empty_usage() -> None:
    stream = StreamUsage()
    stream.add({"type": "system", "subtype": "init", "session_id": "s-1"})
    assert stream.usage() == Usage()


def _models(tokens_in: int, tokens_out: int, cost: float) -> dict[str, Any]:
    return {"claude-opus-5-5": {"inputTokens": tokens_in, "outputTokens": tokens_out, "costUSD": cost}}


def _result(total: tuple[int, int, float], since: tuple[int, int, float] | None, **fields: object) -> dict[str, Any]:
    """Return a `result` whose running totals are `total` and, unless None, this process's part `since`."""
    message = {"type": "result", "subtype": "success", "num_turns": 1, "modelUsage": _models(*total)}
    message |= {"total_cost_usd": total[2]} | fields
    return message | ({"model_usage_since_last_result": _models(*since)} if since is not None else {})


def _assistant(message_id: str, tokens_in: int, tokens_out: int) -> dict[str, Any]:
    return {
        "type": "assistant",
        "message": {"id": message_id, "usage": {"input_tokens": tokens_in, "output_tokens": tokens_out}},
    }


FINAL = (1_700, 17, 1.7)  # the session's totals after its last process
EARLIER = (38_983_303, 112_249, 12.73)  # what the session reported before this process resumed it


def test_a_resumed_session_records_its_own_turn_not_the_session_total() -> None:
    messages = [_assistant("m1", 40_000, 300), _result((39_023_303, 112_549, 12.80), since=(40_000, 300, 0.07))]
    usage = result_from_messages(messages, exit_code=0, fresh=False).usage
    assert (usage.tokens_in, usage.tokens_out, usage.cost_usd, usage.partial) == (40_000, 300, 0.07, False)


def test_a_resume_the_usage_limit_refused_records_at_most_its_refused_turn() -> None:
    # the refusal's result repeats the session's totals and states nothing of its own
    refused = _result(EARLIER, since=None, subtype="error_during_execution", is_error=True)
    usage = result_from_messages([_assistant("m1", 0, 0), refused], exit_code=1, fresh=False).usage
    assert (usage.tokens_in, usage.tokens_out, usage.cost_usd, usage.partial) == (0, 0, None, True)


def test_a_resume_without_its_own_part_keeps_its_messages_tokens_as_partial() -> None:
    messages = [_assistant("m1", 1_000, 20), _assistant("m2", 2_000, 30), _result(EARLIER, since=None)]
    usage = result_from_messages(messages, exit_code=0, fresh=False).usage
    assert (usage.tokens_in, usage.tokens_out, usage.cost_usd, usage.partial) == (3_000, 50, None, True)


def test_the_processes_of_a_session_add_up_to_its_total() -> None:
    first = result_from_messages([_result((1_000, 10, 1.0), since=(1_000, 10, 1.0))], exit_code=0).usage
    # a live `claude`'s next turn, then a resume: each states its own part beside the running totals
    turn = result_from_messages([_result((1_500, 15, 1.5), since=(500, 5, 0.5))], exit_code=0, fresh=False).usage
    resumed = [_result((1_600, 16, 1.6), since=(70, 1, 0.07)), _result(FINAL, since=(130, 1, 0.13))]
    resume = result_from_messages(resumed, exit_code=0, fresh=False).usage
    parts = [first, turn, resume]
    summed = (sum(u.tokens_in for u in parts), sum(u.tokens_out for u in parts), sum(u.cost_usd or 0 for u in parts))
    assert (summed[0], summed[1], round(summed[2], 6)) == FINAL
