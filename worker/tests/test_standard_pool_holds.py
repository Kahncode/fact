"""`Standard` and a paused pool: a run going on stops at its next runner step, and a refused session waits and resumes."""

from fact.core.activity_contract import (
    AGENT_STEP,
    LABEL_CHANGE_SET,
    MERGE_CHANGE_SET,
    PREPARE_WORKSPACE,
    READ_POOL_HOLD,
    RECORD_RUN_SLOT,
    SAVE_SESSION,
    SHELL_STEP,
    TEARDOWN_WORKSPACE,
    WAIT_FOR_CI,
    WAIT_FOR_REVIEW,
    runner_queue,
)
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.gates import SLOT_GRANTED
from fact.core.harness_protocol import SESSION_END_OUTPUT
from fact.core.pool_pause import RunHold
from fact.core.slot_grants import GrantedPool
from fact.core.types import RunResult, StepResult
from fact.sdk.pool_holds import LIMIT_RESUMED, LIMIT_WAIT
from gate_harness import until_status
from standard_env import OPTIONS, POOL_QUEUE, WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import STANDARD, run_standard, started_standard, workers
from standard_inputs import run_input
from standard_variants import Reviewed
from temporal_env import terminate_if_running, time_skipping_env
from temporalio.api.enums.v1 import EventType
from temporalio.worker import Worker

SPARE_QUEUE = runner_queue("spare")
HOLD = RunHold(pool="acme/local", paused_until=None, detail="pool acme/local is paused by person ada until resumed")


async def test_a_pause_during_a_session_holds_the_next_runner_step_without_slot_or_workspace_across_a_restart() -> None:
    fakes = FakeActivities(pool_holds=[None, HOLD], slot_free=False)  # paused while `implement` runs
    env = await time_skipping_env()
    async with workers(env.client, fakes, STANDARD, cached=False):
        handle = await env.client.start_workflow(
            STANDARD.run, run_input(), id="run-held", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await until_status(handle, lambda s: s.waiting == f"held: {HOLD.detail}", idle=True)
        except BaseException:
            await terminate_if_running(handle)
            raise
    try:
        names = [n for n, _ in fakes.calls]
        held = len(names) - names[::-1].index(READ_POOL_HOLD)
        assert [s.prompt_name for s in fakes.of(AGENT_STEP)] == ["implement"]  # the running session finished
        assert not {AGENT_STEP, SHELL_STEP} & set(names[held:])  # the next runner step did not start
        assert TEARDOWN_WORKSPACE in names[held:]  # no workspace
        assert [s.ask for s in fakes.of(RECORD_RUN_SLOT)] == [False, True]  # no slot: it asks for one

        # another pool takes the run: no worker runs, the grant waits in the history
        await handle.signal(SLOT_GRANTED, GrantedPool(pool="spare"))
        spare = Worker(env.client, task_queue=SPARE_QUEUE, activities=[fakes.prepare_workspace], **OPTIONS)
        async with spare, workers(env.client, fakes, STANDARD):  # a new worker replays the run
            result = await handle.result()
    finally:
        await terminate_if_running(handle)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert [s.run_id for s in fakes.of(PREPARE_WORKSPACE)] == ["run-1"] * 2  # a fresh workspace after the hold
    assert [q for n, q in fakes.queues if n == PREPARE_WORKSPACE] == [POOL_QUEUE, SPARE_QUEUE]  # on the granted pool


async def test_a_restart_during_a_pause_runs_no_runner_step_until_its_slot_is_granted() -> None:
    fakes = FakeActivities(pool_holds=[HOLD], slot_free=False)
    restart = run_input().model_copy(update={"starts_without_slot": True})
    async with started_standard(fakes, "run-restart", restart) as (_, handle):
        await until_status(handle, lambda s: s.waiting == f"held: {HOLD.detail}", idle=True)
        waiting = {n for n, _ in fakes.calls}
        await handle.signal(SLOT_GRANTED, GrantedPool(pool="local"))
        result = await handle.result()

    assert not {PREPARE_WORKSPACE, AGENT_STEP, SHELL_STEP} & waiting
    # it withdraws its start's request, granted or not, before it asks as a held run does
    assert [s.ask for s in fakes.of(RECORD_RUN_SLOT)] == [False, True]
    assert result.outcome == RunOutcome.SUCCEEDED


async def test_a_held_run_still_sees_its_review_and_ci_and_merges() -> None:
    fakes = FakeActivities(review_script=["approved"], pool_held_from=(LABEL_CHANGE_SET, HOLD))  # paused at the review
    result, _ = await run_standard(fakes, "run-held-merges", workflow_cls=Reviewed)
    names = [n for n, _ in fakes.calls]
    after_approval = names[names.index(WAIT_FOR_REVIEW) :]
    assert after_approval.index(WAIT_FOR_CI) < after_approval.index(MERGE_CHANGE_SET)  # CI seen, then merged
    assert result.outcome == RunOutcome.SUCCEEDED


REFUSED = StepResult(
    outcome=StepOutcome.FAILED_ERROR,
    summary="the usage limit refused the session",
    session_id="s-1",
    outputs={SESSION_END_OUTPUT: "rate_limited"},
)


async def test_a_refused_session_waits_for_the_reset_and_resumes_counting_no_failure() -> None:
    failed = StepResult(outcome=StepOutcome.FAILED_ERROR, summary="no answer", session_id="s-1")
    fakes = FakeActivities(implement_script=[REFUSED, REFUSED, failed])  # then it passes: its one error retry
    async with started_standard(fakes, "run-refused") as (env, handle):
        started = await env.get_current_time()
        result = await handle.result()
        waited = await env.get_current_time() - started

    assert result.outcome == RunOutcome.SUCCEEDED
    implement = [s for s in fakes.of(AGENT_STEP) if s.prompt_name == "implement"]
    assert [(s.resume_session_id, s.context) for s in implement[1:3]] == [("s-1", LIMIT_RESUMED)] * 2
    # refused twice, failed once and tried again: the refusals took no error retry
    assert [s.resume_session_id for s in implement] == [None, "s-1", "s-1", "s-1"]
    assert [s.session_id for s in fakes.of(SAVE_SESSION)] == ["s-1", "s-1"]  # saved for each wait, then put back
    assert waited >= 2 * LIMIT_WAIT  # no reset given: an hour each


async def test_a_refused_session_resumes_at_once_on_another_pool_that_takes_the_run() -> None:
    fakes = FakeActivities(implement_script=[REFUSED], slot_grants=[GrantedPool(pool="spare")])
    env = await time_skipping_env()
    async with Worker(env.client, task_queue=SPARE_QUEUE, activities=[fakes.prepare_workspace], **OPTIONS):
        result, history = await run_standard(fakes, "run-refused-moves")

    assert result.outcome == RunOutcome.SUCCEEDED
    assert [q for n, q in fakes.queues if n == PREPARE_WORKSPACE] == [POOL_QUEUE, SPARE_QUEUE]
    implement = [s for s in fakes.of(AGENT_STEP) if s.prompt_name == "implement"]
    assert [s.resume_session_id for s in implement] == [None, "s-1"]
    # It never waited for the refusing account's reset, a timer. The server's clock cannot tell: once the run ends it is
    # free to skip to the timeout of an activity long completed (an agent step's is 65 minutes) before a test reads it.
    assert not [e for e in history.events if e.event_type == EventType.EVENT_TYPE_TIMER_STARTED]
