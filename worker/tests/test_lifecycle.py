"""The lifecycle the framework runs around a workflow's `steps()`: its end, outcome, notifications and gate ids."""

import pytest
from fact.core.activity_contract import (
    NOTIFY,
    PREPARE_WORKSPACE,
    RECORD_GATE_OPENED,
    RECORD_OUTPUT,
    RECORD_RUN_FINISHED,
    REPORT_STATUS,
    TEARDOWN_WORKSPACE,
    WRITE_HANDOFF,
)
from fact.core.enums import NotificationType, RunOutcome
from fact.core.types import RunInput, RunResult
from lifecycle_workflows import AsksThenFails, ChatFails, Idle, LeavesPrOpen, OpensThenFails, TwoGates
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import finished, workers
from standard_inputs import PR, run_input
from temporal_env import time_skipping_env
from temporalio.client import WorkflowFailureError
from temporalio.exceptions import ApplicationError


async def _run(fakes: FakeActivities, workflow_cls: type, workflow_id: str, run: RunInput | None = None) -> RunResult:
    env = await time_skipping_env()
    async with workers(env.client, fakes, workflow_cls):
        fakes.client = env.client
        return await env.client.execute_workflow(
            workflow_cls.run, run or run_input(), id=workflow_id, task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )


async def test_a_temporal_failure_in_steps_ends_the_run_failed_with_its_bookkeeping() -> None:
    fakes = FakeActivities(ci_failures=1, implement_script=[ApplicationError("the harness broke", non_retryable=True)])

    with pytest.raises(WorkflowFailureError):
        await _run(fakes, OpensThenFails, "run-fails")

    assert finished(fakes) == RunOutcome.FAILED
    (ended,) = fakes.of(NOTIFY)
    title = f"{run_input().task.title}: the run failed"
    assert (ended.notification_type, ended.title) == (NotificationType.RUN_FAILED, title)
    assert "the harness broke" in ended.body
    names = [n for n, _ in fakes.calls]
    assert names.index(RECORD_RUN_FINISHED) < names.index(NOTIFY)
    assert fakes.of(TEARDOWN_WORKSPACE) == []  # failed: the workspace stays for a person
    assert [r.event for r in fakes.of(REPORT_STATUS)] == ["run_started", "prs_opened"]  # the scheduler retries it
    (note,) = fakes.of(WRITE_HANDOFF)  # for the retry, before the end is recorded
    assert (note.outcome, note.prs) == (RunOutcome.FAILED, [PR])
    assert "the harness broke" in note.summary
    assert names.index(WRITE_HANDOFF) < names.index(RECORD_RUN_FINISHED)


async def test_a_run_that_fails_with_a_gate_open_keeps_its_question_and_says_where_to_answer() -> None:
    broke = ApplicationError("the harness broke", non_retryable=True)
    fakes = FakeActivities(implement_script=[broke], gate_decisions=None)

    with pytest.raises(WorkflowFailureError):
        await _run(fakes, AsksThenFails, "run-asks-then-fails")

    assert finished(fakes) == RunOutcome.FAILED
    assert [n.notification_type for n in fakes.of(NOTIFY)] == [NotificationType.GATE_WAITING]  # no `run_failed`
    assert [r.event for r in fakes.of(REPORT_STATUS)] == ["run_started", "gate_opened", "failed_asking"]
    names = [n for n, _ in fakes.calls]
    last_report = len(names) - 1 - names[::-1].index(REPORT_STATUS)
    assert last_report < names.index(RECORD_RUN_FINISHED)  # the task is held before the end frees it


async def test_a_failed_chat_tears_its_session_folder_down() -> None:
    fakes = FakeActivities(implement_script=[ApplicationError("the harness broke", non_retryable=True)])

    with pytest.raises(WorkflowFailureError):
        await _run(fakes, ChatFails, "run-chat-fails")

    assert finished(fakes) == RunOutcome.FAILED
    (prepared,) = fakes.of(PREPARE_WORKSPACE)
    assert (prepared.light, prepared.chat) == (True, True)
    assert len(fakes.of(TEARDOWN_WORKSPACE)) == 1  # nothing of a chat stays on disk, whatever its end
    assert [n.notification_type for n in fakes.of(NOTIFY)] == [NotificationType.RUN_FAILED]


async def test_a_run_that_produced_nothing_ends_nothing_to_do_and_tells_no_one() -> None:
    fakes = FakeActivities()

    result = await _run(fakes, Idle, "run-idle")

    assert (result.outcome, result.outputs) == (RunOutcome.NOTHING_TO_DO, [])
    assert finished(fakes) == RunOutcome.NOTHING_TO_DO
    assert fakes.of(RECORD_OUTPUT) == []
    assert [r.event for r in fakes.of(REPORT_STATUS)] == ["run_started", "nothing_to_do"]
    assert [n.outcome for n in fakes.of(WRITE_HANDOFF)] == [RunOutcome.NOTHING_TO_DO]
    assert fakes.of(NOTIFY) == []  # a good end is its workflow's to tell, and the task closes, held by nothing


async def test_a_run_that_ends_with_its_pr_open_holds_its_task() -> None:
    """An editing session's open PR holds nothing (`test_results_workflow`); any other does."""
    fakes = FakeActivities()

    result = await _run(fakes, LeavesPrOpen, "run-leaves-pr-open")

    assert result.outcome == RunOutcome.SUCCEEDED
    assert [r.event for r in fakes.of(REPORT_STATUS)] == ["run_started", "pr_opened"]
    assert [n.notification_type for n in fakes.of(NOTIFY)] == [NotificationType.TASK_HELD, NotificationType.PRS_READY]


async def test_two_gates_at_the_same_stage_get_their_own_ids() -> None:
    fakes = FakeActivities()  # each gate is answered (rejected) as it opens

    await _run(fakes, TwoGates, "run-two-gates")

    opened = fakes.of(RECORD_GATE_OPENED)
    assert [(g.gate_id, g.stage_id, g.attempt) for g in opened] == [
        ("approve-1", "approve", 1),
        ("approve-2", "approve", 2),
    ]
    asked = [r.detail for r in fakes.of(REPORT_STATUS) if r.event == "gate_opened"]
    assert asked == [  # the task's comment names the buttons the Inbox shows
        "first (choose **Approve** or **Decline** in fact's inbox)",
        "second (choose **Deploy** or **Not now** in fact's inbox)",
    ]
