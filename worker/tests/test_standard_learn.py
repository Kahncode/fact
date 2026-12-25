"""
The `learn` stage of `Standard`: it runs after review and updates only the docs.

The PR text comes from `implement`, and from an `address` that answers a new title; never from `learn`. Once CI is green the change is
described again (`test_standard_redescribe.py`).
"""

import pytest
from fact.core.activity_contract import BRANCH_HEADS, CHECKPOINT, DESCRIBE_CHANGE_SET, RECORD_STEP_OUTCOME
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.git_inputs import CheckpointResult
from fact.core.types import StepResult
from standard_fakes import FakeActivities
from standard_harness import agent_sessions, finished, run_standard
from standard_inputs import HIGH, LEARNED, MET, REPO
from temporalio.exceptions import ApplicationError

IMPLEMENT_TITLE = "feat(widget): add the widget"  # what the fake implement session answers
NEEDS_CHANGES = StepResult(
    outcome=StepOutcome.PASSED,
    summary="reviewed",
    outputs={"status": "done", "summary": "reviewed", "criteria": [MET], "findings": [HIGH]},
)
LEARN_PATHS = ["docs/**", "**/*.md"]


@pytest.mark.parametrize(
    "learn",
    [
        StepResult(outcome=StepOutcome.PASSED, summary="", outputs=LEARNED),  # its title and summary are ignored
        StepResult(outcome=StepOutcome.PASSED, summary="", outputs={"status": "done"}),
        StepResult(outcome=StepOutcome.NEEDS_HUMAN, summary="blocked", outputs={**LEARNED, "status": "blocked"}),
        StepResult(outcome=StepOutcome.FAILED_ERROR, summary="the agent ended without a structured answer"),
        ApplicationError("harness missing", non_retryable=True),  # the activity itself fails
    ],
)
async def test_learn_never_changes_the_pr_text(learn: StepResult | Exception) -> None:
    fakes = FakeActivities(learn=learn)
    result, _ = await run_standard(fakes, "run-learn-text")

    assert result.outcome == RunOutcome.SUCCEEDED  # a learn session that does not pass costs only the docs
    assert finished(fakes) == RunOutcome.SUCCEEDED
    pr_spec = fakes.of(DESCRIBE_CHANGE_SET)[0]  # what the PR opens with
    assert (pr_spec.title, pr_spec.summary) == (IMPLEMENT_TITLE, "implement done")


async def test_an_address_answering_a_title_replaces_the_pr_text() -> None:
    outputs = {"summary": "Adds the widget, now behind a flag.", "title": "feat(widget): add the widget behind a flag"}
    fakes = FakeActivities(review=NEEDS_CHANGES, address_outputs=outputs)
    await run_standard(fakes, "run-address-text")

    pr_spec = fakes.of(DESCRIBE_CHANGE_SET)[0]  # what the PR opens with
    assert (pr_spec.title, pr_spec.summary) == (outputs["title"], outputs["summary"])


async def test_fix_sessions_and_an_address_without_a_title_keep_the_implement_text() -> None:
    fakes = FakeActivities(test_failures=1, review=NEEDS_CHANGES)  # address answers a summary, no title
    await run_standard(fakes, "run-learn-fallback-after-fixes")

    assert [p for _, _, p in agent_sessions(fakes)] == [
        "implement",
        "fix_checks",
        "review",
        "address_review",
        "learn",
        "describe_change",
        "classify",
    ]
    pr_spec = fakes.of(DESCRIBE_CHANGE_SET)[0]  # what the PR opens with
    assert (pr_spec.title, pr_spec.summary) == (IMPLEMENT_TITLE, "implement done")


async def test_learn_checkpoints_limited_to_the_docs_from_its_start() -> None:
    fakes = FakeActivities()
    result, _ = await run_standard(fakes, "run-learn-paths")

    assert result.outcome == RunOutcome.SUCCEEDED
    implement_ck, learn_ck = [c for c in fakes.of(CHECKPOINT) if not c.read_only]
    assert (implement_ck.allowed_paths, implement_ck.since) == ([], {})  # only `learn` is limited
    assert (learn_ck.allowed_paths, learn_ck.since) == (LEARN_PATHS, {REPO: "start"})
    # each writing step's start, read once: `learn`'s limit reads them for both uses; then the read-only description's
    assert [s.handle.run_id for s in fakes.of(BRANCH_HEADS)] == ["run-1"] * 3
    # each end checkpoint records what its own step changed since that start
    assert [(c.changes.stage_id, c.changes.since) for c in (implement_ck, learn_ck) if c.changes] == [
        ("implement", {REPO: "start"}),
        ("learn", {REPO: "start"}),
    ]
    assert not fakes.of(RECORD_STEP_OUTCOME)


async def test_a_learn_touching_another_path_fails_and_the_run_goes_on() -> None:
    outside = {REPO: ["src/widget.py"]}
    refused = CheckpointResult(recorded=True, refused="outside the allowed paths, nothing was pushed", outside=outside)
    learn = StepResult(outcome=StepOutcome.PASSED, summary="docs", outputs={**LEARNED, "step_id": "step-learn"})
    fakes = FakeActivities(learn=learn, checkpoints=[CheckpointResult(), refused])
    result, _ = await run_standard(fakes, "run-learn-outside")

    assert result.outcome == RunOutcome.SUCCEEDED  # `learn` is not required
    (corrected,) = fakes.of(RECORD_STEP_OUTCOME)
    assert (corrected.step_id, corrected.outcome) == ("step-learn", StepOutcome.FAILED_ERROR)
    assert corrected.outputs["outside_paths"] == outside
    assert "step_id" not in corrected.outputs
    pr_spec = fakes.of(DESCRIBE_CHANGE_SET)[0]  # what the PR opens with
    assert (pr_spec.title, pr_spec.summary) == (IMPLEMENT_TITLE, "implement done")


async def test_a_failed_learn_commits_none_of_its_uncommitted_work() -> None:
    fakes = FakeActivities(learn=StepResult(outcome=StepOutcome.FAILED_ERROR, summary="limit reached"))
    await run_standard(fakes, "run-learn-failed")

    implement_ck, learn_ck = [c for c in fakes.of(CHECKPOINT) if not c.read_only]
    assert implement_ck.wip == "wip: implement #1 passed with uncommitted work"
    assert learn_ck.wip == ""  # its path limit decides what it may push, as before


async def test_task_title_is_the_last_fallback() -> None:
    implement = StepResult(outcome=StepOutcome.PASSED, summary="implemented", outputs={"status": "done"})
    fakes = FakeActivities(implement_script=[implement])
    await run_standard(fakes, "run-learn-task-title")

    pr_spec = fakes.of(DESCRIBE_CHANGE_SET)[0]  # what the PR opens with
    assert (pr_spec.title, pr_spec.summary) == ("feat: Add a widget", "implemented")


async def test_implement_assumptions_reach_the_pr() -> None:
    outputs = {"title": IMPLEMENT_TITLE, "spec_ambiguous": True, "assumptions": ["Retries default to 3."]}
    implement = StepResult(outcome=StepOutcome.PASSED, summary="implemented", outputs=outputs)
    fakes = FakeActivities(implement_script=[implement])
    await run_standard(fakes, "run-assumptions")

    pr_spec = fakes.of(DESCRIBE_CHANGE_SET)[0]  # what the PR opens with
    assert (pr_spec.assumptions, pr_spec.spec_ambiguous) == (["Retries default to 3."], True)
