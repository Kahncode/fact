"""
The stock `chat` workflow with a change of `.fact/` (`docs/as-built/planning.md`, A `.fact/` change), on fake activities.

The check runs on each `.fact/` it has not seen; the commit lands the spec, writes the tasks, then opens the PR.
"""

from datetime import UTC, datetime

import pytest
from fact.core.activity_contract import (
    CHECKPOINT,
    OPEN_CHANGE_SET,
    PAUSE_MISCONFIGURED_POOL,
    RECORD_OUTPUT,
    SCRIPT_STEP,
)
from fact.core.artifacts import session_key
from fact.core.change_set_inputs import OpenChangeSetInput
from fact.core.conversation import AuthorType
from fact.core.enums import ChangeSetState, RunOutcome, StepOutcome
from fact.core.gates import SessionActionType
from fact.core.git_inputs import CheckpointResult
from fact.core.harness_protocol import MISSING_SECRETS_OUTPUT
from fact.core.payload_text import untrusted_block
from fact.core.plan_inputs import LandPlanResult
from fact.core.run_output_keys import CHANGE_SET_KEY
from fact.core.saved_sessions import SavedSession
from fact.core.step_inputs import ScriptStepInput
from fact.core.types import PRRef, RunInstruction, StepResult
from fact.sdk.interactive_fact import ONLY_PR_LEFT
from fact.sdk.interactive_turns import FIX, LAST_FIX
from interactive_holds import Holds, held
from plan_env import PROPOSAL, PUSHED, Chat, Planner, _act, _proposals, _start, _waiting
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import REPO, run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity
from temporalio.client import WorkflowUpdateFailedError
from temporalio.exceptions import ApplicationError

FACT_PR = {"title": "feat(fact): a stricter review", "body": "Moves review to Opus."}
PLAN = {**PROPOSAL, "fact_pr": FACT_PR}
SPLIT = PUSHED.model_copy(update={"fact_head": "work1"})  # the spec apart, the work branch kept
KEPT = LandPlanResult(fact_head="work2")  # the spec merged: the work branch holds `.fact/` alone
OPENED = PRRef(repo=REPO, number=9, url=f"https://github.com/{REPO}/pull/9", head_sha="work2")
BROKEN = "chat.py: cannot import name 'Old'"
FAILED = StepResult(outcome=StepOutcome.FAILED_CHECKS, summary=BROKEN)
PASSED = StepResult(outcome=StepOutcome.PASSED, summary="checked")


class FactPlanner(Planner):
    """The planner's world with the check's results (then passed) and how many times the `.fact/` PR fails to open."""

    def __init__(self, turns: list[dict], checks: list[StepResult] | None = None, pr_failures: int = 0) -> None:
        super().__init__(turns, [SPLIT, KEPT])
        self.checks, self.pr_failures = checks or [], pr_failures
        self.checked = 0
        self.change_sets: list[OpenChangeSetInput] = []

    @activity.defn(name=SCRIPT_STEP)
    async def script_step(self, spec: ScriptStepInput) -> StepResult:
        assert spec.argv == ["fact-check", ".fact"]
        self.checked += 1
        return self.checks.pop(0) if self.checks else PASSED

    @activity.defn(name=OPEN_CHANGE_SET)
    async def open_change_set(self, spec: OpenChangeSetInput) -> list[PRRef]:
        self.order.append("fact_pr")
        self.change_sets.append(spec)
        if self.pr_failures:
            self.pr_failures -= 1
            msg = "GitHub is down"
            raise ApplicationError(msg, non_retryable=True)
        return [OPENED]

    def real(self) -> list:
        return [*super().real(), self.script_step, self.open_change_set]


def _turn(output: dict) -> dict:
    return {"reply": "Proposed.", "output": output, "plan_complete": True}


