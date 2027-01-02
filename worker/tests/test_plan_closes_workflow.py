"""Commit plan on a plan that closes tasks (`fact.core.plan_closes`): refused under a run, then closed and recorded."""

from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from apply_proposal_env import FakeWriter, _checkouts
from fact.core.activity_contract import RECORD_STEP_OUTCOME
from fact.core.enums import OutputType, RunOutcome
from fact.core.gates import SessionActionType
from fact.core.plan_inputs import LandPlanResult
from fact.core.settings import Settings
from fact.core.started_tasks import StartedRun, StartedTasks
from fact.worker.activities import task_status
from fact.worker.activities.apply_proposal import ApplyProposalActivities
from plan_env import Chat, Planner, _act, _start, _waiting
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import issue_run_input, run_input
from temporal_env import terminate_if_running, time_skipping_env

SUBJECT, STARTED = "gh:acme/widget#5", "gh:acme/widget#6"
LATER = datetime(2100, 1, 1, tzinfo=UTC)  # long after the commit began writing


async def test_a_plan_that_only_closes_tasks_is_committed_once_no_run_is_on_them_and_names_them() -> None:
    closes = [{"key": STARTED, "action": "drop", "reason": "Repeats the widget route."}]
    turns = [{"reply": "Proposed.", "output": {"close": closes}, "plan_complete": True}]
    planner, fakes = Planner(turns, [LandPlanResult()]), FakeActivities()
    at = datetime(2026, 1, 1, tzinfo=UTC)
    gated = StartedRun(task_key=STARTED, run_id="impl-1", open=True, waiting=True, created_at=at)
    planner.started = [StartedTasks(runs=[gated])]  # the first commit's check; then its run ended
    env = await time_skipping_env()
    async with workers(env.client, fakes, Chat, real=planner.real()):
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


class HalfwayWriter(FakeWriter):
    """Its first close fails, once the session's task was edited; a run then starts on that task and the one to close."""

    def __init__(self) -> None:
        super().__init__()
        self.runs: list[StartedRun] = []
        self.closed: list[str] = []

    async def close_with(self, key: str, comment: str, marker: str, *, completed: bool = False) -> None:
        del comment, marker, completed
        if not self.runs:
            self.runs = [
                StartedRun(task_key=started, run_id=f"impl-{started[-1]}", open=True, created_at=LATER)
                for started in (SUBJECT, STARTED)
            ]
            msg = "GitHub is down"
            raise httpx.ConnectError(msg)
        self.closed.append(key)


async def test_a_retry_refused_after_a_partial_write_leaves_the_next_commit_able_to_finish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = {
        "subject": "updated",
        "edit": [{"key": SUBJECT, "ready": True}],
        "close": [{"key": STARTED, "action": "drop", "reason": "Repeats the widget route."}],
    }
    planner = Planner([{"reply": "Proposed.", "output": output, "plan_complete": True}], [LandPlanResult()] * 2)
    writer = HalfwayWriter()
    monkeypatch.setattr(task_status, "source_for", lambda *_, **__: writer)

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=StartedTasks(runs=writer.runs).model_dump(mode="json"))

    env = await time_skipping_env()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        tasks = ApplyProposalActivities(Settings(), http, checkouts=_checkouts(tmp_path, "github"))
        real = [planner.agent_step, planner.record_message, planner.land_plan]
        real += [tasks.apply_proposal, tasks.read_started_tasks]
        async with workers(env.client, FakeActivities(), Chat, real=real):
            handle = await _start(env, issue_run_input(), "run-plan-halfway")
            try:
                await _waiting(handle, 1)
                await _act(handle, SessionActionType.COMMIT)
                refused = (await _waiting(handle, 1)).commit_error or ""
                assert f"{STARTED} cannot be closed" in refused
                assert "no task was written" not in refused  # the session's task was edited
                assert writer.closed == []
                own, other = writer.runs
                writer.runs = [own, other.model_copy(update={"open": False})]  # the person stopped it
                await _act(handle, SessionActionType.COMMIT)
                result = await handle.result()
            finally:
                await terminate_if_running(handle)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert writer.closed == [STARTED]
