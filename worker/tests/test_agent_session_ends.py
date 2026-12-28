"""How a session ended, from the harness's result, mapped to the agent step's outcome (`agent_outcome`'s table)."""

# ruff: noqa: F811 - the tests take the fixtures imported from agent_env by name
from datetime import UTC, datetime, timedelta

import pytest
from agent_env import (
    DONE,
    Env,
    FakeHarness,
    env,  # noqa: F401 - fixture
    handle,  # noqa: F401 - fixture
    result,
)
from fact.core.activity_contract import AGENT_INTERRUPTED
from fact.core.claude_usage import ClaudeUsage, ClaudeWindow
from fact.core.codex_usage import CodexUsage, CodexWindow
from fact.core.enums import StepOutcome
from fact.core.harness_protocol import LIMIT_RESETS_OUTPUT
from fact.core.subscription_usage import SubscriptionUsage
from fact.sdk.pool_holds import limit_refused
from fact.sdk.sessions import error_retry_context
from fact.worker.activities import agent_outcome
from fact.worker.usage_watch import Refusal
from temporalio.exceptions import ApplicationError

RESET = datetime(2026, 11, 25, 5, 30, tzinfo=UTC)
FIVE_HOUR = ClaudeWindow(name="five_hour", utilization=1.0, resets_at=RESET, rejected=True)
WEEK = ClaudeWindow(name="seven_day", utilization=0.5, resets_at=datetime(2030, 1, 5, tzinfo=UTC) + timedelta(days=3))


@pytest.mark.parametrize(
    ("end", "extra", "outcome", "summary"),
    [
        ("answered", {}, StepOutcome.PASSED, "Added the thing."),
        ("answered", {"answer": {"status": "blocked", "summary": "s", "blocker": "b"}}, StepOutcome.NEEDS_HUMAN, "b"),
        (  # passed with no change: the reason is its summary
            "answered",
            {"answer": {"status": "nothing_to_do", "summary": "s", "reason": " Already on main. "}},
            StepOutcome.PASSED,
            "Already on main.",
        ),
        (
            "answered",
            {"answer": {"status": "nothing_to_do", "summary": "s"}},
            StepOutcome.FAILED_ERROR,
            "nothing_to_do without a `reason`",
        ),
        ("no_answer", {"answer": None}, StepOutcome.FAILED_ERROR, "the agent ended without a structured answer"),
        ("credential_error", {"answer": None}, StepOutcome.FAILED_ERROR, "credential is missing or refused"),
        ("rate_limited", {"answer": None}, StepOutcome.FAILED_ERROR, "the usage limit refused the session"),
        ("error", {"answer": None}, StepOutcome.FAILED_ERROR, "all done"),
    ],
)
async def test_each_session_end_gives_its_outcome(
    env: Env, end: str, extra: dict[str, object], outcome: StepOutcome, summary: str
) -> None:
    got = await env.run(FakeHarness(result(end, **extra)))
    assert got.outcome == outcome
    assert summary in got.summary
    assert (await env.step())["outcome"] == outcome


async def test_an_interrupted_session_is_resumed_on_the_next_attempt(env: Env) -> None:
    with pytest.raises(ApplicationError) as info:
        await env.run(FakeHarness(result("interrupted", answer=None)))
    assert (info.value.type, list(info.value.details), info.value.non_retryable) == (AGENT_INTERRUPTED, ["s-1"], True)


async def test_a_credential_error_is_a_failure_the_session_does_not_retry(env: Env) -> None:
    got = await env.run(FakeHarness(result("credential_error", answer=None)))
    assert got.outputs["session_end"] == "credential_error"
    assert error_retry_context(got) is None
    assert error_retry_context(await env.run(FakeHarness(result("error", answer=None)), attempt=2)) is not None


async def test_a_usage_limit_marks_the_step_with_its_reset_and_tells_the_runner(env: Env) -> None:
    refusals: list[Refusal | None] = []

    async def watch(_usage: SubscriptionUsage, refusal: Refusal | None) -> None:
        refusals.append(refusal)

    env.on_usage = watch
    refused = result("rate_limited", answer=None, final_message="limit reached", limit_resets_at=RESET)
    refused = refused.model_copy(update={"usage_windows": SubscriptionUsage(claude=ClaudeUsage(windows=(FIVE_HOUR,)))})
    got = await env.run(FakeHarness(refused))
    assert (
        got.summary
        == "the usage limit (Claude five_hour) refused the session until 2026-11-25 05:30 UTC: limit reached"
    )
    # the run waits for the reset and resumes the session, no error retry taken (`fact.sdk.pool_holds`)
    assert limit_refused(got)
    assert datetime.fromisoformat(got.outputs[LIMIT_RESETS_OUTPUT]) == RESET
    assert error_retry_context(got) is None
    assert refusals == [Refusal(RESET)]  # the runner pauses its pools until the reset


async def test_an_answer_that_does_not_match_the_schema_fails_the_step(env: Env) -> None:
    got = await env.run(FakeHarness(result(answer={"status": "maybe", "summary": "?"})))
    assert got.outcome == StepOutcome.FAILED_ERROR
    assert "does not match its schema at status" in got.summary


async def test_an_oversized_answer_fails_the_step(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent_outcome, "OUTPUTS_MAX_BYTES", 10)
    got = await env.run(FakeHarness())
    assert got.outcome == StepOutcome.FAILED_ERROR
    assert "byte limit" in got.summary
    assert got.outputs == {}


async def test_the_windows_a_session_saw_reach_the_runners_usage_watch(env: Env) -> None:
    seen: list[SubscriptionUsage] = []
    usage_windows = SubscriptionUsage(claude=ClaudeUsage(windows=(WEEK,)))

    async def watch(usage: SubscriptionUsage, refusal: Refusal | None) -> None:
        assert refusal is None
        seen.append(usage)

    env.on_usage = watch
    harness = FakeHarness(result().model_copy(update={"usage_windows": usage_windows}))
    assert (await env.run(harness)).outputs["status"] == DONE["status"]
    assert seen == [usage_windows]


async def test_a_window_of_an_unknown_length_is_a_warning_on_the_step(env: Env) -> None:
    windows = tuple(CodexWindow(minutes=m, utilization=0.5, resets_at=RESET) for m in (1440, 43200))
    seen = SubscriptionUsage(codex=CodexUsage(windows=windows))
    got = await env.run(FakeHarness(result().model_copy(update={"usage_windows": seen})))
    assert got.outcome == StepOutcome.PASSED
    [warning] = got.outputs["warning"].splitlines()  # the 30-day window is known
    assert "Codex" in warning
    assert "`1440m`, 1440 minutes" in warning
