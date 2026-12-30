"""
Each interactive turn records how long its phases took on its agent step (`outputs.timings`), one record per turn.

The fake agent step returns its part as the worker's does (`fact.worker.turn_timing`): `warm` when the session's live
process took the turn, else `cold_resume` for a resumed session and `cold_start` for a new one; the workflow adds the
phases it ran (the slot, the workspace and its container, the restored session, the checkpoint) and the total.
"""

from fact.core.activity_contract import PREPARE_WORKSPACE, RECORD_STEP_OUTCOME
from fact.core.artifacts import session_key
from fact.core.gates import SessionActionType
from fact.core.saved_sessions import SavedSession
from fact.core.step_inputs import AgentStepInput, StepOutcomeInput
from fact.core.turn_timings import TIMINGS_KEY, TurnStart, TurnTimings
from fact.core.types import RunResult, StepResult, WorkspaceHandle, WorkspaceSpec
from interactive_env import Turns, _act, _waiting
from interactive_workflows import LightPlanning
from plan_env import PROPOSAL, Chat, Planner, _start
from plan_env import _waiting as _plan_waiting
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity

AGENT = {"agent_start_ms": 400, "first_token_ms": 900, "model_ms": 4000}
CONTAINER_START_MS = 1200


def _timed(spec: AgentStepInput, result: StepResult, step: int, live: set[str]) -> StepResult:
    """Return `result` as the worker's agent step does: its row's id and, for a person's turn, its part of the timings."""
    outputs = dict(result.outputs)
    if spec.message_at is not None:
        resumed = spec.resume_session_id
        cold = TurnStart.COLD_RESUME if resumed else TurnStart.COLD_START
        start = TurnStart.WARM if resumed in live else cold
        outputs[TIMINGS_KEY] = TurnTimings(start_type=start, **AGENT).model_dump(mode="json", exclude_none=True)
    live.add(result.session_id or "")  # its live process stays for the next turn
    return result.model_copy(update={"outputs": outputs, "step_id": f"step-{step}"})


class TimedTurns(Turns):
    def __init__(self) -> None:
        super().__init__()
        self.live: set[str] = set()

    @activity.defn(name="agent_step")
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        return _timed(spec, await super().agent_step(spec), len(self.specs), self.live)


class TimedPlanner(Planner):
    @activity.defn(name="agent_step")
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        return _timed(spec, await super().agent_step(spec), len(self.turns), set())


class DockerFakes(FakeActivities):
    """The fakes, preparing a workspace whose container started, as a `docker` runner's does."""

    @activity.defn(name=PREPARE_WORKSPACE)
    async def prepare_workspace(self, spec: WorkspaceSpec) -> WorkspaceHandle:
        handle = await super().prepare_workspace(spec)
        return handle.model_copy(update={"container_start_ms": CONTAINER_START_MS})


def _recorded(fakes: FakeActivities) -> list[StepOutcomeInput]:
    return [r for r in fakes.of(RECORD_STEP_OUTCOME) if r.timings is not None]


async def test_a_new_sessions_first_turn_is_a_cold_start_and_the_next_one_warm() -> None:
    turns, fakes = TimedTurns(), DockerFakes()
    env = await time_skipping_env()
    run = run_input()
    async with workers(env.client, fakes, LightPlanning, real=[turns.agent_step, turns.record_message]):
        handle = await env.client.start_workflow(
            LightPlanning.run, run, id="run-interactive-timings", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.SEND, "Plan the widget")
            await _waiting(handle, 2)
            await _act(handle, SessionActionType.FINISH)
            await handle.result()
        finally:
            await terminate_if_running(handle)

    opening, warm = _recorded(fakes)  # exactly one record per turn
    assert (opening.step_id, warm.step_id) == ("step-1", "step-2")
    assert opening.project == warm.project == run.project
    assert TIMINGS_KEY not in opening.outputs  # the record's `timings` alone, completed
    assert opening.outputs["summary"] == "turn"  # the step's own outputs kept
    first, second = opening.timings, warm.timings
    assert first is not None
    assert second is not None
    assert first.start_type == TurnStart.COLD_START
    assert first.workspace_ms is not None  # the run's workspace was prepared for it
    assert first.container_start_ms == CONTAINER_START_MS
    assert first.agent_start_ms == AGENT["agent_start_ms"]
    assert first.restore_ms is None  # no session to restore
    assert second.start_type == TurnStart.WARM
    phases = second.model_dump(exclude_none=True)
    # nothing waited on before the agent; the checkpoint after the reply, which ends the total
    assert set(phases) == {"start_type", *AGENT, "turn_start_ms", "reply_ms", "total_ms", "checkpoint_ms"}
    assert {k: phases[k] for k in AGENT} == AGENT
    assert turns.specs[0].message_at is not None  # the opening turn is timed from the run's start


async def test_a_resumed_drafts_first_turn_is_a_cold_resume_with_its_session_restored() -> None:
    planner, fakes = TimedPlanner([{"reply": "Back where we were."}], []), FakeActivities()
    key = session_key("run-plan-old", "s-0")
    fakes.sessions[key] = "s-0"
    resumed = SavedSession(run_id="run-plan-old", stage_id="chat", session_id="s-0")
    run = run_input().model_copy(update={"proposal": PROPOSAL, "resumed_session": resumed})
    env = await time_skipping_env()
    async with workers(env.client, fakes, Chat, real=planner.real()):
        handle = await _start(env, run, "run-plan-resumed-timings")
        try:
            await _plan_waiting(handle, 1)
        finally:
            await terminate_if_running(handle)

    (recorded,) = _recorded(fakes)
    timings = recorded.timings
    assert timings is not None
    assert timings.start_type == TurnStart.COLD_RESUME
    assert timings.workspace_ms is not None
    assert timings.restore_ms is not None
    assert timings.total_ms is not None
