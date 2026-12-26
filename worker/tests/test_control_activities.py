"""Control activities: recording the run's start, waits, end and outputs through the runs API."""

from pathlib import Path

import structlog
from fact.core.activity_inputs import RecordOutputInput, RunFinishedInput, RunStartedInput
from fact.core.enums import ChangeSetState, RunEndCause, RunOutcome, StepExecutor, StepOutcome
from fact.core.run_end import RunEnd
from fact.core.run_output_keys import change_set_output
from fact.core.step_inputs import StepOutcomeInput
from fact.core.turn_timings import TIMING_EVENT, TurnStart, TurnTimings
from fact.core.types import PRRef
from fact.core.version import VERSION
from fact.worker.activities.control import ControlActivities
from fact.worker.reporting import StepReporter
from httpx import AsyncClient
from standard_harness import STANDARD

BASE = "http://test"


async def test_record_run_started_and_finished(client: AsyncClient, run_id: str) -> None:
    activities = ControlActivities(BASE, client)

    await activities.record_run_started(RunStartedInput(run_id=run_id))
    run = (await client.get(f"/api/v1/runs/{run_id}")).json()
    assert run["status"] == "running"
    assert run["started_at"] is not None

    await activities.record_run_finished(RunFinishedInput(run_id=run_id, outcome=RunOutcome.NEEDS_HUMAN))
    run = (await client.get(f"/api/v1/runs/{run_id}")).json()
    assert (run["status"], run["outcome"]) == ("finished", "needs_human")
    assert run["ended_at"] is not None
    assert run["end"] is None


async def test_record_run_finished_stores_its_end_in_run_detail(client: AsyncClient, run_id: str) -> None:
    activities = ControlActivities(BASE, client)
    end = RunEnd(stage="wait_for_ci", attempt=3, limit=2, cause=RunEndCause.OUT_OF_ATTEMPTS)

    await activities.record_run_finished(RunFinishedInput(run_id=run_id, outcome=RunOutcome.NEEDS_HUMAN, end=end))

    run = (await client.get(f"/api/v1/runs/{run_id}")).json()
    assert run["end"] == {"stage": "wait_for_ci", "attempt": 3, "limit": 2, "cause": "out_of_attempts"}


async def test_record_run_started_stores_the_manifest_in_run_detail(client: AsyncClient, run_id: str) -> None:
    activities = ControlActivities(BASE, client)

    await activities.record_run_started(RunStartedInput(run_id=run_id, manifest=STANDARD.manifest()))

    manifest = (await client.get(f"/api/v1/runs/{run_id}")).json()["manifest"]
    assert manifest == STANDARD.manifest()
    address = next(stage for stage in manifest if stage["id"] == "address")
    assert (address["place"], address["leaves_from"], address["returns_to"]) == ("alternative_path", "review", "lint")


async def test_record_run_started_records_the_pinned_version(client: AsyncClient, run_id: str) -> None:
    home = "0123456789abcdef0123456789abcdef01234567"
    config = "89abcdef0123456789abcdef0123456789abcdef"
    version = f"fedcba987654+{config}"
    activities = ControlActivities(BASE, client, home_sha=home, config_version=config)

    await activities.record_run_started(RunStartedInput(run_id=run_id, worker_version=version))

    run = (await client.get(f"/api/v1/runs/{run_id}")).json()
    recorded = (run["worker_version"], run["home_sha"], run["fact_version"], run["config_version"])
    assert recorded == (version, home, VERSION, config)


async def test_record_output_stores_the_change_set_and_its_new_state(client: AsyncClient, run_id: str) -> None:
    activities = ControlActivities(BASE, client)
    pr = PRRef(repo="Kahncode/fact", number=3, url="https://github.com/Kahncode/fact/pull/3", head_sha="abc")

    await activities.record_output(
        RecordOutputInput(run_id=run_id, output=change_set_output([pr], ChangeSetState.OPEN))
    )
    merged = change_set_output([pr], ChangeSetState.MERGED)
    await activities.record_output(RecordOutputInput(run_id=run_id, output=merged))

    (output,) = (await client.get(f"/api/v1/runs/{run_id}/outputs")).json()
    assert (output["key"], output["state"], output["url"]) == ("change_set", "merged", pr.url)
    assert [PRRef.model_validate(p) for p in output["data"]["prs"]] == [pr]


async def test_an_interactive_turns_timings_join_its_step_outputs_and_are_logged_once(
    client: AsyncClient, run_id: str, tmp_path: Path
) -> None:
    reporter = StepReporter(BASE, client, log_dir=tmp_path)
    async with reporter.step(run_id, "plan", StepExecutor.AGENT, 1) as step:
        step.finish(StepOutcome.PASSED, "turn", {"status": "done"})
    assert step.step_id is not None
    timings = TurnTimings(
        start_type=TurnStart.WARM, agent_start_ms=300, first_token_ms=900, model_ms=4000, total_ms=6100
    )
    spec = StepOutcomeInput(
        run_id=run_id, step_id=step.step_id, outputs={"status": "done"}, timings=timings, project="widget"
    )

    with structlog.testing.capture_logs() as logs:
        await ControlActivities(BASE, client).record_step_outcome(spec)

    (row,) = (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"]
    recorded = {"start_type": "warm", "agent_start_ms": 300, "first_token_ms": 900, "model_ms": 4000, "total_ms": 6100}
    assert row["outputs"] == {"status": "done", "timings": recorded}
    (event,) = [e for e in logs if e["event"] == TIMING_EVENT]
    assert {k: event[k] for k in recorded} == recorded  # the same numbers as the step's
    assert event["project"] == "widget"
