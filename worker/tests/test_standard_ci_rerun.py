"""`Standard` when a CI fix finds a cause outside the change: the failed jobs re-run once per head, flaky tests filed."""

import pytest
from fact.core.activity_contract import (
    AGENT_STEP,
    FILE_FOLLOW_UPS,
    OPEN_CHANGE_SET,
    RECORD_GATE_OPENED,
    RECORD_STEP_OUTCOME,
    RERUN_CI,
    WAIT_FOR_CI,
)
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.types import StepResult
from standard_fakes import FakeActivities
from standard_harness import run_standard
from standard_inputs import PR
from standard_rerun_fakes import RERUN_STEP

TEST = "core/tests/test_clock.py::test_tick"
FLAKY = {"test": TEST, "error": "E   AssertionError: tick late", "job_url": "https://ci/1"}
NOT_GRANTED = "fact could not re-run the failed jobs on acme/widget: the GitHub App needs the Actions permission"


def _outside(cause: str = "infrastructure", *tests: dict[str, str]) -> StepResult:
    """Return a `fix_ci` session blocked on CI that failed outside the change, for `cause`."""
    outputs = {
        "status": "blocked",
        "summary": "CI failed outside the change",
        "blocker": "the package registry answered 503",
        "temporary_cause": {"cause": cause, "flaky_tests": list(tests)},
    }
    return StepResult(outcome=StepOutcome.NEEDS_HUMAN, summary="blocked", outputs=outputs, session_id="s-1")


def _fixes(fakes: FakeActivities) -> list:
    return [s for s in fakes.of(AGENT_STEP) if s.stage_id == "fix_ci"]


async def test_an_infrastructure_failure_re_runs_the_jobs_with_no_gate_and_the_run_goes_on() -> None:
    fakes = FakeActivities(ci_failures=1, fix_ci_script=[_outside()])
    result, _ = await run_standard(fakes, "run-ci-rerun-infra")

    assert result.outcome == RunOutcome.SUCCEEDED
    assert fakes.gates(RECORD_GATE_OPENED) == []
    assert len(_fixes(fakes)) == 1  # never resumed after a delay
    (rerun,) = fakes.of(RERUN_CI)
    assert (rerun.cause.cause, [j.job_id for j in rerun.jobs]) == ("infrastructure", [1])
    waits = fakes.of(WAIT_FOR_CI)
    assert [(w.pr.head_sha, w.rerun_jobs) for w in waits] == [(PR.head_sha, []), (PR.head_sha, [1])]
    assert len(fakes.of(OPEN_CHANGE_SET)) == 1  # not a fix: nothing pushed
    (recorded,) = [r for r in fakes.of(RECORD_STEP_OUTCOME) if r.step_id == RERUN_STEP]
    assert (recorded.outputs["cause"], recorded.outputs["ci_passed"]) == ("infrastructure", True)


async def test_a_flaky_test_is_filed_before_the_re_run_ends_and_its_result_added_to_the_idea() -> None:
    fakes = FakeActivities(ci_failures=1, fix_ci_script=[_outside("flaky_test", FLAKY)])
    result, _ = await run_standard(fakes, "run-ci-rerun-flaky")

    assert result.outcome == RunOutcome.SUCCEEDED
    names = [name for name, _ in fakes.calls]
    filed = names.index(FILE_FOLLOW_UPS)
    assert names.index(RERUN_CI) < filed < len(names) - names[::-1].index(WAIT_FOR_CI) - 1  # before the wait ends
    idea_filing, result_filing = fakes.of(FILE_FOLLOW_UPS)
    (idea,) = idea_filing.proposal.create
    assert idea.idea
    assert all(part in idea.body for part in (TEST, "tick late", "test (windows)", PR.url))
    (passed,) = result_filing.appends
    assert (passed.key, "passed" in passed.section) == (fakes.filed[0], True)


async def test_red_again_after_the_re_run_starts_one_fix_told_so_and_no_second_re_run_on_that_commit() -> None:
    fakes = FakeActivities(ci_failures=2, fix_ci_script=[_outside(), _outside()])
    result, _ = await run_standard(fakes, "run-ci-rerun-red-again")

    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert len(fakes.of(RERUN_CI)) == 1
    first, second = _fixes(fakes)
    assert "re-run already" not in first.context
    assert "re-run already" in second.context
    assert "E boom" in second.context  # the new attempt's logs
    (gate,) = fakes.gates(RECORD_GATE_OPENED)  # the second blocked fix asks a person, as any blocked session
    assert "registry answered 503" in gate.details["question"]


async def test_a_new_head_commit_may_be_re_run_once_more() -> None:
    fakes = FakeActivities(
        ci_failures=3, fix_ci_script=[_outside(), StepResult(outcome=StepOutcome.PASSED), _outside()]
    )
    result, _ = await run_standard(fakes, "run-ci-rerun-new-head")

    assert result.outcome == RunOutcome.SUCCEEDED
    assert [r.prs[0].head_sha for r in fakes.of(RERUN_CI)] == [PR.head_sha, "fix1"]
    assert fakes.gates(RECORD_GATE_OPENED) == []


@pytest.mark.parametrize(
    ("fakes_args", "said"),
    [
        ({"ci_job_id": None}, "GitHub Actions jobs only"),
        ({"rerun_refused": NOT_GRANTED}, "Actions permission"),
    ],
)
async def test_a_failure_fact_cannot_re_run_asks_a_person_saying_why(fakes_args: dict, said: str) -> None:
    fakes = FakeActivities(ci_failures=1, fix_ci_script=[_outside()], **fakes_args)
    result, _ = await run_standard(fakes, "run-ci-rerun-refused")

    assert result.outcome == RunOutcome.NEEDS_HUMAN  # the person rejected the gate
    assert len(_fixes(fakes)) == 1  # asked at once: no resume of the same red CI
    (gate,) = fakes.gates(RECORD_GATE_OPENED)
    assert said in gate.details["question"]
    assert len(fakes.of(WAIT_FOR_CI)) == 1
