"""Stopping a `Standard` run: it ends `stopped` with a handoff note and no workspace; every other end leaves one too."""

import asyncio
from dataclasses import dataclass, field

from fact.core.activity_contract import (
    AGENT_STEP,
    CHECKPOINT,
    OPEN_CHANGE_SET,
    RECORD_RUN_FINISHED,
    REPORT_STATUS,
    SAVE_SESSION,
    TEARDOWN_WORKSPACE,
    WAIT_FOR_REVIEW,
    WRITE_HANDOFF,
)
from fact.core.activity_inputs import HandoffInput
from fact.core.enums import NotificationType, RunOutcome, StepOutcome
from fact.core.git_inputs import CheckpointResult
from fact.core.plan_subjects import WAITS_STOP
from fact.core.review_inputs import ReviewEvent, WaitForReviewInput
from fact.core.step_inputs import AgentStepInput
from fact.core.types import RunResult, StepResult, WorkspaceHandle
from fact.sdk.review_wait import REVIEW_STAGE
from fact.worker.loader import sandbox_runner
from gate_harness import POLL_S, WAIT_S, open_gate, until_status
from standard_fakes import FakeActivities
from standard_harness import STANDARD, finished, run_standard, started_standard
from standard_inputs import PR, REPO, run_input
from standard_question_fakes import blocked
from temporalio import activity
from temporalio.client import WorkflowHandle, WorkflowHistory
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import ApplicationError
from temporalio.worker import Replayer

LAST_RUN = "run-0"  # the run whose handoff note the next one reads


@dataclass
class ReviewWaits(FakeActivities):
    """Nobody reviews the PR: `wait_for_review` heartbeats until it is canceled."""

    waiting: asyncio.Event = field(default_factory=asyncio.Event)  # set once the wait runs, after its teardown

    @activity.defn(name=WAIT_FOR_REVIEW)
    async def wait_for_review(self, spec: WaitForReviewInput) -> list[ReviewEvent]:
        self._call(WAIT_FOR_REVIEW, spec)
        self.waiting.set()
        while True:
            activity.heartbeat()
            await asyncio.sleep(POLL_S)


class AgentWorks(FakeActivities):
    """The implement session runs until it is canceled, then records that it stopped."""

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        self._call(AGENT_STEP, spec)
        try:
            while True:
                activity.heartbeat()
                await asyncio.sleep(POLL_S)
        finally:
            self.calls.append(("session_stopped", spec.stage_id))


@dataclass
class SlowTeardown(FakeActivities):
    """The first teardown, a long wait's, runs until it is canceled."""

    tearing_down: asyncio.Event = field(default_factory=asyncio.Event)

    @activity.defn(name=TEARDOWN_WORKSPACE)
    async def teardown_workspace(self, handle: WorkspaceHandle) -> None:
        self._call(TEARDOWN_WORKSPACE, handle)
        first = not self.tearing_down.is_set()
        self.tearing_down.set()
        while first:
            activity.heartbeat()
            await asyncio.sleep(POLL_S)


async def _at_stage(handle: WorkflowHandle, stage: str) -> None:
    await until_status(handle, lambda s: s.stage == stage)


def _before(fakes: FakeActivities, *names: str) -> bool:
    seen = [n for n, _ in fakes.calls]  # True when each call ran, in the order given
    return all(n in seen for n in names) and [seen.index(n) for n in names] == sorted(seen.index(n) for n in names)


