"""
fact's stock `plan` workflow (`.fact/workflows/plan.py`): a light workspace, work-branch checkpoints, one Commit plan.

The proposal is stored after every turn and edit; nothing lands or reaches the tracker before the commit, which lands
the spec first, through a PR from the work branch checked from GitHub's list of its files, waited on and squash-merged,
then writes the tasks, and is retried by committing again after a failure.
"""

import asyncio
import importlib
from datetime import UTC, datetime, timedelta

import pytest
from fact.core.activity_contract import (
    AGENT_STEP,
    APPLY_PROPOSAL,
    CHECKPOINT,
    LAND_PLAN,
    MERGE_PLAN_PR,
    NOTIFY,
    OPEN_PLAN_PR,
    PREPARE_WORKSPACE,
    PUSH_BRANCH,
    RECORD_MESSAGE,
    RECORD_OUTPUT,
    REPORT_STATUS,
    RESTORE_SESSION,
    SAVE_SESSION,
    SHELL_STEP,
    TEARDOWN_WORKSPACE,
    WAIT_FOR_CI,
    WRITE_HANDOFF,
)
from fact.core.activity_inputs import HandoffInput
from fact.core.artifacts import session_key
from fact.core.change_set_inputs import CIPoll, WaitForCIInput
from fact.core.conversation import AuthorType, RecordMessageInput, RunInstruction
from fact.core.enums import NotificationType, OutputType, RunOutcome, StepOutcome
from fact.core.gates import SEND_MESSAGE, SessionAction, SessionActionType, SessionState, SessionStatus
from fact.core.git_inputs import CheckpointInput, CheckpointResult
from fact.core.plan_inputs import (
    LandPlanInput,
    LandPlanResult,
    MergePlanPRInput,
    MergePlanPRResult,
    OpenPlanPRInput,
    OpenPlanPRResult,
)
from fact.core.proposal import ApplyProposalInput, ApplyResult
from fact.core.step_inputs import AgentStepInput
from fact.core.types import PRRef, RunInput, RunResult, SavedSession, StepResult
from gate_harness import until_status
from standard_env import WORKFLOW_QUEUE, load_standard
from standard_harness import FakeActivities, workers
from standard_inputs import BRANCH, REPO, issue_run_input, run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity
from temporalio.api.enums.v1 import EventType
from temporalio.client import WorkflowHandle, WorkflowUpdateFailedError
from temporalio.exceptions import ApplicationError

load_standard()  # puts `.fact/workflows/` on the path, so the sandbox can import `plan` again
Plan = importlib.import_module("plan").Plan

PROPOSAL = {"create": [{"ref": "api", "title": "feat(api): the widget route", "ready": True}]}
EDITED = {"create": [{"ref": "api", "title": "feat(api): the widget route, edited", "ready": True}]}
OUTSIDE = "the plan changes files outside the planning paths (docs/**), nothing was merged: acme/widget: core/app.py"
PUSHED = LandPlanResult(pushed={REPO: "work1"}, branches={REPO: BRANCH})
PR = PRRef(repo=REPO, number=8, url=f"https://github.com/{REPO}/pull/8", head_sha="work1")


