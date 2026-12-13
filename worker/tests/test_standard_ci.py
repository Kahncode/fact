"""`Standard` after the PR opens: wait for CI, fix sessions with the failing jobs, push again, give up to a person."""

from datetime import UTC, datetime

from fact.core.activity_contract import (
    AGENT_STEP,
    MERGE_CHANGE_SET,
    OPEN_CHANGE_SET,
    POST_COST_COMMENT,
    RECORD_GATE_OPENED,
    SYNC_BASE,
    TEARDOWN_WORKSPACE,
    WAIT_FOR_CI,
    WRITE_CI_LOGS,
)
from fact.core.enums import RunEndCause, RunOutcome, StepOutcome
from fact.core.review_inputs import Comment
from fact.core.run_end import RunEnd
from standard_fakes import FakeActivities
from standard_harness import agent_sessions, finished, run_standard
from standard_inputs import PR, issue_run_input
from standard_question_fakes import answer, blocked
from standard_results import finished_end

MAX_CI_FIX_ATTEMPTS = 2
TWICE = 2
QUESTION = "The e2e failure looks flaky: push the merge or re-run CI?"
NOTE = "Re-run CI, it is flaky."
AT = datetime(2026, 12, 9, 13, tzinfo=UTC)


def _mention(comment_id: int, body: str) -> Comment:
    return Comment(id=comment_id, comment_type="comment", author="octo", body=f"@sofact-dev {body}", created_at=AT)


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
    (logs,) = fakes.of(WRITE_CI_LOGS)  # the whole log, in the workspace before the session
    assert f"`{logs.handle.root}/.fact-ci/job-1.log`" in fix.context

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


async def test_ci_fix_without_a_new_commit_reads_ci_again_on_the_same_head() -> None:
    fakes = FakeActivities(ci_failures=1, fix_ci_commits=False)  # a flaky job: a person re-ran it, now green
    result, _ = await run_standard(fakes, "run-ci-fix-empty-green")

    assert result.outcome == RunOutcome.SUCCEEDED
    assert len(_fix_ci_sessions(fakes)) == 1
    assert [w.pr.head_sha for w in fakes.of(WAIT_FOR_CI)] == [PR.head_sha, PR.head_sha]
    assert fakes.of(MERGE_CHANGE_SET)


async def test_ci_fixes_without_a_new_commit_still_red_run_out_of_attempts() -> None:
    fakes = FakeActivities(ci_failures=100, fix_ci_commits=False)
    result, _ = await run_standard(fakes, "run-ci-fix-empty")

    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert len(_fix_ci_sessions(fakes)) == MAX_CI_FIX_ATTEMPTS  # each one counts
    assert [w.pr.head_sha for w in fakes.of(WAIT_FOR_CI)] == [PR.head_sha] * (MAX_CI_FIX_ATTEMPTS + 1)
    end = finished_end(fakes)
    assert end is not None
    assert (end.stage, end.cause) == ("wait_for_ci", RunEndCause.OUT_OF_ATTEMPTS)


def _asking_fix(fakes_args: dict, *, behind: bool) -> FakeActivities:
    """Return fakes whose `fix_ci` asks on the issue, approved with a note; `behind`: the answer takes the base."""
    thread = [_mention(41, "re-run CI please")]
    return FakeActivities(
        fix_ci_script=[blocked(QUESTION)],
        issue_answers=[thread],
        comments=thread,
        answers=[answer("continue", instructions=NOTE)],
        gate_decisions=None,  # the issue answers
        behind_base=behind,
        sync_script=["up_to_date", "merged"],  # the first workspace is up to date; the one after the wait is not
        **fakes_args,
    )


async def test_a_ci_fix_answered_across_a_base_merge_is_not_resumed_and_ci_is_read_on_the_new_head() -> None:
    fakes = _asking_fix({"ci_failures": 1}, behind=True)
    result, _ = await run_standard(fakes, "run-ci-fix-superseded", issue_run_input())

    assert result.outcome == RunOutcome.SUCCEEDED
    assert len(fakes.of(SYNC_BASE)) == TWICE  # the answer's fresh workspace merged the base
    assert len(_fix_ci_sessions(fakes)) == 1  # the question's session alone: never resumed on the old failure
    assert [s.resume_session_id for s in fakes.of(AGENT_STEP)] == [None] * len(fakes.of(AGENT_STEP))
    assert len(fakes.of(OPEN_CHANGE_SET)) == TWICE  # the merge pushed
    assert [w.pr.head_sha for w in fakes.of(WAIT_FOR_CI)] == [PR.head_sha, "fix1"]  # CI on the new head
    assert len(fakes.gates(RECORD_GATE_OPENED)) == 1  # the question's: green merges with no second gate
    assert fakes.of(MERGE_CHANGE_SET)


async def test_a_superseded_ci_fix_on_a_red_new_head_starts_a_fresh_fix_with_the_persons_note() -> None:
    fakes = _asking_fix({"ci_failures": 2}, behind=True)
    result, _ = await run_standard(fakes, "run-ci-fix-superseded-red", issue_run_input())

    assert result.outcome == RunOutcome.SUCCEEDED
    asked, fresh = (s for s in fakes.of(AGENT_STEP) if s.stage_id == "fix_ci")
    assert fresh.resume_session_id is None
    assert "E boom" in fresh.context  # the failure on the new head
    assert NOTE in fresh.context  # the person's note from the first gate
    assert NOTE not in asked.context
    assert [w.pr.head_sha for w in fakes.of(WAIT_FOR_CI)] == [PR.head_sha, "fix1", "fix2"]


async def test_a_ci_fix_answered_without_a_base_merge_resumes_its_session() -> None:
    fakes = _asking_fix({"ci_failures": 1}, behind=False)
    result, _ = await run_standard(fakes, "run-ci-fix-resumed", issue_run_input())

    assert result.outcome == RunOutcome.SUCCEEDED
    asked, resumed = (s for s in fakes.of(AGENT_STEP) if s.stage_id == "fix_ci")
    assert (asked.resume_session_id, resumed.resume_session_id) == (None, "s-1")
    assert NOTE in resumed.context


async def test_an_implement_question_answered_across_a_base_merge_still_resumes() -> None:
    thread = [_mention(41, "v2")]
    fakes = FakeActivities(
        implement_script=[blocked(QUESTION)],
        issue_answers=[thread],
        comments=thread,
        answers=[answer("continue", instructions=NOTE)],
        gate_decisions=None,
        behind_base=True,
        sync_script=["up_to_date", "merged"],
    )
    result, _ = await run_standard(fakes, "run-implement-across-merge", issue_run_input())

    assert result.outcome == RunOutcome.SUCCEEDED
    assert len(fakes.of(SYNC_BASE)) == TWICE
    _, resumed = (s for s in fakes.of(AGENT_STEP) if s.prompt_name == "implement")
    assert resumed.resume_session_id == "s-1"
    assert NOTE in resumed.context
