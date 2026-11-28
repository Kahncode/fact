"""Project `Script` steps: the `script_step` activity on a local runner, and the step type in a faked workflow."""

from pathlib import Path

import pytest
from fact.core.activity_contract import NOTIFY, OPEN_CHANGE_SET, RECORD_OUTPUT, ScriptStepInput
from fact.core.enums import NotificationKind, OutputKind, RunOutcome, StepOutcome
from fact.core.settings import Settings
from fact.core.types import RunResult, WorkspaceHandle
from fact.worker.activities.script import ScriptActivities
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from httpx import AsyncClient
from script_workflows import DescribedByAScript, Scripted
from standard_env import WORKFLOW_QUEUE
from standard_harness import FakeActivities, workers
from standard_inputs import run_input
from temporal_env import time_skipping_env
from temporalio.testing import ActivityEnvironment

GREET = """
import json, os, sys
data = json.load(open(os.environ["FACT_INPUT"]))
print("greeting", data["name"])
print("a warning", file=sys.stderr)
with open(os.environ["FACT_EVENTS"], "a") as events:
    events.write(json.dumps({"output": {"kind": "deployment", "url": "https://preview.example/" + data["name"]}}) + "\\n")
    events.write(json.dumps({"notify": {"title": "Preview is up"}}) + "\\n")
text = "hello " + data["name"]
json.dump({"text": text, "length": len(text)}, open(os.environ["FACT_RESULT"], "w"))
"""
DESCRIBE = """
import json, os
facts = json.load(open(os.environ["FACT_INPUT"]))
body = "Done for " + facts["task"]["key"] + ": " + facts["summary"]
json.dump({"title": "docs: " + facts["task"]["title"], "body": body}, open(os.environ["FACT_RESULT"], "w"))
"""


@pytest.fixture
def clone(settings: Settings, run_id: str) -> Path:
    """Make the run's clone, as `FakeActivities.prepare_workspace` names it, holding `.fact/steps/`."""
    path = settings.workspaces_dir / run_id / "widget"
    (path / ".fact" / "steps").mkdir(parents=True)
    return path


@pytest.fixture
def scripts(settings: Settings, client: AsyncClient, tmp_path: Path) -> ScriptActivities:
    return ScriptActivities(LocalRunner(settings), StepReporter("http://test", client, log_dir=tmp_path / "logs"))


async def _log(client: AsyncClient, run_id: str, stage_id: str) -> str:
    steps = (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"]
    (step,) = [s for s in steps if s["stage_id"] == stage_id]
    return (await client.get(f"/api/v1/artifacts/{step['log_ref']}")).text


@pytest.mark.parametrize(
    ("code", "outcome"),
    [(0, StepOutcome.PASSED), (2, StepOutcome.NEEDS_HUMAN), (1, StepOutcome.FAILED_ERROR)],
)
async def test_the_exit_code_is_the_outcome(
    scripts: ScriptActivities, settings: Settings, run_id: str, code: int, outcome: StepOutcome
) -> None:
    root = settings.workspaces_dir / run_id
    root.mkdir(parents=True)
    handle = WorkspaceHandle(run_id=run_id, root=str(root), task_queue="sandbox")  # no checkout
    spec = ScriptStepInput(
        run_id=run_id,
        stage_id="deploy",
        attempt=1,
        handle=handle,
        argv=["python", "-c", f"print('bye'); raise SystemExit({code})"],
        wants_result=False,
    )
    result = await ActivityEnvironment().run(scripts.script_step, spec)
    assert result.outcome == outcome
    assert result.outputs["exit_code"] == code


async def test_a_script_gets_its_input_returns_its_output_and_records_outputs(
    scripts: ScriptActivities, settings: Settings, client: AsyncClient, run_id: str, clone: Path
) -> None:
    (clone / ".fact" / "steps" / "greet.py").write_text(GREET, encoding="utf-8")
    fakes = FakeActivities(workspaces=str(settings.workspaces_dir))
    env = await time_skipping_env()
    async with workers(env.client, fakes, Scripted, real=[scripts.script_step]):
        result = await env.client.execute_workflow(
            Scripted.run, run_input(run_id), id="run-scripted", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )

    assert result.outcome == RunOutcome.SUCCEEDED
    assert result.summary == "hello widget (12)"  # the result, as the `Reply` model
    (recorded,) = fakes.of(RECORD_OUTPUT)
    assert (recorded.output.kind, recorded.output.url) == (OutputKind.DEPLOYMENT, "https://preview.example/widget")
    assert [o.key for o in result.outputs] == ["deployment"]
    notices = [n.title for n in fakes.of(NOTIFY) if n.kind == NotificationKind.STEP_NOTICE]
    assert notices == ["Preview is up"]
    log = await _log(client, run_id, "greet")
    assert "greeting widget" in log
    assert "a warning" in log


async def test_a_result_that_does_not_match_the_output_fails_the_run(
    scripts: ScriptActivities, settings: Settings, run_id: str, clone: Path
) -> None:
    wrong = 'import json, os\njson.dump({"text": "hi"}, open(os.environ["FACT_RESULT"], "w"))\n'
    (clone / ".fact" / "steps" / "greet.py").write_text(wrong, encoding="utf-8")
    fakes = FakeActivities(workspaces=str(settings.workspaces_dir))
    env = await time_skipping_env()
    async with workers(env.client, fakes, Scripted, real=[scripts.script_step]):
        result = await env.client.execute_workflow(
            Scripted.run, run_input(run_id), id="run-wrong", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )

    assert result.outcome == RunOutcome.FAILED
    assert "does not match Reply" in result.summary


async def test_a_script_in_the_describe_slot_writes_the_pr_title_and_body(
    scripts: ScriptActivities, settings: Settings, run_id: str, clone: Path
) -> None:
    (clone / ".fact" / "steps" / "describe.py").write_text(DESCRIBE, encoding="utf-8")
    fakes = FakeActivities(workspaces=str(settings.workspaces_dir))
    env = await time_skipping_env()
    async with workers(env.client, fakes, DescribedByAScript, real=[scripts.script_step]):
        result = await env.client.execute_workflow(
            DescribedByAScript.run,
            run_input(run_id),
            id="run-described",
            task_queue=WORKFLOW_QUEUE,
            result_type=RunResult,
        )

    assert result.outcome == RunOutcome.SUCCEEDED
    (opened,) = fakes.of(OPEN_CHANGE_SET)
    assert (opened.title, opened.body) == ("docs: Add a widget", "Done for task:M1-99: implement done")
    assert "describe" in [s.id for s in DescribedByAScript.stage_manifest]