async def test_stop_at_a_gate_leaves_a_handoff_naming_the_commits_pushed_before_the_wait_tore_the_workspace_down() -> (
    None
):
    fakes = FakeActivities(implement_script=[blocked("v1 or v2?")], gate_decisions=None)
    fakes.checkpoints = [CheckpointResult(pushed={REPO: "c1"}, recorded=True)]  # the wait's: the session's commit
    async with started_standard(fakes, "run-stop-gate") as (_, handle):
        await open_gate(handle)
        await handle.cancel(reason="restart on the new prompts")
        result: RunResult = await handle.result()

    assert (result.outcome, result.summary, result.prs) == (
        RunOutcome.STOPPED,
        "stopped: restart on the new prompts",
        [],
    )
    assert finished(fakes) == RunOutcome.STOPPED
    assert _before(fakes, CHECKPOINT, SAVE_SESSION, TEARDOWN_WORKSPACE, WRITE_HANDOFF)  # the wait held no workspace
    assert len(fakes.of(TEARDOWN_WORKSPACE)) == 1  # the stop has none to tear down
    (note,) = fakes.of(WRITE_HANDOFF)
    assert note.pushed == {REPO: "c1"}
    assert (note.run_id, note.outcome, note.summary, note.stage_id, note.attempt) == (
        "run-1",
        RunOutcome.STOPPED,
        "restart on the new prompts",
        "needs_human",
        1,
    )
    assert [(s.stage_id, s.outcome) for s in note.steps] == [("implement", StepOutcome.NEEDS_HUMAN)]
    assert note.steps[0].summary == "which API?"
    assert fakes.of(OPEN_CHANGE_SET) == []
    notified = [n.notification_type for n in fakes.of("notify") if n.notification_type != NotificationType.GATE_WAITING]
    assert notified == []  # whoever stopped it knows, that it holds the task too
    reports = [(r.event, r.detail) for r in fakes.of(REPORT_STATUS)]
    assert reports[-1] == ("stopped", "restart on the new prompts")  # the task is held, said why
    assert [e for e, _ in reports].count("gate_opened") == 1  # the gate was never answered


async def test_a_run_a_plans_commit_ends_at_its_gate_tells_its_task_nothing_and_notifies_no_one() -> None:
    fakes = FakeActivities(implement_script=[blocked("v1 or v2?")], gate_decisions=None)
    async with started_standard(fakes, "run-stop-plan") as (_, handle):
        await open_gate(handle)
        await handle.cancel(reason=WAITS_STOP)
        result: RunResult = await handle.result()

    assert result.outcome == RunOutcome.STOPPED
    assert "stopped" not in [r.event for r in fakes.of(REPORT_STATUS)]  # it would hold the task the plan released
    assert {n.notification_type for n in fakes.of("notify")} == {NotificationType.GATE_WAITING}


async def test_a_stop_that_interrupts_a_best_effort_activity_before_a_wait_is_not_lost() -> None:
    fakes = SlowTeardown(implement_script=[blocked("v1 or v2?")], gate_decisions=None)
    async with started_standard(fakes, "run-stop-entering-wait") as (_, handle):
        async with asyncio.timeout(WAIT_S):
            await fakes.tearing_down.wait()
        await handle.cancel(reason="restart")
        result: RunResult = await handle.result()  # taken for a failed teardown, the run would wait at its gate

    assert result.outcome == RunOutcome.STOPPED
    assert finished(fakes) == RunOutcome.STOPPED


async def test_stop_in_review_keeps_the_pr_for_the_next_run() -> None:
    fakes = ReviewWaits(merges=False)
    async with started_standard(fakes, "run-stop-review") as (_, handle):
        await _at_stage(handle, REVIEW_STAGE)
        # the stage shows before the wait tears the workspace down: stop once the wait itself runs, as a person would
        async with asyncio.timeout(WAIT_S):
            await fakes.waiting.wait()
        await handle.cancel(reason="")
        result: RunResult = await handle.result()
        history = await handle.fetch_history()

    assert (result.outcome, result.summary, result.prs) == (RunOutcome.STOPPED, "stopped", [PR])
    (note,) = fakes.of(WRITE_HANDOFF)
    assert (note.stage_id, note.prs, note.summary) == (REVIEW_STAGE, [PR], "")
    assert [s.stage_id for s in note.steps] == ["implement", "review", "learn", "describe_change", "classify"]
    # the review wait tore the workspace down
    assert _before(fakes, TEARDOWN_WORKSPACE, WRITE_HANDOFF)
    assert len(fakes.of(TEARDOWN_WORKSPACE)) == 1

    replayed = WorkflowHistory.from_json("run-stop-review", history.to_json())
    replayer = Replayer(workflows=[STANDARD], data_converter=pydantic_data_converter, workflow_runner=sandbox_runner())
    await replayer.replay_workflow(replayed)


