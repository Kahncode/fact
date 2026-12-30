"""fact's built-in `gate_chat` workflow (`builtin/.fact/workflows/gate_chat.py`, a gate's chat) on fake activities."""

import importlib
import sys
from datetime import UTC, datetime

import pytest
from fact.core.activity_contract import CHECKPOINT, NOTIFY, PREPARE_WORKSPACE, REPORT_STATUS
from fact.core.conversation import RunInstruction
from fact.core.enums import RunOutcome
from fact.core.gates import SEND_MESSAGE, SessionAction, SessionActionType
from fact.core.run_output_keys import ANSWERED
from fact.core.settings import REPO_ROOT
from fact.core.types import RunInput, RunResult, Task, WorkspaceSpec
from plan_env import Planner, _act, _waiting
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio.client import WorkflowUpdateFailedError

sys.path.insert(0, str(REPO_ROOT / "builtin" / ".fact" / "workflows"))
GateChat = importlib.import_module("gate_chat").GateChat

CONTEXT = "## The gate\n\nShould the export keep the old column names?"
FIRST = "Do we need an app or just a token?"  # the person's first message, which started the chat
GATED = "gh:acme/widget#7"  # the task whose run waits at the gate
GATED_BRANCH = "fact/gh-7"  # that run's branch, which the chat only reads
GATE_ANSWER = {"decision": "approve", "instructions": "Keep the old names; add the new ones as aliases."}
ANSWER_TURN = {"reply": "Keep them.", "output": {"gate_answer": GATE_ANSWER}, "plan_complete": False}
PLAN = {
    "create": [{"ref": "api", "title": "feat(api): exports are versioned", "ready": True}],
    "subject": "replaced",
    "commit_title": "docs(spec): exports are versioned",
}


def _input() -> RunInput:
    task = Task(key="fact:acme/gate-r1.needs_human-1", id="gate-r1.needs_human-1", title="Talk through", body="")
    said = RunInstruction(author="ada", at=datetime(2026, 1, 1, tzinfo=UTC), text=FIRST)
    update = {"project": "acme", "built_in": True, "task": task, "opening_context": CONTEXT, "resume_message": said}
    return run_input().model_copy(update={**update, "plan_task": GATED, "task_branch": GATED_BRANCH})


async def test_a_gates_chat_with_no_plan_proposes_the_gates_answer_and_ends_silently_when_its_gate_closes() -> None:
    session, fakes = Planner([ANSWER_TURN, ANSWER_TURN], []), FakeActivities()
    env = await time_skipping_env()
    async with workers(env.client, fakes, GateChat, real=session.real()):
        handle = await env.client.start_workflow(
            GateChat.run, _input(), id="run-gate-chat", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            proposed = await _waiting(handle, 1)
            await _act(handle, SessionActionType.SEND, "Why?")
            await _waiting(handle, 2)
            with pytest.raises(WorkflowUpdateFailedError):  # an answer is sent to the gate, never committed
                await handle.execute_update(SEND_MESSAGE, SessionAction(action=SessionActionType.COMMIT))
            await handle.cancel(reason=ANSWERED)  # the gate was answered: the API stops its chat
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert (proposed.output or {})["gate_answer"] == GATE_ANSWER  # the person edits it and sends it as their answer
    opening = session.turns[0]
    instructions = opening.instructions_context or ""  # Claude Code takes the context as its instructions
    assert CONTEXT in instructions
    assert f"`origin/{GATED_BRANCH}`" in instructions  # the gated run's branch, to read
    assert opening.context == FIRST  # and the person's first message is the opening turn's prompt
    assert FIRST in [message.body for message in session.messages]  # shown in the conversation
    (workspace,) = [spec for spec in fakes.of(PREPARE_WORKSPACE) if isinstance(spec, WorkspaceSpec)]
    assert workspace.chat  # a session folder in the pool's shared light sandbox, as a prepared session's
    assert session.order == []  # nothing landed, nothing written
    assert result.outcome == RunOutcome.STOPPED
    assert fakes.of(NOTIFY) == []  # its end notifies no one
    assert {report.event for report in fakes.of(REPORT_STATUS)} <= {"run_started"}  # and reports no end to its task


async def test_a_gates_chat_that_ends_in_a_plan_lands_its_spec_then_writes_the_tasks_for_the_gated_runs_task() -> None:
    session = Planner([ANSWER_TURN, {"reply": "Planned.", "output": PLAN, "plan_complete": True}], [])
    fakes = FakeActivities()
    env = await time_skipping_env()
    async with workers(env.client, fakes, GateChat, real=session.real()):
        handle = await env.client.start_workflow(
            GateChat.run, _input(), id="run-gate-plan", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.SEND, "The task is wrong: plan it again.")
            assert (await _waiting(handle, 2)).can_commit
            await _act(handle, SessionActionType.COMMIT)
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert session.order == ["land", "open_pr", "merge", "apply"]
    (applied,) = session.applied
    assert (applied.task_key, applied.gate, applied.proposal.subject) == (GATED, True, "replaced")
    assert GATED in session.read_started[0].keys  # refused when its run works, not when it waits at the gate
    assert all(spec.planning for spec in fakes.of(CHECKPOINT))  # to the chat's own work branch
    assert fakes.of(NOTIFY) == []
