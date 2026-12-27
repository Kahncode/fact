"""`Standard` notifies a person: once per gate it waits at, when its PRs are ready, and when it ends badly."""

import pytest
from fact.core.activity_contract import NOTIFY, PREPARE_WORKSPACE
from fact.core.activity_inputs import NotifyInput
from fact.core.enums import NotificationType, RunOutcome, StartedBy, StepOutcome
from fact.core.gates import GateDecision
from fact.core.types import StepResult
from standard_fakes import FakeActivities
from standard_harness import finished, run_standard
from standard_inputs import PR, RUN_URL, run_input
from standard_question_fakes import blocked
from temporalio.client import WorkflowFailureError

APPROVE = GateDecision.APPROVE


def _sent(fakes: FakeActivities) -> list[tuple[NotificationType, str]]:
    return [(n.notification_type, n.dedupe_key) for n in fakes.of(NOTIFY)]


async def test_a_change_set_fact_cannot_merge_notifies_its_prs_are_ready_then_merged() -> None:
    fakes = FakeActivities(merges=False)
    await run_standard(fakes, "run-notify-green")
    ready, ended = fakes.of(NOTIFY)
    assert (ready.notification_type, ready.dedupe_key, ready.link) == (
        NotificationType.PRS_READY,
        "run-1:prs_ready",
        PR.url,
    )
    assert (ended.notification_type, ended.link, ended.severity) == (
        NotificationType.RUN_FINISHED,
        PR.url,
        None,
    )  # its default


async def test_a_scheduler_run_whose_change_set_merged_does_not_notify_its_end() -> None:
    fakes = FakeActivities(merges=False)
    scheduled = run_input().model_copy(update={"started_by": StartedBy.SCHEDULER})
    await run_standard(fakes, "run-notify-scheduled", scheduled)
    assert _sent(fakes) == [(NotificationType.PRS_READY, "run-1:prs_ready")]


async def test_each_gate_notifies_once_then_the_end() -> None:
    fakes = FakeActivities(implement_script=[blocked("v1 or v2?"), blocked("Color?")], gate_decisions=[APPROVE])
    result, _ = await run_standard(fakes, "run-notify-gates")

    assert result.outcome == RunOutcome.NEEDS_HUMAN  # the second gate is rejected
    assert _sent(fakes) == [
        (NotificationType.GATE_WAITING, "run-1:gate:needs_human-1"),
        (NotificationType.GATE_WAITING, "run-1:gate:needs_human-2"),
        (NotificationType.TASK_HELD, "run-1:held"),  # needs_human holds the task
        (NotificationType.RUN_FAILED, "run-1:run_failed"),
    ]
    gate: NotifyInput = fakes.of(NOTIFY)[0]
    assert gate.link == RUN_URL
    assert gate.body == "implement asks: v1 or v2?"  # the summary alone: the Inbox card says how to answer
    ended: NotifyInput = fakes.of(NOTIFY)[-1]
    assert ended.link == RUN_URL  # no PR to point at


async def test_blocked_agent_notifies_the_run_failed_and_its_task_held() -> None:
    blocked = StepResult(outcome=StepOutcome.NEEDS_HUMAN, summary="needs a key")
    fakes = FakeActivities(implement_script=[blocked])
    await run_standard(fakes, "run-notify-blocked")
    assert _sent(fakes) == [
        (NotificationType.TASK_HELD, "run-1:held"),
        (NotificationType.RUN_FAILED, "run-1:run_failed"),
    ]
    held: NotifyInput = fakes.of(NOTIFY)[0]
    assert held.held_reason == "the run needs you"
    assert "Reschedule" in held.body  # how to release it


async def test_failed_run_notifies_before_failing() -> None:
    fakes = FakeActivities(broken=PREPARE_WORKSPACE)
    with pytest.raises(WorkflowFailureError):
        await run_standard(fakes, "run-notify-broken")
    assert finished(fakes) == RunOutcome.FAILED
    (failed,) = fakes.of(NOTIFY)
    assert failed.notification_type == NotificationType.RUN_FAILED
    assert "prepare_workspace is broken" in failed.body