class Planner:
    """The fake harness's turns, the conversation, the landing, its PR and the task source, in the order they ran."""

    def __init__(
        self,
        turns: list[dict],
        lands: list[LandPlanResult],
        apply_failures: int = 0,
        opens: list[OpenPlanPRResult] | None = None,
    ) -> None:
        self.answers, self.lands, self.apply_failures, self.opens = turns, lands, apply_failures, opens or []
        self.turns: list[AgentStepInput] = []
        self.messages: list[RecordMessageInput] = []
        self.order: list[str] = []
        self.landed: list[LandPlanInput] = []
        self.opened: list[OpenPlanPRInput] = []
        self.merged: list[MergePlanPRInput] = []
        self.applied: list[ApplyProposalInput] = []

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        answer = dict(self.answers[len(self.turns)])
        reply = answer.pop("reply", "")  # the final text, never a field of the answer
        outputs = {"status": "done", "summary": "turn", **answer}
        self.turns.append(spec)
        return StepResult(
            outcome=StepOutcome.PASSED, summary="turn", outputs=outputs, session_id="s-1", final_message=reply
        )

    @activity.defn(name=RECORD_MESSAGE)
    async def record_message(self, spec: RecordMessageInput) -> None:
        self.messages.append(spec)

    @activity.defn(name=LAND_PLAN)
    async def land_plan(self, spec: LandPlanInput) -> LandPlanResult:
        self.order.append("land")
        self.landed.append(spec)
        return self.lands.pop(0) if self.lands else PUSHED

    @activity.defn(name=OPEN_PLAN_PR)
    async def open_plan_pr(self, spec: OpenPlanPRInput) -> OpenPlanPRResult:
        self.order.append("open_pr")
        self.opened.append(spec)
        return self.opens.pop(0) if self.opens else OpenPlanPRResult(pr=PR)

    @activity.defn(name=WAIT_FOR_CI)
    async def wait_for_ci(self, spec: WaitForCIInput) -> CIPoll:
        self.order.append(spec.stage_id)
        return CIPoll(result=StepResult(outcome=StepOutcome.PASSED, summary="no CI checks"), done=True)

    @activity.defn(name=MERGE_PLAN_PR)
    async def merge_plan_pr(self, spec: MergePlanPRInput) -> MergePlanPRResult:
        self.order.append("merge")
        self.merged.append(spec)
        return MergePlanPRResult(merged="squashed1")

    def real(self) -> list:
        return [
            self.agent_step,
            self.record_message,
            self.land_plan,
            self.open_plan_pr,
            self.wait_for_ci,
            self.merge_plan_pr,
            self.apply_proposal,
        ]

    @activity.defn(name=APPLY_PROPOSAL)
    async def apply_proposal(self, spec: ApplyProposalInput) -> ApplyResult:
        self.order.append("apply")
        self.applied.append(spec)
        if self.apply_failures:
            self.apply_failures -= 1
            msg = "GitHub is down"
            raise ApplicationError(msg, non_retryable=True)
        return ApplyResult(created={"api": "gh:acme/widget#9"})


async def _waiting(handle: WorkflowHandle, turns: int) -> SessionStatus:
    def ready(status: object) -> bool:
        session = getattr(status, "session", None)
        return session is not None and session.state == SessionState.WAITING and session.turns == turns

    status = await until_status(handle, ready, idle=True, timer=True)  # the idle window's timer runs
    assert status.session is not None
    return status.session


async def _act(handle: WorkflowHandle, action: SessionActionType, text: str = "", output: dict | None = None) -> None:
    await handle.execute_update(SEND_MESSAGE, SessionAction(action=action, text=text, author="Ada", output=output))


def _proposals(fakes: FakeActivities) -> list[dict]:
    return [o.output.data for o in fakes.of(RECORD_OUTPUT) if o.output.output_type == OutputType.PROPOSAL]


async def _start(env: object, run: RunInput, run_id: str) -> WorkflowHandle:
    return await env.client.start_workflow(  # type: ignore[attr-defined]
        Plan.run, run, id=run_id, task_queue=WORKFLOW_QUEUE, result_type=RunResult
    )


def _assert_replies_are_final_texts(planner: Planner, turns: list[dict]) -> None:
    """Each turn's recorded reply is its final text; `output` and `plan_complete` came from the structured answer."""
    replies = [m.body for m in planner.messages if m.author_type == AuthorType.AGENT]
    assert replies == [t["reply"] for t in turns]
    schema = planner.turns[0].output_schema or {}
    assert "reply" not in schema["properties"]
    assert "reply" not in schema.get("required", [])


