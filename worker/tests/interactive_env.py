"""The `Interactive` step's test world: scripted turns, and helpers that wait for a turn and act on the session."""

from fact.core.activity_contract import AGENT_STEP, RECORD_MESSAGE
from fact.core.conversation import RecordMessageInput
from fact.core.enums import StepOutcome
from fact.core.gates import SEND_MESSAGE, SessionAction, SessionActionType, SessionState, SessionStatus
from fact.core.step_inputs import AgentStepInput
from fact.core.types import StepResult
from gate_harness import until_status
from temporalio import activity
from temporalio.client import WorkflowHandle

# what each turn answers, in order: the opening turn, then one per message
TURNS = [
    {"reply": "What should it do?"},
    {"reply": "One task, then.", "output": {"tasks": ["a"]}},
    {"reply": "Two tasks.", "output": {"tasks": ["a", "b"]}},
    {"reply": "Three tasks.", "output": {"tasks": ["a", "b", "c"]}},
]


class Turns:
    def __init__(self) -> None:
        self.specs: list[AgentStepInput] = []
        self.messages: list[RecordMessageInput] = []

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        answer = dict(TURNS[len(self.specs)])
        reply = answer.pop("reply", "")  # the final text, never a field of the answer
        outputs = {"status": "done", "summary": "turn", **answer}
        self.specs.append(spec)
        return StepResult(
            outcome=StepOutcome.PASSED, summary="turn", outputs=outputs, session_id="s-1", final_message=reply
        )

    @activity.defn(name=RECORD_MESSAGE)
    async def record_message(self, spec: RecordMessageInput) -> None:
        self.messages.append(spec)


async def _waiting(handle: WorkflowHandle, turns: int) -> SessionStatus:
    def ready(status: object) -> bool:
        session = getattr(status, "session", None)
        return session is not None and session.state == SessionState.WAITING and session.turns == turns

    status = await until_status(handle, ready, idle=True, timer=True)  # the idle window's timer runs
    assert status.session is not None
    return status.session


async def _act(handle: WorkflowHandle, action: SessionActionType, text: str = "") -> None:
    await handle.execute_update(SEND_MESSAGE, SessionAction(action=action, text=text, author="Ada"))
