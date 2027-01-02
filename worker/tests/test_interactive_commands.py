"""
A command in an interactive step (`docs/spec/planning-sessions.md`, Skills): sent alone, and `/compact` as a notice.

On Claude Code (`instructions`), a message starting with `/<name>` is the whole prompt, the notes fact has for the agent
moved into that turn's instructions; a turn that ended `command` is a notice that leaves the output, the plan's
completeness and the open questions as they were, and gives its notes, which no model read, to the next message.
"""

from typing import Any

from fact.core.activity_contract import AGENT_STEP, RECORD_MESSAGE
from fact.core.conversation import AuthorType, MessageSource, RecordMessageInput
from fact.core.enums import StepOutcome
from fact.core.gates import SEND_MESSAGE, SessionAction, SessionActionType
from fact.core.harness_protocol import SESSION_END_OUTPUT
from fact.core.step_inputs import AgentStepInput
from fact.core.types import RunResult, StepResult
from gate_harness import until_status
from interactive_env import _act, _waiting
from interactive_workflows import Planning
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity

ASKED = [{"text": "In which order?"}]
EDITED = {"tasks": ["a", "z"]}
NOTE = "The person edited your output"  # what the edit leaves for the agent
COMMAND_AT = 3  # the third turn is the /compact
NOTICE = "Context compacted · 182K → 2.7K tokens"
COMMAND_TURN = StepResult(
    outcome=StepOutcome.PASSED,
    summary=NOTICE,
    final_message=NOTICE,
    outputs={SESSION_END_OUTPUT: "command"},
    session_id="s-1",
)


class Turns:
    """The opening turn, a turn whose plan is complete, then `/compact`, run by the agent alone."""

    def __init__(self) -> None:
        self.specs: list[AgentStepInput] = []
        self.messages: list[RecordMessageInput] = []

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        self.specs.append(spec)
        if len(self.specs) == COMMAND_AT:
            return COMMAND_TURN
        answers: list[dict[str, Any]] = [
            {"reply": "What should it do?"},
            {"reply": "Two tasks.", "output": {"tasks": ["a", "b"]}, "plan_complete": True, "questions": ASKED},
        ]
        outputs = {"status": "done", "summary": "turn", **answers[min(len(self.specs), 2) - 1]}
        return StepResult(outcome=StepOutcome.PASSED, summary="turn", outputs=outputs, session_id="s-1")

    @activity.defn(name=RECORD_MESSAGE)
    async def record_message(self, spec: RecordMessageInput) -> None:
        self.messages.append(spec)


async def test_a_command_goes_alone_and_compact_is_a_notice_that_keeps_the_plan() -> None:
    turns = Turns()
    env = await time_skipping_env()
    async with workers(env.client, FakeActivities(), Planning, real=[turns.agent_step, turns.record_message]):
        handle = await env.client.start_workflow(
            Planning.run, run_input(), id="run-command", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.SEND, "Split it")
            await _waiting(handle, 2)
            edit = SessionAction(action=SessionActionType.EDIT, output=EDITED, author="Ada")
            await handle.execute_update(SEND_MESSAGE, edit)  # a note for the agent's next turn
            await until_status(
                handle, lambda s: s.session is not None and s.session.output == EDITED, idle=True, timer=True
            )
            await _act(handle, SessionActionType.SEND, "/compact keep the tasks")
            after = await _waiting(handle, 3)
            await _act(handle, SessionActionType.SEND, "Go on")
            await _waiting(handle, 4)
        finally:
            await terminate_if_running(handle)

    assert (after.output, after.plan_complete) == (EDITED, True)
    assert [q.text for q in after.questions] == ["In which order?"]  # still open
    command = turns.specs[2]
    assert command.context == "/compact keep the tasks"  # the command starts the prompt: the note is not before it
    assert NOTE in (command.instructions_context or "")
    assert NOTE not in (turns.specs[1].instructions_context or "")
    notice = [m for m in turns.messages if m.source == MessageSource.COMMAND]
    assert [(m.author_type, m.body) for m in notice] == [(AuthorType.FACT, NOTICE)]
    assert NOTE in turns.specs[3].context  # no model read the command turn's notes: the next message has them
