"""agent_step when the account's usage limit refuses the session: a failed step; the windows reach the usage watch."""

# ruff: noqa: F811 - the tests take the fixtures imported from test_agent_step by name
from datetime import UTC, datetime, timedelta

from fact.core.claude_usage import ClaudeUsage, UsageWindow
from fact.core.enums import StepOutcome
from fact.worker.harnesses.claude_code import result_from_messages
from test_agent_step import Env, FakeHarness, _result, env, handle  # noqa: F401 - fixtures
from test_claude_code_harness import LIMIT_ERROR_STREAM, REJECTED_STREAM, _messages

WEEK = UsageWindow(name="seven_day", utilization=0.5, resets_at=datetime(2030, 1, 5, tzinfo=UTC) + timedelta(days=3))


async def test_a_rejected_stream_ends_the_step_failed_naming_the_limit_and_its_reset(env: Env) -> None:
    result = await env.run(FakeHarness(result_from_messages(_messages(REJECTED_STREAM), exit_code=1)))

    assert result.outcome == StepOutcome.FAILED_ERROR  # the normal failure path: the failure cap counts it
    assert result.summary == (
        "the Claude usage limit (five_hour) refused the session until 2026-11-25 05:30 UTC:"
        " Claude usage limit reached. Your limit will reset at 3pm."
    )
    assert result.outputs.keys() == {"step_id"}  # no `resume_at`: nothing waits for the reset
    step = await env.step()
    assert (step["outcome"], step["outputs"]) == ("failed_error", {})


async def test_a_limit_without_windows_ends_the_step_failed_without_a_reset(env: Env) -> None:
    result = await env.run(FakeHarness(result_from_messages(_messages(LIMIT_ERROR_STREAM), exit_code=1)))

    assert result.outcome == StepOutcome.FAILED_ERROR
    assert result.summary.startswith("the Claude usage limit refused the session: ")


async def test_the_windows_a_session_saw_reach_the_runners_usage_watch(env: Env) -> None:
    seen: list[ClaudeUsage] = []

    async def watch(usage: ClaudeUsage) -> None:
        seen.append(usage)

    env.on_usage = watch
    harness = FakeHarness(_result().model_copy(update={"usage_windows": ClaudeUsage(windows=(WEEK,))}))
    assert (await env.run(harness)).outcome == StepOutcome.PASSED
    assert seen == [ClaudeUsage(windows=(WEEK,))]