async def test_a_plan_with_a_fact_change_lands_writes_the_tasks_then_opens_the_pr_again_alone_when_it_failed() -> None:
    planner, fakes = FactPlanner([_turn(PLAN)], pr_failures=1), FakeActivities()
    fakes.checkpoints = [CheckpointResult(recorded=True, work_files=1, fact_tree="t1")]
    env = await time_skipping_env()
    async with workers(env.client, fakes, Chat, real=planner.real()):
        handle = await _start(env, run_input(), "run-chat-both")
        try:
            assert (await _waiting(handle, 1)).can_commit
            await _act(handle, SessionActionType.COMMIT)
            failed = await _waiting(handle, 1)
            before = list(planner.order)
            fakes.checkpoints = [CheckpointResult(work_files=0, fact_tree="t1")]  # the spec is on the default branch
            await _act(handle, SessionActionType.COMMIT)
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert before == ["land", "open_pr", "merge", "land", "apply", "fact_pr"]
    assert "GitHub is down" in (failed.commit_error or "")
    assert failed.can_commit
    assert planner.order == [*before, "fact_pr"]  # the tasks stay written: only the PR again
    assert planner.landed[0].fact_home == REPO
    assert _proposals(fakes)[-1]["create"] == []  # what a resumed draft would start from: nothing to write twice
    opened = planner.change_sets[-1]
    assert (opened.title, opened.body, opened.repo) == (FACT_PR["title"], FACT_PR["body"], REPO)
    assert not opened.closes  # merging it says nothing of the chat's task
    assert result.outcome == RunOutcome.SUCCEEDED
    change_set = [o.output for o in fakes.of(RECORD_OUTPUT) if o.output.key == CHANGE_SET_KEY]
    assert change_set[-1].state == ChangeSetState.OPEN


async def test_a_fact_change_the_default_branch_already_has_opens_no_pr_once_the_plan_landed() -> None:
    planner, fakes = FactPlanner([_turn(PLAN)]), FakeActivities()
    planner.lands = [PUSHED]  # the default branch merged in: nothing of `.fact/` is left in the work branch
    fakes.checkpoints = [CheckpointResult(recorded=True, work_files=1, fact_tree="t1")]
    env = await time_skipping_env()
    async with workers(env.client, fakes, Chat, real=planner.real()):
        handle = await _start(env, run_input(), "run-chat-landed")
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.COMMIT)
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert planner.order == ["land", "open_pr", "merge", "apply"]
    assert result.outcome == RunOutcome.SUCCEEDED


async def test_a_fact_change_alone_is_checked_once_and_its_commit_only_opens_the_pr() -> None:
    planner = FactPlanner([_turn({"fact_pr": FACT_PR}), {"reply": "Yes.", "plan_complete": True}])
    fakes = FakeActivities()
    fakes.checkpoints = [CheckpointResult(recorded=True, work_files=0, fact_tree="t1")]
    env = await time_skipping_env()
    async with workers(env.client, fakes, Chat, real=planner.real()):
        handle = await _start(env, run_input(), "run-chat-fact")
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.SEND, "Is that all?")  # a turn that leaves `.fact/` as it was
            assert (await _waiting(handle, 2)).check_passed
            await _act(handle, SessionActionType.COMMIT)
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert planner.checked == 1
    assert planner.order == ["fact_pr"]
    assert result.outcome == RunOutcome.SUCCEEDED
    assert all(c.chat_paths and c.fact_home == REPO for c in fakes.of(CHECKPOINT)[:2])  # each turn's limit


async def test_a_failed_check_is_the_agents_to_fix_twice_then_again_after_the_persons_message() -> None:
    planner = FactPlanner([_turn(PLAN)] * 5, checks=[FAILED] * 4)
    fakes = FakeActivities()
    fakes.checkpoints = [CheckpointResult(recorded=True, work_files=1, fact_tree=f"t{i}") for i in range(5)]
    env = await time_skipping_env()
    async with workers(env.client, fakes, Chat, real=planner.real()):
        handle = await _start(env, run_input(), "run-chat-unchecked")
        try:
            stuck = await _waiting(handle, 3)  # the opening turn, then the agent's own two fixes
            with pytest.raises(WorkflowUpdateFailedError) as refused:
                await _act(handle, SessionActionType.COMMIT)
            await _act(handle, SessionActionType.SEND, "Keep the old stage")
            fixed = await _waiting(handle, 5)  # the person's turn, then one fix of its own
        finally:
            await terminate_if_running(handle)

    assert (stuck.check_passed, stuck.can_commit) == (False, False)
    assert "did not pass" in str(refused.value.cause)
    assert planner.order == []
    assert (fixed.check_passed, fixed.can_commit) == (True, True)
    _, first_fix, last_fix, answer, fix = planner.turns
    assert untrusted_block("Check .fact/", BROKEN) in first_fix.context  # the check's output, as data
    assert (FIX in first_fix.context, LAST_FIX in last_fix.context) == (True, True)
    assert BROKEN in answer.context  # the failure goes with the message
    assert answer.context.endswith("Keep the old stage")
    assert FIX in fix.context  # its fixes started over
    assert all(m.author_type != AuthorType.FACT for m in planner.messages)  # fact never says the check


