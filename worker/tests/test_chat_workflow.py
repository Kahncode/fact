"""The factory's `chat` workflow (`factory/.fact/workflows/chat.py`, a gate's chat) on fake activities."""

import importlib
import sys
from datetime import UTC, datetime

from fact.core.activity_contract import AGENT_STEP, NOTIFY, PREPARE_WORKSPACE, RECORD_MESSAGE, REPORT_STATUS
from fact.core.conversation import RecordMessageInput, RunInstruction
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.gates import SEND_MESSAGE, SessionAction, SessionActionType, SessionState
from fact.core.settings import REPO_ROOT
from fact.core.step_inputs import AgentStepInput
from fact.core.types import RunInput, RunResult, StepResult, Task, WorkspaceSpec
from gate_harness import until_status
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity
from temporalio.client import WorkflowHandle

sys.path.insert(0, str(REPO_ROOT / "factory" / ".fact" / "workflows"))
Chat = importlib.import_module("chat").Chat

CONTEXT = "## The gate\n\nShould the export keep the old column names?"
FIRST = "Do we need an app or just a token?"  # the person's first message, which started the chat
PROPOSAL = {"decision": "approve", "instructions": "Keep the old names; add the new ones as aliases."}


class Session:
    """The agent's turns: each proposes `PROPOSAL`."""

    def __init__(self) -> None:
        self.turns: list[AgentStepInput] = []
        self.recorded: list[str] = []

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        self.turns.append(spec)
        outputs = {"reply": "Keep them.", "status": "done", "summary": "turn", "output": PROPOSAL}
        return StepResult(outcome=StepOutcome.PASSED, outputs=outputs, session_id="s-1")

    @activity.defn(name=RECORD_MESSAGE)
    async def record_message(self, spec: RecordMessageInput) -> None:
        self.recorded.append(spec.body)


def _input() -> RunInput:
    task = Task(key="fact:_factory/gate-r1.needs_human-1", id="gate-r1.needs_human-1", title="Talk through", body="")
    said = RunInstruction(author="ada", at=datetime(2026, 1, 1, tzinfo=UTC), text=FIRST)
    update = {"project": FACTORY_PROJECT, "subject": "acme", "task": task, "opening_context": CONTEXT}
    return run_input().model_copy(update={**update, "resume_message": said})


async def _waiting(handle: WorkflowHandle, turns: int) -> dict:
    def ready(status: object) -> bool:
        session = getattr(status, "session", None)
        if session is None or session.saving:  # the last turn's checkpoint and check still run
            return False
        return session.state == SessionState.WAITING and session.turns == turns

    status = await until_status(handle, ready, idle=True, timer=True)
    assert status.session is not None
    return status.session.output or {}


async def test_a_gates_chat_answers_the_first_message_reads_only_and_ends_silently_when_its_gate_closes() -> None:
    session, fakes = Session(), FakeActivities()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Chat, real=[session.agent_step, session.record_message]):
        handle = await env.client.start_workflow(
            Chat.run, _input(), id="run-gate-chat", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            proposed = await _waiting(handle, 1)
            await handle.execute_update(SEND_MESSAGE, SessionAction(action=SessionActionType.SEND, text="Why?"))
            await _waiting(handle, 2)
            await handle.cancel()  # the gate was answered: the API stops its chat
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert proposed == PROPOSAL  # the person edits it and sends it as their answer
    opening = session.turns[0]
    assert CONTEXT in (opening.instructions_context or "")  # Claude Code takes the context as its instructions
    assert opening.context == FIRST  # and the person's first message is the opening turn's prompt
    assert FIRST in session.recorded  # shown in the conversation
    (workspace,) = [spec for spec in fakes.of(PREPARE_WORKSPACE) if isinstance(spec, WorkspaceSpec)]
    assert workspace.chat  # a session folder in the pool's shared light sandbox, as a prepared session's
    assert all(turn.harness.tools == ("Read", "Glob", "Grep") and not turn.writes for turn in session.turns)
    assert result.outcome == RunOutcome.STOPPED
    assert fakes.of(NOTIFY) == []  # its end notifies no one
    assert {report.event for report in fakes.of(REPORT_STATUS)} <= {"run_started"}  # and reports no end to its task
