"""Commit plan on a plan that closes tasks (`fact.core.plan_closes`): refused under a run, then closed and recorded."""

from datetime import UTC, datetime

from fact.core.activity_contract import RECORD_STEP_OUTCOME
from fact.core.enums import OutputType, RunOutcome
from fact.core.gates import SessionActionType
from fact.core.plan_inputs import LandPlanResult
from fact.core.started_tasks import StartedRun, StartedTasks
from plan_env import Plan, Planner, _act, _start, _waiting
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env

STARTED = "gh:acme/widget#6"


async def test_a_plan_that_only_closes_tasks_is_committed_once_no_run_is_on_them_and_names_them() -> None:
    closes = [{"key": STARTED, "action": "drop", "reason": "Repeats the widget route."}]
    turns = [{"reply": "Proposed.", "output": {"close": closes}, "plan_complete": True}]
    planner, fakes = Planner(turns, [LandPlanResult()]), FakeActivities()
    at = datetime(2026, 1, 1, tzinfo=UTC)
    gated = StartedRun(task_key=STARTED, run_id="impl-1", open=True, waiting=True, created_at=at)
    planner.started = [StartedTasks(runs=[gated])]  # the first commit's check; then its run ended
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=planner.real()):
        handle = await _start(env, run_input(), "run-plan-closes")
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.COMMIT)
            assert STARTED in ((await _waiting(handle, 1)).commit_error or "")
            assert planner.order == []  # nothing landed
            await _act(handle, SessionActionType.COMMIT)
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert planner.order == ["land", "apply"]
    assert [spec.closes for spec in planner.read_started] == [[STARTED], [STARTED]]
    assert planner.applied[0].author == "Ada"  # who committed
    [tasks] = [o.data for o in result.outputs if o.output_type == OutputType.TASKS]
    assert tasks == {"created": {}, "edited": [], "closed": [STARTED]}
    assert fakes.of(RECORD_STEP_OUTCOME)[-1].outputs["tasks"]["closed"] == [STARTED]
    committed = [m.body for m in planner.messages if m.body.startswith("Committed the plan")]
    assert STARTED in committed[0]