async def test_a_message_sent_while_the_turn_saves_goes_before_the_fix_with_the_failure() -> None:
    planner, fakes = FactPlanner([_turn(PLAN)] * 2, checks=[FAILED]), Holds()
    fakes.checkpoints = [CheckpointResult(recorded=True, work_files=1, fact_tree=f"t{i}") for i in range(2)]
    hold = fakes.hold(CHECKPOINT)
    env = await time_skipping_env()
    async with workers(env.client, fakes, Chat, real=planner.real()):
        handle = await _start(env, run_input(), "run-chat-message-first")
        try:
            await held(hold)
            await _act(handle, SessionActionType.SEND, "Move the range")
            hold.release.set()
            await _waiting(handle, 2)
        finally:
            await terminate_if_running(handle)

    _, answer = planner.turns  # no fix of its own between
    assert BROKEN in answer.context
    assert answer.context.endswith("Move the range")
    assert FIX not in answer.context


async def test_a_check_whose_secret_is_missing_is_told_to_the_person_and_runs_after_the_next_turn() -> None:
    lacking = StepResult(outcome=StepOutcome.FAILED_ERROR, outputs={MISSING_SECRETS_OUTPUT: ["CHECK_KEY"]})
    planner, fakes = FactPlanner([_turn(PLAN)] * 2, checks=[lacking]), FakeActivities()
    # the same `.fact/` after both turns: it was not checked, so the second turn's check is still due
    fakes.checkpoints = [CheckpointResult(recorded=True, work_files=1, fact_tree="t1") for _ in range(2)]
    env = await time_skipping_env()
    async with workers(env.client, fakes, Chat, real=planner.real()):
        handle = await _start(env, run_input(), "run-chat-lacking")
        try:
            unchecked = await _waiting(handle, 1)  # no turn of the agent's own: it cannot fix the machine
            await _act(handle, SessionActionType.SEND, "It is set now")
            checked = await _waiting(handle, 2)
        finally:
            await terminate_if_running(handle)

    assert (unchecked.check_passed, unchecked.can_commit) == (None, False)
    assert (checked.check_passed, checked.can_commit) == (True, True)
    assert ["CHECK_KEY" in p.reason for p in fakes.of(PAUSE_MISCONFIGURED_POOL)] == [True]
    assert any("CHECK_KEY" in m.body for m in planner.messages if m.author_type == AuthorType.FACT)


async def test_a_draft_resumed_with_only_its_pr_left_tells_its_agent_the_plan_was_written() -> None:
    planner, fakes = FactPlanner([{"reply": "Open the PR.", "plan_complete": True}]), FakeActivities()
    fakes.sessions[session_key("run-chat-old", "s-0")] = "s-0"
    said = RunInstruction(author="bea", at=datetime(2026, 12, 9, tzinfo=UTC), text="Where were we?")
    resumed = SavedSession(run_id="run-chat-old", stage_id="chat", session_id="s-0")
    update = {"proposal": {"fact_pr": FACT_PR}, "resumed_session": resumed, "resume_message": said}
    env = await time_skipping_env()
    async with workers(env.client, fakes, Chat, real=planner.real()):
        handle = await _start(env, run_input().model_copy(update=update), "run-chat-resumed")
        try:
            await _waiting(handle, 1)
        finally:
            await terminate_if_running(handle)

    assert planner.turns[0].context == f"{ONLY_PR_LEFT}\n\n{said.text}"
