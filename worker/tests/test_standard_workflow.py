"""`.fact/workflows/standard.py` against fake activities registered under the real names, replaying the green run's history."""

import pytest
from fact.core.activity_contract import (
    AGENT_INTERRUPTED,
    AGENT_STEP,
    CLASSIFY_SIGNALS,
    DESCRIBE_CHANGE_SET,
    LABEL_CHANGE_SET,
    MERGE_CHANGE_SET,
    NOTIFY,
    OPEN_CHANGE_SET,
    PREPARE_WORKSPACE,
    PUSH_BRANCH,
    RECORD_GATE_OPENED,
    RECORD_RUN_STARTED,
    REPORT_STATUS,
    SHELL_STEP,
    TEARDOWN_WORKSPACE,
    WAIT_FOR_CI,
)
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.gates import GateDecision
from fact.core.types import StepResult
from fact.sdk.sessions import MAX_RESUMES
from fact.worker.loader import sandbox_runner
from standard_fakes import FakeActivities
from standard_harness import (
    MAX_FIX_ATTEMPTS,
    STANDARD,
    agent_sessions,
    change_set_states,
    checks,
    finished,
    run_standard,
)
from standard_inputs import BRANCH, MET, PR, RUN_URL
from standard_question_fakes import blocked
from temporalio.client import WorkflowFailureError, WorkflowHistory
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import ApplicationError
from temporalio.worker import Replayer

IMPLEMENT_TITLE = "feat(widget): add the widget"  # what the fake implement session answers


async def test_green_path() -> None:
    fakes = FakeActivities()
    result, history = await run_standard(fakes, "run-green")

    assert result.outcome == RunOutcome.SUCCEEDED
    assert result.prs == [PR]
    (change_set,) = result.outputs  # opened, then merged by fact
    assert (change_set.output_type, change_set.state, change_set.change_set_prs()) == ("change_set", "merged", [PR])
    assert change_set_states(fakes) == ["open", "merged"]
    order = [n for n, _ in fakes.calls]
    assert order[0] == RECORD_RUN_STARTED
    (started,) = fakes.of(RECORD_RUN_STARTED)
    assert [e.model_dump() for e in started.manifest or []] == STANDARD.manifest()  # the graph the UI draws
    assert order.index(PREPARE_WORKSPACE) < order.index(AGENT_STEP)
    assert order.index(PUSH_BRANCH) < order.index(OPEN_CHANGE_SET) < order.index(WAIT_FOR_CI)
    assert order.index(WAIT_FOR_CI) < order.index(CLASSIFY_SIGNALS) < order.index(LABEL_CHANGE_SET)
    assert order.index(LABEL_CHANGE_SET) < order.index(MERGE_CHANGE_SET)
    assert order[-1] == TEARDOWN_WORKSPACE
    assert [(r.task_key, r.event) for r in fakes.of(REPORT_STATUS)] == [
        ("fact:acme/widget", "run_started"),
        ("fact:acme/widget", "prs_opened"),
        ("fact:acme/widget", "merged"),
    ]
    assert fakes.of(REPORT_STATUS)[1].prs == [PR]
    assert agent_sessions(fakes) == [
        ("implement", 1, "implement"),
        ("review", 1, "review"),
        ("learn", 1, "learn"),
        ("describe_change", 1, "describe_change"),
        ("classify", 1, "classify"),  # once CI is green
    ]
    agents = [i for i, n in enumerate(order) if n == AGENT_STEP]
    assert agents[2] < order.index(PUSH_BRANCH) < order.index(WAIT_FOR_CI) < agents[3]  # learn, then the description
    (labeled,) = fakes.of(LABEL_CHANGE_SET)
    assert (labeled.stage_id, labeled.prs) == ("label_prs", [PR])
    assert labeled.change_set.classification.route == "auto_merge"
    assert [(s.stage_id, s.attempt, s.check) for s in fakes.of(SHELL_STEP)] == [
        ("setup", 1, "setup"),
        ("lint", 1, "lint"),
        ("test", 1, "test"),
    ]
    described, _ = fakes.of(DESCRIBE_CHANGE_SET)  # the PR opens with it, then the final diff's
    assert (described.title, described.summary) == (IMPLEMENT_TITLE, "implement done")  # never learn's
    assert [c.model_dump() for c in described.criteria] == [MET]  # a low finding needs no address_review
    assert [(c.name, c.outcome) for c in described.check_results] == [("lint", "passed"), ("test", "passed")]
    (pr_spec,) = fakes.of(OPEN_CHANGE_SET)
    assert (pr_spec.branch, pr_spec.title, pr_spec.run_url, pr_spec.attempt) == (BRANCH, IMPLEMENT_TITLE, RUN_URL, 1)
    (ci_spec,) = fakes.of(WAIT_FOR_CI)
    assert (ci_spec.stage_id, ci_spec.attempt, ci_spec.pr) == ("wait_for_ci", 1, PR)
    assert finished(fakes) == RunOutcome.SUCCEEDED

    # Replay through JSON: the code is deterministic and the history serializes with our converter.
    replayed = WorkflowHistory.from_json("run-green", history.to_json())
    replayer = Replayer(workflows=[STANDARD], data_converter=pydantic_data_converter, workflow_runner=sandbox_runner())
    await replayer.replay_workflow(replayed)