async def test_plan_stores_its_proposal_and_writes_nothing_before_a_commit_that_lands_then_writes_the_tasks() -> None:
    turns = [
        {"reply": "Round 1: 1.1 Which storage? Recommended: Postgres.", "plan_complete": False},
        {"reply": "Proposed.", "output": PROPOSAL, "plan_complete": True},
        {"reply": "Still complete?", "plan_complete": False},
        {"reply": "Complete.", "plan_complete": True},
    ]
    planner, fakes = (
        Planner(
            turns,
            [PUSHED, PUSHED, LandPlanResult()],  # the third commit: the spec merged already, nothing to push
            1,
            [OpenPlanPRResult(pr=PR, outside=["core/app.py"], problem=OUTSIDE)],
        ),
        FakeActivities(),
    )
    real = planner.real()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=real):
        handle = await _start(env, run_input(), "run-plan")
        try:
            await _waiting(handle, 1)
            with pytest.raises(WorkflowUpdateFailedError):  # no proposal, no plan complete
                await _act(handle, SessionActionType.COMMIT)
            await _act(handle, SessionActionType.SEND, "1.1 yes")
            complete = await _waiting(handle, 2)
            assert (complete.plan_complete, complete.can_commit, complete.can_apply) == (True, True, False)
            for refused in (SessionActionType.APPLY, SessionActionType.FINISH):  # a planning session only commits
                with pytest.raises(WorkflowUpdateFailedError):
                    await _act(handle, refused)
            await _act(handle, SessionActionType.EDIT, output=EDITED)
            edited = EDITED["create"][0]["title"]
            await until_status(
                handle, lambda s: s.session is not None and edited in str(s.session.output), idle=True, timer=True
            )
            await _act(handle, SessionActionType.SEND, "Anything else?")
            cleared = await _waiting(handle, 3)
            assert (cleared.plan_complete, cleared.can_commit) == (False, False)
            with pytest.raises(WorkflowUpdateFailedError):  # the message cleared it
                await _act(handle, SessionActionType.COMMIT)
            assert (planner.order, planner.applied) == ([], [])  # nothing landed or written before a commit
            await _act(handle, SessionActionType.SEND, "Finish it")
            await _waiting(handle, 4)
            for problem in ("core/app.py", "GitHub is down"):  # outside the paths; then landed, the tracker fails
                await _act(handle, SessionActionType.COMMIT)
                assert problem in ((await _waiting(handle, 4)).commit_error or "")
            await _act(handle, SessionActionType.COMMIT)  # retried: lands nothing new, writes the tasks
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert result.outcome == RunOutcome.SUCCEEDED
    tasks = [o.data for o in result.outputs if o.output_type == OutputType.TASKS]
    assert tasks == [{"created": {"api": "gh:acme/widget#9"}, "edited": []}]
    # outside the paths: nothing merged; then merged, the tracker fails; retried: nothing to land, writes the tasks
    assert planner.order == ["land", "open_pr", "land", "open_pr", "plan_ci", "merge", "apply", "land", "apply"]
    assert [spec.attempt for spec in planner.landed] == [1, 2, 3]
    assert planner.applied[-1].proposal.create[0].title == EDITED["create"][0]["title"]  # the edit is what commits
    assert planner.applied[-1].task_key == run_input().task.key
    stored = [[t["title"] for t in p["create"]] for p in _proposals(fakes)]
    titles = [PROPOSAL["create"][0]["title"], EDITED["create"][0]["title"]]
    assert stored == [titles[:1], titles[1:]]  # after each turn and edit that changed it; unchanged, nothing sent
    said = [m.body for m in planner.messages if m.author_type == AuthorType.FACT]
    assert any("core/app.py" in body for body in said)
    assert any("GitHub is down" in body for body in said)
    assert any(body.startswith("Committed the plan") and "gh:acme/widget#9" in body for body in said)
    assert len(fakes.of(PREPARE_WORKSPACE)) == 1
    assert not [s for s in fakes.of(SHELL_STEP) if s.check == "setup"]  # light: no setup
    assert all(c.planning for c in fakes.of(CHECKPOINT))  # one per turn, to the work branch


