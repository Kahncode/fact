"""`Standard` after the PR opens: wait for CI, fix sessions with the failing jobs, push again, give up to a person."""

from fact.core.activity_contract import (
    AGENT_STEP,
    OPEN_CHANGE_SET,
    POST_COST_COMMENT,
    RECORD_GATE_OPENED,
    TEARDOWN_WORKSPACE,
    WAIT_FOR_CI,
)
from fact.core.enums import RunEndCause, RunOutcome, StepOutcome
from fact.core.run_end import RunEnd
from standard_harness import FakeActivities, agent_sessions, finished, run_standard
from standard_inputs import PR
from standard_results import finished_end

MAX_CI_FIX_ATTEMPTS = 2


def _fix_ci_sessions(fakes: FakeActivities) -> list[tuple[str, int, str]]:
    return [s for s in agent_sessions(fakes) if s[0] == "fix_ci"]


async def test_ci_failure_goes_to_a_fix_session_then_pushes_and_waits_again() -> None:
    fakes = FakeActivities(ci_failures=1)
    result, _ = await run_standard(fakes, "run-ci-fixed")

    assert result.outcome == RunOutcome.SUCCEEDED
    assert _fix_ci_sessions(fakes) == [("fix_ci", 1, "fix_ci")]
    fix = next(s for s in fakes.of(AGENT_STEP) if s.stage_id == "fix_ci")
    assert "https://ci/1" in fix.context
    assert "E boom" in fix.context

    pushes = fakes.of(OPEN_CHANGE_SET)
    assert [p.attempt for p in pushes] == [1, 2]  # one `open_pr` step per push
    assert pushes[1].title == pushes[0].title  # the same PR text, updated in place
    waits = fakes.of(WAIT_FOR_CI)
    assert [(w.attempt, w.pr.head_sha) for w in waits] == [(1, PR.head_sha), (2, "fix1")]  # CI on the new head
    assert result.prs == [PR.model_copy(update={"head_sha": "fix1"})]
    assert fakes.of(POST_COST_COMMENT)[-1].prs == result.prs


async def test_exhausted_ci_fixes_need_a_human_with_the_pr_open() -> None:
    fakes = FakeActivities(ci_failures=100)
    result, _ = await run_standard(fakes, "run-ci-exhausted")

    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert "CI not green" in result.summary
    assert result.prs == [PR.model_copy(update={"head_sha": f"fix{MAX_CI_FIX_ATTEMPTS}"})]
    assert len(_fix_ci_sessions(fakes)) == MAX_CI_FIX_ATTEMPTS
    assert len(fakes.of(WAIT_FOR_CI)) == MAX_CI_FIX_ATTEMPTS + 1
    assert len(fakes.of(OPEN_CHANGE_SET)) == MAX_CI_FIX_ATTEMPTS + 1
    (comment,) = fakes.of(POST_COST_COMMENT)  # once, after the run's end is recorded, on the open PR
    assert comment.prs == result.prs
    assert finished(fakes) == RunOutcome.NEEDS_HUMAN
    assert fakes.of(TEARDOWN_WORKSPACE) == []
    assert fakes.gates(RECORD_GATE_OPENED) == []  # no gate: the run-end hold asks the person on the task
    end = RunEnd(
        stage="wait_for_ci",
        attempt=MAX_CI_FIX_ATTEMPTS + 1,
        limit=MAX_CI_FIX_ATTEMPTS,
        cause=RunEndCause.OUT_OF_ATTEMPTS,
    )
    assert (result.end, finished_end(fakes)) == (end, end)


async def test_ci_that_never_finishes_needs_a_human_without_a_fix() -> None:
    fakes = FakeActivities(ci_timed_out=True)
    result, _ = await run_standard(fakes, "run-ci-stuck")

    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert _fix_ci_sessions(fakes) == []
    assert len(fakes.of(WAIT_FOR_CI)) == 1
    end = RunEnd(stage="wait_for_ci", attempt=1, limit=MAX_CI_FIX_ATTEMPTS, cause=RunEndCause.TIMED_OUT)
    assert finished_end(fakes) == end


async def test_blocked_ci_fix_stops_the_loop() -> None:
    fakes = FakeActivities(ci_failures=100, fix_ci_outcome=StepOutcome.NEEDS_HUMAN)
    result, _ = await run_standard(fakes, "run-ci-fix-blocked")

    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert len(_fix_ci_sessions(fakes)) == 1
    assert len(fakes.of(OPEN_CHANGE_SET)) == 1  # nothing new to push
    assert len(fakes.of(WAIT_FOR_CI)) == 1
    end = finished_end(fakes)
    assert end is not None
    assert (end.stage, end.cause) == ("wait_for_ci", RunEndCause.NOT_PASSED)  # a fix that did not pass: no limit hit


async def test_ci_fix_without_a_new_commit_stops_the_loop() -> None:
    fakes = FakeActivities(ci_failures=100, fix_ci_commits=False)
    result, _ = await run_standard(fakes, "run-ci-fix-empty")

    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert len(_fix_ci_sessions(fakes)) == 1
    assert len(fakes.of(OPEN_CHANGE_SET)) == 1 + 1  # opened, then pushed again with nothing new
    assert len(fakes.of(WAIT_FOR_CI)) == 1  # CI on the same commit would fail the same way