async def test_two_failures_then_green() -> None:
    fakes = FakeActivities(test_failures=2)
    result, _ = await run_standard(fakes, "run-two-failures")

    assert result.outcome == RunOutcome.SUCCEEDED
    assert agent_sessions(fakes) == [
        ("implement", 1, "implement"),
        ("implement", 2, "fix_checks"),
        ("implement", 3, "fix_checks"),
        ("review", 1, "review"),
        ("learn", 1, "learn"),
        ("describe_change", 1, "describe_change"),
        ("classify", 1, "classify"),
    ]
    fix = fakes.of(AGENT_STEP)[1]
    assert "### test: `pytest` exited with 1" in fix.context
    assert "FAILED test_widget" in fix.context
    assert ".fact-logs/test-1-output.log`" in fix.context  # its whole log, in the workspace before the session
    rounds = [(stage, n) for n in (1, 2, 3) for stage in ("lint", "test")]
    assert [(s.stage_id, s.attempt) for s in checks(fakes)] == rounds  # each check its own stage, an attempt a round
    assert len(fakes.of(OPEN_CHANGE_SET)) == 1


async def test_exhausted_checks_ask_a_person_who_ends_the_run() -> None:
    fakes = FakeActivities(test_failures=100)  # the gate is rejected
    result, _ = await run_standard(fakes, "run-exhausted")

    (gate,) = fakes.gates(RECORD_GATE_OPENED)
    assert (gate.stage, gate.details["stage"]) == ("needs_human", "test")
    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert result.prs == []
    assert "test" in result.summary
    assert len(fakes.of(AGENT_STEP)) == 1 + MAX_FIX_ATTEMPTS
    assert len(checks(fakes)) == 2 * (MAX_FIX_ATTEMPTS + 1)
    assert fakes.of(OPEN_CHANGE_SET) == []
    assert finished(fakes) == RunOutcome.NEEDS_HUMAN
    assert len(fakes.of(TEARDOWN_WORKSPACE)) == 1  # at the gate, its commits pushed; the failed end keeps none


async def test_a_person_approving_exhausted_checks_sends_them_round_again() -> None:
    fixes_and_one_more = MAX_FIX_ATTEMPTS + 2  # every check round of the first loop fails, then one fix more
    fakes = FakeActivities(test_failures=fixes_and_one_more, gate_decisions=[GateDecision.APPROVE])
    result, _ = await run_standard(fakes, "run-exhausted-again")

    assert result.outcome == RunOutcome.SUCCEEDED
    assert [g.stage for g in fakes.gates(RECORD_GATE_OPENED)] == ["needs_human"]
    fixes = [p for _, _, p in agent_sessions(fakes) if p == "fix_checks"]
    assert len(fixes) == MAX_FIX_ATTEMPTS + 1  # the second loop's first fix made them green
    assert len(fakes.of(OPEN_CHANGE_SET)) == 1


async def test_a_fix_that_does_not_pass_asks_saying_how_many_fixes_ran() -> None:
    fakes = FakeActivities(test_failures=100, fix_checks_script=[blocked()])  # blocked with no question and no blocker
    result, _ = await run_standard(fakes, "run-fix-blocked")

    (gate,) = fakes.gates(RECORD_GATE_OPENED)
    assert (gate.stage, gate.details["stage"]) == ("needs_human", "test")
    assert "after 1 fix session:" in gate.details["summary"]
    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert "after 1 fix session:" in result.summary


async def test_a_person_stopping_a_fix_ends_the_run_without_asking_again() -> None:
    fakes = FakeActivities(test_failures=100, fix_checks_script=[blocked("which fixture?")])  # its gate is rejected
    result, _ = await run_standard(fakes, "run-fix-stopped")

    (gate,) = fakes.gates(RECORD_GATE_OPENED)  # the question's: no second gate at `checks`
    assert gate.details["question"] == "which fixture?"
    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert result.summary.startswith("implement ended needs_human")
    assert [s.check for s in checks(fakes)] == ["lint", "test"]  # one round: the stopped fix ends the loop
    assert finished(fakes) == RunOutcome.NEEDS_HUMAN


async def test_a_fix_whose_activity_fails_ends_the_run_failed() -> None:
    error = ApplicationError("harness crashed", non_retryable=True)
    fakes = FakeActivities(test_failures=100, fix_checks_script=[error])
    result, _ = await run_standard(fakes, "run-fix-errored")

    assert result.outcome == RunOutcome.FAILED
    assert result.summary.startswith("implement ended failed_error: the session failed")
    assert fakes.gates(RECORD_GATE_OPENED) == []
    assert finished(fakes) == RunOutcome.FAILED


async def test_pr_goes_on_the_branch_the_workspace_checked_out() -> None:
    fakes = FakeActivities(checked_out=f"{BRANCH}-2")
    result, _ = await run_standard(fakes, "run-branch-taken")

    assert result.outcome == RunOutcome.SUCCEEDED
    (pr_spec,) = fakes.of(OPEN_CHANGE_SET)
    assert pr_spec.branch == f"{BRANCH}-2"


