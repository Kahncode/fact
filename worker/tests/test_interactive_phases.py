"""
An interactive turn's phase, as `GET /runs/{id}/session` reads it: the workflow's, then the agent step's heartbeat.

A cold turn (after the idle window released the slot and workspace) goes through every phase: the slot, the fresh
workspace, the restored session, the agent starting, requesting and answering; the checkpoint runs once the turn
waits for the person again.
"""

import asyncio
from datetime import timedelta

from fact.api.session_phase import with_agent_phase
from fact.core.activity_contract import CHECKPOINT, PREPARE_WORKSPACE, RESTORE_SESSION, TEARDOWN_WORKSPACE
from fact.core.gates import SLOT_GRANTED, SessionActionType, SessionPhase, SessionState, SessionStatus
from fact.core.slot_grants import GrantedPool
from fact.core.types import RunResult
from gate_harness import until_status
from interactive_env import _waiting
from interactive_holds import HeldTurns, Holds, act, held
from interactive_workflows import LightPlanning
from standard_env import WORKFLOW_QUEUE
from standard_harness import workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio.client import WorkflowHandle

WAIT = timedelta(seconds=5)


async def _phase(handle: WorkflowHandle, phase: SessionPhase) -> SessionStatus:
    """Read the session as the API does until it is in `phase`."""

    async def read() -> SessionStatus:
        status = await until_status(handle, lambda s: s.session is not None)
        assert status.session is not None
        return await with_agent_phase(handle, status.session, WAIT)

    async with asyncio.timeout(10):
        while True:
            if (session := await read()).phase == phase:
                return session
            await asyncio.sleep(0.05)


async def test_a_cold_turn_says_each_phase_from_the_slot_to_the_answer() -> None:
    turns, fakes = HeldTurns(), Holds()
    env = await time_skipping_env()
    run = run_input().model_copy(update={"idle_stop": timedelta(minutes=10)})
    async with workers(env.client, fakes, LightPlanning, real=[turns.agent_step, turns.record_message]):
        handle = await env.client.start_workflow(
            LightPlanning.run, run, id="run-interactive-phases", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            opened = await _waiting(handle, 1)
            assert opened.phase is None  # no turn runs
            await env.sleep(timedelta(minutes=11))  # the idle window gives the slot and workspace back
            await until_status(handle, lambda _: bool(fakes.of(TEARDOWN_WORKSPACE)), idle=True)
            fakes.slot_free = False
            prepare, restore, checkpoint = (fakes.hold(n) for n in (PREPARE_WORKSPACE, RESTORE_SESSION, CHECKPOINT))

            await act(handle, SessionActionType.SEND, "Plan the widget")
            await _phase(handle, SessionPhase.WAITING_FOR_SLOT)
            await handle.signal(SLOT_GRANTED, GrantedPool(pool="local"))
            await held(prepare)
            await _phase(handle, SessionPhase.PREPARING_WORKSPACE)
            prepare.release.set()
            await held(restore)
            await _phase(handle, SessionPhase.RESTORING_SESSION)
            restore.release.set()
            await asyncio.wait_for(turns.requesting.wait(), timeout=10)
            await _phase(handle, SessionPhase.REQUESTING)  # the agent step's heartbeat over the workflow's
            turns.answer.set()
            await asyncio.wait_for(turns.answering.wait(), timeout=10)
            await _phase(handle, SessionPhase.ANSWERING)
            turns.release.set()
            await held(checkpoint)  # the reply ended the turn: its checkpoint runs while the person has it back
            saving = await until_status(handle, lambda s: s.session is not None and s.session.saving)
            assert saving.session is not None
            assert (saving.session.state, saving.session.phase) == (SessionState.WAITING, None)
            checkpoint.release.set()
            answered = await _waiting(handle, 2)
            await act(handle, SessionActionType.FINISH)
            await handle.result()
        finally:
            await terminate_if_running(handle)

    assert answered.phase is None
