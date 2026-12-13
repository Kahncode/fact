"""
The `Interactive` step's test world with activities held: a turn stays where a test looks at it until released.

`Holds` holds the workspace's activities (prepare, restore, checkpoint) named in `holding`; `HeldTurns` holds the turns
after the opening one, heartbeating the agent step's phase as the worker does.
"""

import asyncio

from fact.core.activity_contract import AGENT_STEP, CHECKPOINT, PREPARE_WORKSPACE, RESTORE_SESSION
from fact.core.gates import SEND_MESSAGE, SessionAck, SessionAction, SessionActionType
from fact.core.git_inputs import CheckpointInput, CheckpointResult
from fact.core.session_inputs import SessionFileInput
from fact.core.step_inputs import AgentStepInput
from fact.core.types import StepResult, WorkspaceHandle, WorkspaceSpec
from interactive_env import Turns
from standard_fakes import FakeActivities
from temporalio import activity
from temporalio.client import WorkflowHandle


class Hold:
    def __init__(self) -> None:
        self.held, self.release = asyncio.Event(), asyncio.Event()

    async def wait(self) -> None:
        self.held.set()
        await self.release.wait()


class Holds(FakeActivities):
    """The fakes, holding each activity named in `holding` (once each) until the test releases it."""

    def __init__(self) -> None:
        super().__init__()
        self.holding: dict[str, Hold] = {}

    async def _hold(self, name: str) -> None:
        if (hold := self.holding.pop(name, None)) is not None:
            await hold.wait()

    def hold(self, name: str) -> Hold:
        self.holding[name] = hold = Hold()
        return hold

    @activity.defn(name=PREPARE_WORKSPACE)
    async def prepare_workspace(self, spec: WorkspaceSpec) -> WorkspaceHandle:
        await self._hold(PREPARE_WORKSPACE)
        return await super().prepare_workspace(spec)

    @activity.defn(name=RESTORE_SESSION)
    async def restore_session(self, spec: SessionFileInput) -> None:
        await self._hold(RESTORE_SESSION)
        await super().restore_session(spec)

    @activity.defn(name=CHECKPOINT)
    async def checkpoint(self, spec: CheckpointInput) -> CheckpointResult:
        await self._hold(CHECKPOINT)
        return await super().checkpoint(spec)


class HeldTurns(Turns):
    """Each turn after the opening one heartbeats `requesting`, then `answering` once `answer` is set, then waits."""

    def __init__(self) -> None:
        super().__init__()
        self.requesting, self.answer, self.answering, self.release = (asyncio.Event() for _ in range(4))

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        if self.specs:
            activity.heartbeat(f"{spec.stage_id}: 0 turns", None, "requesting")
            self.requesting.set()
            await self.answer.wait()
            activity.heartbeat(f"{spec.stage_id}: 1 turns", "s-1", "answering")
            self.answering.set()
            await self.release.wait()
        return await super().agent_step(spec)


async def act(handle: WorkflowHandle, action: SessionActionType, text: str = "") -> SessionAck:
    """Take `action` as the API does; return what the workflow answered."""
    sent = SessionAction(action=action, text=text, author="Ada")
    return await handle.execute_update(SEND_MESSAGE, sent, result_type=SessionAck)


async def held(hold: Hold) -> None:
    await asyncio.wait_for(hold.held.wait(), timeout=10)