async def test_restart_hands_the_note_to_every_agent_session() -> None:
    fakes = FakeActivities()
    result, _ = await run_standard(fakes, "run-restart", run_input().model_copy(update={"handoff_run_id": LAST_RUN}))

    assert result.outcome == RunOutcome.SUCCEEDED
    sessions = fakes.of(AGENT_STEP)
    assert [s.prompt_name for s in sessions] == ["implement", "review", "learn", "describe_change", "classify"]
    assert {s.handoff_run_id for s in sessions} == {LAST_RUN}
    (note,) = fakes.of(WRITE_HANDOFF)  # and leaves its own
    assert (note.outcome, note.summary) == (RunOutcome.SUCCEEDED, result.summary)
    assert _before(fakes, WRITE_HANDOFF, RECORD_RUN_FINISHED)  # a run shown finished already has its note


async def test_a_run_held_for_a_person_leaves_a_note_naming_its_end() -> None:
    fakes = FakeActivities(implement_outcome=StepOutcome.NEEDS_HUMAN)
    result, _ = await run_standard(fakes, "run-held-handoff")
    assert {s.handoff_run_id for s in fakes.of(AGENT_STEP)} == {None}
    assert result.outcome == RunOutcome.NEEDS_HUMAN
    (note,) = fakes.of(WRITE_HANDOFF)
    assert (note.outcome, note.summary, note.stage_id) == (RunOutcome.NEEDS_HUMAN, result.summary, "implement")
    assert [s.stage_id for s in note.steps] == ["implement"]


class HandoffRefused(FakeActivities):
    """The API refuses the note."""

    @activity.defn(name=WRITE_HANDOFF)
    async def write_handoff(self, spec: HandoffInput) -> None:
        self._call(WRITE_HANDOFF, spec)
        msg = "the API refused"
        raise ApplicationError(msg, non_retryable=True)


async def test_a_note_that_fails_to_write_leaves_the_end_unchanged() -> None:
    fakes = HandoffRefused()
    result, _ = await run_standard(fakes, "run-handoff-refused")
    assert result.outcome == RunOutcome.SUCCEEDED
    assert finished(fakes) == RunOutcome.SUCCEEDED
    assert len(fakes.of(WRITE_HANDOFF)) == 1


async def test_stop_during_a_session_checkpoints_then_hands_off_then_tears_down() -> None:
    wip = CheckpointResult(pushed={REPO: "ck1"}, recorded=True, wip={REPO: "ck1"})
    fakes = AgentWorks(checkpoints=[wip])
    async with started_standard(fakes, "run-stop-agent") as (_, handle):
        await _at_stage(handle, "implement")
        await handle.cancel(reason="wrong approach")
        result: RunResult = await handle.result()

    assert (result.outcome, result.summary) == (RunOutcome.STOPPED, "stopped: wrong approach")
    # the interrupted step's commits are pushed first; nothing writes once torn down
    assert _before(fakes, "session_stopped", CHECKPOINT, WRITE_HANDOFF, TEARDOWN_WORKSPACE)
    (checkpoint,) = fakes.of(CHECKPOINT)
    assert checkpoint.wip == "wip: implement #1 ended stopped, uncommitted work"  # its uncommitted work too
    (note,) = fakes.of(WRITE_HANDOFF)
    assert (note.stage_id, note.attempt, note.steps, note.pushed) == ("implement", 1, [], {REPO: "ck1"})
    assert note.wip == {REPO: "ck1"}  # named as unfinished work for the next run