async def _taken(handle: WorkflowHandle, event_type: EventType) -> None:
    """Wait until the workflow has handled an event of `event_type`: a workflow task completed after it."""
    async with asyncio.timeout(10):
        while True:
            types = [e.event_type async for e in handle.fetch_history_events()]
            if event_type in types and EventType.EVENT_TYPE_WORKFLOW_TASK_COMPLETED in types[types.index(event_type) :]:
                return
            await asyncio.sleep(0.05)


class HeldCheckpoint(Planner):
    """Holds each checkpoint until released, noting it in `order` beside the messages and the handoff note."""

    def __init__(self, turns: list[dict]) -> None:
        super().__init__(turns, [])
        self.held, self.release = asyncio.Event(), asyncio.Event()

    @activity.defn(name=RECORD_MESSAGE)
    async def record_message(self, spec: RecordMessageInput) -> None:
        self.order.append(spec.author_type)
        self.messages.append(spec)

    @activity.defn(name=CHECKPOINT)
    async def checkpoint(self, spec: CheckpointInput) -> CheckpointResult:  # noqa: ARG002
        self.order.append("checkpoint")
        self.held.set()
        await self.release.wait()
        self.order.append("pushed")
        return CheckpointResult()

    @activity.defn(name=WRITE_HANDOFF)
    async def write_handoff(self, spec: HandoffInput) -> str:
        self.order.append("handoff")
        return f"runs/{spec.run_id}/handoff.md"

    def real(self) -> list:
        return [*super().real(), self.checkpoint, self.write_handoff]


async def test_a_turns_reply_is_recorded_before_its_checkpoint_which_takes_no_send_or_commit_meanwhile() -> None:
    planner, fakes = (
        HeldCheckpoint([{"reply": "Proposed.", "output": PROPOSAL, "plan_complete": True}]),
        FakeActivities(),
    )
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=planner.real()):
        handle = await _start(env, run_input(), "run-plan-held-checkpoint")
        try:
            await asyncio.wait_for(planner.held.wait(), timeout=10)
            assert planner.order == [AuthorType.AGENT, "checkpoint"]  # the reply first, then the push
            assert [p["create"][0]["title"] for p in _proposals(fakes)] == [
                PROPOSAL["create"][0]["title"]
            ]  # stored too
            status = await until_status(handle, lambda s: s.session is not None)
            assert status.session is not None
            assert (status.session.state, status.session.reply) == (SessionState.THINKING, "Proposed.")
            for action in (SessionActionType.SEND, SessionActionType.COMMIT):  # not against an unpushed branch
                with pytest.raises(WorkflowUpdateFailedError):
                    await _act(handle, action, "More")
            planner.release.set()
            assert (await _waiting(handle, 1)).can_commit
        finally:
            await terminate_if_running(handle)

    assert len(planner.turns) == 1


async def test_a_stop_during_a_turns_checkpoint_waits_for_its_push_before_the_handoff() -> None:
    planner, fakes = HeldCheckpoint([{"reply": "Proposed.", "output": PROPOSAL}]), FakeActivities()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=planner.real()):
        handle = await _start(env, run_input(), "run-plan-stop-checkpoint")
        try:
            await asyncio.wait_for(planner.held.wait(), timeout=10)
            await handle.cancel(reason="enough")
            await _taken(handle, EventType.EVENT_TYPE_WORKFLOW_EXECUTION_CANCEL_REQUESTED)  # while the push is held
            planner.release.set()
            result: RunResult = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert result.outcome == RunOutcome.STOPPED
    assert planner.order.index("pushed") < planner.order.index("handoff")