@pytest.mark.parametrize(
    ("fakes", "outcome", "agent_steps"),
    [
        (FakeActivities(setup_outcome=StepOutcome.FAILED_CHECKS), RunOutcome.NEEDS_HUMAN, 0),
        (FakeActivities(implement_outcome=StepOutcome.FAILED_ERROR), RunOutcome.FAILED, 2),  # tried once more
        (FakeActivities(implement_outcome=StepOutcome.NEEDS_HUMAN), RunOutcome.NEEDS_HUMAN, 1),
    ],
    ids=["setup_failed", "implement_failed", "implement_blocked"],
)
async def test_run_ending_before_checks_opens_no_pr(
    fakes: FakeActivities, outcome: RunOutcome, agent_steps: int
) -> None:
    result, _ = await run_standard(fakes, "run-ends-early")

    assert result.outcome == outcome
    assert len(fakes.of(AGENT_STEP)) == agent_steps
    assert checks(fakes) == []
    assert fakes.of(OPEN_CHANGE_SET) == []
    assert finished(fakes) == outcome


RETRYABLE = StepResult(
    outcome=StepOutcome.NEEDS_HUMAN,
    summary="rate limited",
    outputs={"status": "blocked", "retryable": True, "blocker": "API rate limit"},
    session_id="s-1",
)
INTERRUPTED = ApplicationError("worker stopped", "s-1", type=AGENT_INTERRUPTED, non_retryable=True)


async def test_retryable_block_resumes_the_session_once() -> None:
    fakes = FakeActivities(implement_script=[RETRYABLE])
    result, _ = await run_standard(fakes, "run-retryable")

    assert result.outcome == RunOutcome.SUCCEEDED
    first, second, _review, _learn, _described, _classify = fakes.of(AGENT_STEP)
    assert (first.attempt, first.resume_session_id) == (1, None)
    assert (second.stage_id, second.attempt, second.prompt_name) == ("implement", 2, "implement")
    assert second.resume_session_id == "s-1"
    assert "API rate limit" in second.context


async def test_retryable_block_twice_needs_a_human() -> None:
    fakes = FakeActivities(implement_script=[RETRYABLE, RETRYABLE])
    result, _ = await run_standard(fakes, "run-retryable-twice")

    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert len(fakes.of(AGENT_STEP)) == MAX_RESUMES + 1  # one resume, never more
    (gate,) = fakes.gates(RECORD_GATE_OPENED)  # out of resumes, the blocker goes to a person
    assert "API rate limit" in gate.details["question"]
    assert fakes.of(OPEN_CHANGE_SET) == []


NO_ANSWER = StepResult(
    outcome=StepOutcome.FAILED_ERROR, summary="the agent ended without a structured answer: ok", session_id="s-1"
)


async def test_failed_error_resumes_the_session_once() -> None:
    fakes = FakeActivities(implement_script=[NO_ANSWER])
    result, _ = await run_standard(fakes, "run-no-answer")

    assert result.outcome == RunOutcome.SUCCEEDED
    _, again, _review, _learn, _described, _classify = fakes.of(AGENT_STEP)
    assert (again.attempt, again.resume_session_id) == (2, "s-1")
    assert "structured final answer" in again.context


async def test_interrupted_worker_resumes_the_session() -> None:
    fakes = FakeActivities(implement_script=[INTERRUPTED])
    result, _ = await run_standard(fakes, "run-interrupted")

    assert result.outcome == RunOutcome.SUCCEEDED
    _, resumed, _review, _learn, _described, _classify = fakes.of(AGENT_STEP)
    assert (resumed.attempt, resumed.resume_session_id) == (2, "s-1")
    assert "worker" in resumed.context


async def test_interrupted_twice_fails_the_run() -> None:
    fakes = FakeActivities(implement_script=[INTERRUPTED, INTERRUPTED])
    with pytest.raises(WorkflowFailureError):
        await run_standard(fakes, "run-interrupted-twice")
    assert len(fakes.of(AGENT_STEP)) == MAX_RESUMES + 1
    assert finished(fakes) == RunOutcome.FAILED
    assert fakes.of(TEARDOWN_WORKSPACE) == []


@pytest.mark.parametrize("broken", [TEARDOWN_WORKSPACE, RECORD_RUN_STARTED, REPORT_STATUS, NOTIFY])
async def test_best_effort_activity_failure_does_not_fail_the_run(broken: str) -> None:
    fakes = FakeActivities(broken=broken)
    result, _ = await run_standard(fakes, "run-best-effort")
    assert result.outcome == RunOutcome.SUCCEEDED


async def test_failing_activity_fails_the_run_and_records_it() -> None:
    fakes = FakeActivities(broken=PREPARE_WORKSPACE)
    with pytest.raises(WorkflowFailureError):
        await run_standard(fakes, "run-prepare-broken")
    assert finished(fakes) == RunOutcome.FAILED
