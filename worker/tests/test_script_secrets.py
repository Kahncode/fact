"""The secrets a `Script` step names: its command alone gets them, and a machine without one is not set up for it."""

import json
from pathlib import Path

import pytest
from fact.core.activity_contract import PAUSE_MISCONFIGURED_POOL
from fact.core.enums import StepOutcome
from fact.core.gates import SLOT_GRANTED
from fact.core.settings import Settings
from fact.core.slot_grants import GrantedPool
from fact.core.step_inputs import ScriptStepInput
from fact.core.types import SUMMARY_MAX_BYTES, RunResult, WorkspaceHandle
from fact.sdk import secret
from fact.worker.activities.script import ScriptActivities
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from gate_harness import until_status
from httpx import AsyncClient
from script_workflows import SCRIPT_SECRET, ReadsWithASecret
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio.testing import ActivityEnvironment

VALUE = "held-value-no-one-may-see"


@pytest.fixture
def held() -> dict[str, str]:
    """Return what the runner's pool supplies: a test adds the secret."""
    return {}


@pytest.fixture
def scripts(settings: Settings, client: AsyncClient, tmp_path: Path, held: dict[str, str]) -> ScriptActivities:
    reporter = StepReporter("http://test", client, log_dir=tmp_path / "logs")
    return ScriptActivities(LocalRunner(settings), reporter, lambda: held)


async def test_a_script_reads_its_secret_which_nothing_stores_but_by_name(
    scripts: ScriptActivities, settings: Settings, client: AsyncClient, run_id: str, held: dict[str, str]
) -> None:
    held[SCRIPT_SECRET] = VALUE
    fakes = FakeActivities(workspaces=str(settings.workspaces_dir))
    env = await time_skipping_env()
    async with workers(env.client, fakes, ReadsWithASecret, real=[scripts.script_step]):
        handle = await env.client.start_workflow(
            ReadsWithASecret.run, run_input(run_id), id="run-secret", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        result = await handle.result()
        history = await handle.fetch_history()

    assert result.summary == f"[scrubbed] ({len(VALUE)})"  # the command had it; its result came back scrubbed
    payloads = [
        payload.data.decode("utf-8", errors="replace")
        for event in history.events
        for payload in (
            *event.activity_task_scheduled_event_attributes.input.payloads,
            *event.activity_task_completed_event_attributes.result.payloads,
            *event.workflow_execution_completed_event_attributes.result.payloads,
        )
    ]
    assert any(SCRIPT_SECRET in text for text in payloads)
    assert not any(VALUE in text for text in payloads)
    run = (await client.get(f"/api/v1/runs/{run_id}")).json()
    (step,) = [s for s in run["steps"] if s["stage_id"] == "usage"]
    assert step["inputs"]["env"] == {"TOKEN": {"secret": SCRIPT_SECRET}, "REGION": "eu"}
    assert VALUE not in json.dumps(run)
    log = (await client.get(f"/api/v1/artifacts/{step['log_ref']}")).text
    assert "token [scrubbed]" in log
    assert VALUE not in log


async def test_a_secret_the_machine_lacks_pauses_the_pool_and_the_step_runs_once_it_is_there(
    scripts: ScriptActivities, settings: Settings, client: AsyncClient, run_id: str, held: dict[str, str]
) -> None:
    fakes = FakeActivities(workspaces=str(settings.workspaces_dir), slot_free=False)
    env = await time_skipping_env()
    async with workers(env.client, fakes, ReadsWithASecret, real=[scripts.script_step]):
        handle = await env.client.start_workflow(
            ReadsWithASecret.run, run_input(run_id), id="run-lacking", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await until_status(handle, lambda s: (s.waiting or "").startswith("held: "), idle=True)
            run = (await client.get(f"/api/v1/runs/{run_id}")).json()
            held[SCRIPT_SECRET] = VALUE  # a person set it and resumed the pool
            await handle.signal(SLOT_GRANTED, GrantedPool(pool="local"))
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    (pause,) = fakes.of(PAUSE_MISCONFIGURED_POOL)
    assert pause.stage_id == "usage"
    assert f"step usage needs {SCRIPT_SECRET}" in pause.reason
    (step,) = [s for s in run["steps"] if s["stage_id"] == "usage"]
    assert "exit_code" not in step["outputs"]  # its command never started
    assert result.summary == f"[scrubbed] ({len(VALUE)})"


# the summary keeps the output's last bytes, and pydantic's error the ends of a long value: each cuts through the secret
PRINTS = f"import os; print(os.environ['TOKEN'] + 'x' * {SUMMARY_MAX_BYTES - 30}); raise SystemExit(1)"
RECORDS = (
    "import json, os; event = {'notify': {'body': 'x' * 10 + os.environ['TOKEN'] * 3}};"
    " open(os.environ['FACT_EVENTS'], 'w').write(json.dumps(event))"
)


@pytest.mark.parametrize("code", [PRINTS, RECORDS], ids=["output", "event"])
async def test_a_failed_scripts_summary_never_holds_part_of_a_secret(
    scripts: ScriptActivities, tmp_path: Path, run_id: str, held: dict[str, str], code: str
) -> None:
    held[SCRIPT_SECRET] = VALUE
    spec = ScriptStepInput(
        run_id=run_id,
        stage_id="usage",
        attempt=1,
        project="acme",
        task=run_input(run_id).task,
        argv=["python", "-c", code],
        handle=WorkspaceHandle(run_id=run_id, root=str(tmp_path), task_queue="sandbox"),
        env={"TOKEN": secret(SCRIPT_SECRET)},
        wants_result=False,
    )

    result = await ActivityEnvironment().run(scripts.script_step, spec)

    assert result.outcome == StepOutcome.FAILED_ERROR
    pieces = [VALUE[i : i + 6] for i in range(len(VALUE) - 5)]
    assert [piece for piece in pieces if piece in result.summary] == []
