"""Checkpoints: each writing step pushes what it committed at its end, whatever its outcome; a read-only one never."""

import pytest
from fact.core.activity_contract import (
    AGENT_STEP,
    CHECKPOINT,
    MERGE_CHANGE_SET,
    OPEN_CHANGE_SET,
    PUSH_BRANCH,
    RECORD_OUTPUT,
    RECORD_RUN_FINISHED,
    WRITE_HANDOFF,
)
from fact.core.enums import RunEndCause, RunOutcome, StepOutcome
from fact.core.git_inputs import CheckpointResult
from fact.core.run_end import RunEnd
from fact.core.types import RunResult
from lifecycle_workflows import WritesOnly
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import run_standard, workers
from standard_inputs import REPO, run_input
from standard_results import finished_end
from temporal_env import time_skipping_env

PUSHED = CheckpointResult(pushed={REPO: "ck1"}, recorded=True)


def _checkpointed_after(fakes: FakeActivities) -> list[str]:
    """Return the prompt of the session each checkpoint followed."""
    last, after = "", []
    for name, spec in fakes.calls:
        if name == AGENT_STEP:
            last = spec.prompt_name
        elif name == CHECKPOINT:
            after.append(last)
    return after


async def test_writing_steps_checkpoint_and_the_review_does_not() -> None:
    fakes = FakeActivities()
    result, _ = await run_standard(fakes, "run-checkpoints")

    assert result.outcome == RunOutcome.SUCCEEDED
    assert _checkpointed_after(fakes) == ["implement", "learn", "describe_change"]  # the last one's read-only
    # a step that passed commits what it left uncommitted too; `learn`'s path limit decides what it may push
    assert [(spec.wip, spec.read_only) for spec in fakes.of(CHECKPOINT)] == [
        ("wip: implement #1 passed with uncommitted work", False),
        ("", False),
        ("", True),
    ]
    review = next(s for s in fakes.of(AGENT_STEP) if s.prompt_name == "review")
    assert review.writes is False  # a head it moves is a warning on its step


async def test_a_checkpointed_head_is_the_run_s_own_for_the_foreign_head_guard() -> None:
    # the PR's head as GitHub reads it is the checkpoint's, which `push_branch` did not report
    fakes = FakeActivities(review_script=["approved"], read_head="ck1", checkpoints=[PUSHED])
    reviewed = run_input().model_copy(update={"auto_merge": False})

    result, _ = await run_standard(fakes, "run-checkpoint-guard", reviewed)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert fakes.of(MERGE_CHANGE_SET)


async def test_a_failed_step_checkpoints_before_the_run_ends() -> None:
    fakes = FakeActivities(implement_outcome=StepOutcome.FAILED_ERROR, checkpoints=[PUSHED])
    result, _ = await run_standard(fakes, "run-checkpoint-failed")

    assert result.outcome == RunOutcome.FAILED
    names = [n for n, _ in fakes.calls]
    assert names.index(CHECKPOINT) < names.index(RECORD_RUN_FINISHED)
    # it first commits what the session left uncommitted (attempt 2: a `failed_error` step is tried once more)
    (checkpoint,) = fakes.of(CHECKPOINT)
    assert checkpoint.wip == "wip: implement #2 ended failed_error, uncommitted work"


@pytest.mark.parametrize(
    ("name", "checkpoint", "outcome"),
    [
        ("foreign", CheckpointResult(recorded=True, foreign="acme/widget: it is at `theirs`"), RunOutcome.NEEDS_HUMAN),
        (
            "secret",
            CheckpointResult(recorded=True, secret="acme/widget: a.py, line 2: theirs"),  # noqa: S106 - where, not what
            RunOutcome.NEEDS_HUMAN,
        ),
        (
            "too-large",
            CheckpointResult(recorded=True, too_large="acme/widget: theirs.bin (120.00 MB)"),
            RunOutcome.FAILED,
        ),
        ("warning", CheckpointResult(recorded=True, warning="warning: the push failed"), RunOutcome.SUCCEEDED),
        ("refused", CheckpointResult(recorded=True, refused="commits touch core/app.py"), RunOutcome.SUCCEEDED),
        ("conflict", CheckpointResult(recorded=True, conflict="a merge stopped on a conflict"), RunOutcome.SUCCEEDED),
    ],
)
async def test_a_foreign_push_a_secret_or_a_too_large_file_ends_the_run_and_any_other_failure_does_not(
    name: str, checkpoint: CheckpointResult, outcome: RunOutcome
) -> None:
    fakes = FakeActivities(checkpoints=[checkpoint])
    result, _ = await run_standard(fakes, f"run-checkpoint-{name}")

    assert result.outcome == outcome
    if outcome != RunOutcome.SUCCEEDED:
        assert "theirs" in result.summary
        assert "theirs" in fakes.of(WRITE_HANDOFF)[-1].summary
        assert len(fakes.of(CHECKPOINT)) == 1
        assert finished_end(fakes) == RunEnd(stage="checkpoint", attempt=1, cause=RunEndCause.NOT_PASSED)
        assert fakes.of(OPEN_CHANGE_SET) == []


async def test_a_pr_push_refused_for_a_secret_ends_the_run_needing_a_person() -> None:
    fakes = FakeActivities(push_refused="refusing to push: commit abc, a.py, line 2: GitHub token (read)")
    result, _ = await run_standard(fakes, "run-push-secret")

    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert "a.py, line 2: GitHub token (read)" in result.summary
    assert finished_end(fakes) == RunEnd(stage="push", attempt=1, cause=RunEndCause.NOT_PASSED)  # so the UI shows it
    assert len(fakes.of(PUSH_BRANCH)) == 1  # never retried
    assert fakes.of(OPEN_CHANGE_SET) == []


async def test_a_checkpoint_records_no_output() -> None:
    fakes = FakeActivities(checkpoints=[PUSHED])
    env = await time_skipping_env()
    async with workers(env.client, fakes, WritesOnly):
        result = await env.client.execute_workflow(
            WritesOnly.run, run_input(), id="run-writes-only", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )

    assert (result.outcome, result.outputs) == (RunOutcome.NOTHING_TO_DO, [])
    assert len(fakes.of(CHECKPOINT)) == 1
    assert fakes.of(RECORD_OUTPUT) == []
