"""Control activities: recording the run's start, waits, end and outputs through the runs API."""

from fact.core.activity_contract import RecordOutputInput, RunFinishedInput, RunStartedInput, RunWaitingInput
from fact.core.enums import ChangeSetState, RunOutcome
from fact.core.types import PRRef, change_set_output
from fact.core.version import VERSION
from fact.worker.activities.control import ControlActivities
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


async def test_record_run_started_stores_the_manifest_in_run_detail(client: AsyncClient, run_id: str) -> None:
    activities = ControlActivities(BASE, client)

    await activities.record_run_started(RunStartedInput(run_id=run_id, manifest=STANDARD.manifest()))

    manifest = (await client.get(f"/api/v1/runs/{run_id}")).json()["manifest"]
    assert manifest == STANDARD.manifest()
    assert {"id": "checks", "label": "Lint and test", "kind": "shell", "loops_to": "implement"} in manifest


async def test_record_run_waiting_and_running_again(client: AsyncClient, run_id: str) -> None:
    activities = ControlActivities(BASE, client)
    await activities.record_run_started(RunStartedInput(run_id=run_id))

    await activities.record_run_waiting(RunWaitingInput(run_id=run_id, waiting=True, reason="usage limit until 15:00"))
    assert (await client.get(f"/api/v1/runs/{run_id}")).json()["status"] == "waiting"
    await activities.record_run_waiting(RunWaitingInput(run_id=run_id, waiting=False))
    assert (await client.get(f"/api/v1/runs/{run_id}")).json()["status"] == "running"


async def test_record_run_started_records_the_pinned_version(client: AsyncClient, run_id: str) -> None:
    home = "0123456789abcdef0123456789abcdef01234567"  # pragma: allowlist secret
    config = "89abcdef0123456789abcdef0123456789abcdef"  # pragma: allowlist secret
    version = f"fedcba987654+{config}"
    activities = ControlActivities(BASE, client, home_sha=home, config_version=config)

    await activities.record_run_started(RunStartedInput(run_id=run_id, worker_version=version))

    run = (await client.get(f"/api/v1/runs/{run_id}")).json()
    recorded = (run["worker_version"], run["home_sha"], run["fact_version"], run["config_version"])
    assert recorded == (version, home, VERSION, config)


async def test_record_output_stores_the_change_set_and_its_new_state(client: AsyncClient, run_id: str) -> None:
    activities = ControlActivities(BASE, client)
    pr = PRRef(repo="o/r", number=3, url="https://github.com/o/r/pull/3", head_sha="abc")

    await activities.record_output(
        RecordOutputInput(run_id=run_id, output=change_set_output([pr], ChangeSetState.OPEN))
    )
    merged = change_set_output([pr], ChangeSetState.MERGED)
    await activities.record_output(RecordOutputInput(run_id=run_id, output=merged))

    (output,) = (await client.get(f"/api/v1/runs/{run_id}/outputs")).json()
    assert (output["key"], output["state"], output["url"]) == ("change_set", "merged", pr.url)
    assert [PRRef.model_validate(p) for p in output["data"]["prs"]] == [pr]