async def test_commit_plan_merges_a_pr_from_the_work_branch_and_never_pushes_the_default_branch() -> None:
    turns = [{"reply": "Proposed.", "output": PROPOSAL, "plan_complete": True}]
    planner, fakes = Planner(turns, []), FakeActivities()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=planner.real()):
        handle = await _start(env, run_input(), "run-plan-pr")
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.COMMIT)
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert result.outcome == RunOutcome.SUCCEEDED
    _assert_replies_are_final_texts(planner, turns)  # committed: plan_complete and output came from the answer
    assert planner.order == ["land", "open_pr", "plan_ci", "merge", "apply"]  # checked and merged before the tasks
    (opened,) = planner.opened
    assert (opened.repo, opened.branch, opened.head_sha) == (REPO, BRANCH, "work1")  # the work branch fact pushed
    assert opened.planning_paths == run_input().planning_paths
    (merged,) = planner.merged
    assert (merged.pr, merged.branch, merged.title) == (PR, BRANCH, f"docs: plan {run_input().task.key}")
    assert not fakes.of(PUSH_BRANCH)  # no push but the work branch's, by `land_plan`


async def test_a_commit_conflict_sends_the_agent_a_turn_to_resolve_it() -> None:
    turns = [
        {"reply": "Proposed.", "output": PROPOSAL, "plan_complete": True},
        {"reply": "Resolved the merge.", "plan_complete": True},
    ]
    conflict = LandPlanResult(conflict={"acme/widget": ["docs/spec.md"]}, problem="the merge stopped: docs/spec.md")
    planner, fakes = Planner(turns, [conflict]), FakeActivities()
    real = planner.real()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=real):
        handle = await _start(env, run_input(), "run-plan-conflict")
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.COMMIT)
            await _waiting(handle, 2)
            await _act(handle, SessionActionType.COMMIT)
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert "docs/spec.md" in planner.turns[1].context
    assert planner.order == ["land", "land", "open_pr", "plan_ci", "merge", "apply"]


async def test_a_commit_that_would_leave_its_tracker_task_an_idea_is_refused() -> None:
    turns = [{"reply": "Proposed.", "output": PROPOSAL, "plan_complete": True}]
    planner, fakes = Planner(turns, []), FakeActivities()
    real = planner.real()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=real):
        handle = await _start(env, issue_run_input(), "run-plan-idea")
        try:
            opened = await _waiting(handle, 1)
            assert opened.can_commit is False
            with pytest.raises(WorkflowUpdateFailedError) as refused:
                await _act(handle, SessionActionType.COMMIT)
            assert "does not say what becomes of gh:acme/widget#5" in str(refused.value.cause)
        finally:
            await terminate_if_running(handle)

    assert planner.order == []


async def test_a_continued_session_starts_from_its_stored_proposal() -> None:
    planner, fakes = (
        Planner([{"reply": "Where were we? Your proposal stands.", "plan_complete": True}], []),
        FakeActivities(),
    )
    real = planner.real()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=real):
        handle = await _start(env, run_input().model_copy(update={"proposal": PROPOSAL}), "run-plan-continued")
        try:
            opened = await _waiting(handle, 1)
            assert opened.output is not None
            assert opened.output["create"][0]["title"] == PROPOSAL["create"][0]["title"]
            assert opened.can_commit  # the opening turn said complete, the stored proposal is the one to commit
        finally:
            await terminate_if_running(handle)

    opening = planner.turns[0].context
    assert "Your proposal from the last session" in opening
    assert PROPOSAL["create"][0]["title"] in opening  # the opening turn reads it
    assert [p["create"][0]["title"] for p in _proposals(fakes)] == [PROPOSAL["create"][0]["title"]]  # stored again


def _session_outputs(fakes: FakeActivities) -> list[dict]:
    return [o.output.data for o in fakes.of(RECORD_OUTPUT) if o.output.output_type == OutputType.SESSION]


