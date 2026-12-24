"""A runner configuration error: the run's pool is paused, the run waits for a slot, and what raised it runs again."""

import pytest
from fact.core.activity_contract import (
    AGENT_STEP,
    PAUSE_MISCONFIGURED_POOL,
    RECORD_RUN_SLOT,
    SAVE_SESSION,
    TEARDOWN_WORKSPACE,
)
from fact.core.conversation import AuthorType
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.gates import SLOT_GRANTED, SessionActionType
from fact.core.harness_protocol import MISSING_SECRETS_OUTPUT, SESSION_END_OUTPUT
from fact.core.slot_grants import GrantedPool
from fact.core.step_inputs import AgentStepInput
from fact.core.types import RunResult, StepResult
from gate_harness import until_status
from interactive_env import Turns, _act, _waiting
from interactive_workflows import LightPlanning
from lifecycle_workflows import NeedsADeployKey, WritesOnly
from standard_env import RUNNER_QUEUE, WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import started_standard, workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity

MACHINE = RUNNER_QUEUE.removeprefix("runner-local-")
KEY = "ZAI_KEY_FOR_THIS_TEST"
MISSING = StepResult(
    outcome=StepOutcome.FAILED_ERROR,
    summary="the session could not start",
    outputs={SESSION_END_OUTPUT: "credential_error", MISSING_SECRETS_OUTPUT: [KEY]},
)
REFUSED = StepResult(
    outcome=StepOutcome.FAILED_ERROR,
    summary="401: the token has expired",
    session_id="s-1",
    outputs={SESSION_END_OUTPUT: "credential_error"},
)


@pytest.mark.parametrize(
    ("ended", "said", "resumed"),
    [(MISSING, KEY, None), (REFUSED, "401: the token has expired", "s-1")],
    ids=["missing", "refused"],
)
async def test_a_session_the_machine_cannot_sign_in_pauses_the_pool_and_goes_on_once_resumed(
    ended: StepResult, said: str, resumed: str | None
) -> None:
    fakes = FakeActivities(implement_script=[ended, ended], slot_free=False)  # still not fixed at the first resume
    async with started_standard(fakes, f"run-{said[:3]}", workflow_cls=WritesOnly) as (_, handle):
        for sessions in (1, 2):
            await until_status(
                handle,
                lambda s, n=sessions: (s.waiting or "").startswith("held: ") and len(fakes.of(AGENT_STEP)) == n,
                idle=True,
            )
            await handle.signal(
                SLOT_GRANTED, GrantedPool(pool="local")
            )  # a person fixed the machine and resumed the pool
        result = await handle.result()

    assert (
        result.outcome == RunOutcome.NOTHING_TO_DO
    )  # its own end, as when nothing went wrong: the fakes commit nothing
    pauses = fakes.of(PAUSE_MISCONFIGURED_POOL)
    assert [(p.stage_id, p.machine) for p in pauses] == [("implement", MACHINE)] * 2
    assert said in pauses[0].reason
    assert "fact runner configure" in pauses[0].reason
    assert [s.resume_session_id for s in fakes.of(AGENT_STEP)] == [None, resumed, resumed]
    assert [s.ask for s in fakes.of(RECORD_RUN_SLOT)] == [False, True] * 2  # it waited without its slot
    assert len(fakes.of(TEARDOWN_WORKSPACE)) == 3  # noqa: PLR2004 - each wait's, then the run's end
    assert len(fakes.of(SAVE_SESSION)) == (2 if resumed else 0)


async def test_a_workflows_own_subclass_pauses_the_pool_and_steps_runs_again() -> None:
    fakes = FakeActivities(slot_free=False)
    async with started_standard(fakes, "run-own-error", workflow_cls=NeedsADeployKey) as (_, handle):
        await until_status(handle, lambda s: s.waiting == "held: no deploy key: copy it to ~/.ssh/deploy", idle=True)
        await handle.signal(SLOT_GRANTED, GrantedPool(pool="local"))
        result = await handle.result()

    assert (
        result.outcome == RunOutcome.NOTHING_TO_DO
    )  # its own end, as when nothing went wrong: the fakes commit nothing
    (pause,) = fakes.of(PAUSE_MISCONFIGURED_POOL)
    assert (pause.machine, pause.reason) == (MACHINE, "no deploy key: copy it to ~/.ssh/deploy")
    assert len(fakes.of(AGENT_STEP)) == 2  # noqa: PLR2004 - `steps()` from its start


class LackingFirst(Turns):
    """The opening turn's harness cannot sign in; the turns after it answer."""

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        if not self.specs:
            self.specs.append(spec)
            return MISSING
        return await super().agent_step(spec)


async def test_a_chat_pauses_the_pool_but_tells_its_person_and_goes_on() -> None:
    turns, fakes = LackingFirst(), FakeActivities(slot_free=False)
    env = await time_skipping_env()
    async with workers(env.client, fakes, LightPlanning, real=[turns.agent_step, turns.record_message]):
        handle = await env.client.start_workflow(
            LightPlanning.run, run_input(), id="run-chat-lacking", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.SEND, "Try again")
            await _waiting(handle, 2)
        finally:
            await terminate_if_running(handle)

    assert [KEY in p.reason for p in fakes.of(PAUSE_MISCONFIGURED_POOL)] == [True]
    assert (turns.messages[0].author_type, MISSING.summary in turns.messages[0].body) == (AuthorType.FACT, True)