async def test_an_idle_session_stops_its_run_keeping_its_draft_and_tells_a_person_once() -> None:
    planner, fakes = Planner([{"reply": "Proposed.", "output": PROPOSAL}], []), FakeActivities()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=planner.real()):
        handle = await _start(env, run_input(), "run-plan-idle")
        try:
            await _waiting(handle, 1)
            await env.sleep(timedelta(minutes=29))  # within `idle_stop`: still open
            await _waiting(handle, 1)
            assert fakes.of(TEARDOWN_WORKSPACE) == []
            await env.sleep(timedelta(minutes=2))
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert (result.outcome, result.summary) == (RunOutcome.STOPPED, "stopped: idle")
    assert [c.planning for c in fakes.of(CHECKPOINT)] == [True, True]  # the turn's, then before saving the session
    assert [s.session_id for s in fakes.of(SAVE_SESSION)] == ["s-1"]
    assert _session_outputs(fakes) == [{"run_id": run_input().run_id, "stage_id": "plan", "session_id": "s-1"}]
    assert [n.notification_type for n in fakes.of(NOTIFY)] == [NotificationType.DRAFT_SAVED]  # no `run_finished`
    assert fakes.of(NOTIFY)[0].dedupe_key == f"{run_input().run_id}:draft_saved"
    assert [r.event for r in fakes.of(REPORT_STATUS)] == ["run_started"]  # no hold, no comment on the task
    assert len(fakes.of(WRITE_HANDOFF)) == len(fakes.of(TEARDOWN_WORKSPACE)) == 1
    assert "draft is saved" in planner.messages[-1].body


async def test_pause_stops_the_run_at_once_and_tells_no_one() -> None:
    planner, fakes = Planner([{"reply": "Proposed.", "output": PROPOSAL}], []), FakeActivities()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=planner.real()):
        handle = await _start(env, run_input(), "run-plan-pause")
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.PAUSE)
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert (result.outcome, result.summary) == (RunOutcome.STOPPED, "stopped: paused")
    assert [s.session_id for s in fakes.of(SAVE_SESSION)] == ["s-1"]
    assert fakes.of(NOTIFY) == []
    assert [r.event for r in fakes.of(REPORT_STATUS)] == ["run_started"]


@pytest.mark.parametrize("saved", [True, False], ids=["restored", "file-missing"])
async def test_resume_planning_restores_the_last_runs_agent_session(saved: bool) -> None:  # noqa: FBT001
    planner, fakes = Planner([{"reply": "Back where we were."}], []), FakeActivities()
    key = session_key("run-plan-old", "s-0")
    if saved:
        fakes.sessions[key] = "s-0"
    resumed = SavedSession(run_id="run-plan-old", stage_id="plan", session_id="s-0")
    said = RunInstruction(author="bea", at=datetime(2026, 12, 9, tzinfo=UTC), text="Also split the second task")
    update = {"proposal": PROPOSAL, "resumed_session": resumed, "instructions": [said]}
    run = run_input().model_copy(update=update)
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=planner.real()):
        handle = await _start(env, run, "run-plan-resumed")
        try:
            opened = await _waiting(handle, 1)
        finally:
            await terminate_if_running(handle)

    (restore,) = fakes.of(RESTORE_SESSION)
    assert (restore.key, restore.session_id, restore.fallback) == (key, "s-0", True)
    assert opened.output is not None  # the stored proposal stands either way
    (opening,) = planner.turns
    if saved:  # the agent's own session, resumed with a short note
        assert (opening.resume_session_id, opening.message) == ("s-0", True)
        assert "resumed this planning session" in opening.context
    else:  # a new session from the stored proposal, as before
        assert (opening.resume_session_id, opening.message) == (None, False)
        assert "Your proposal from the last session" in opening.context
    assert said.text in opening.context  # the message it was resumed with reaches the agent either way
