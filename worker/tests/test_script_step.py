"""Project `Script` steps: the `script_step` activity on a local runner, and the step type in a faked workflow."""

import json
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest
from fact.core.activity_contract import NOTIFY, OPEN_CHANGE_SET, PREPARE_WORKSPACE, RECORD_OUTPUT, SCRIPT_STEP
from fact.core.enums import NotificationType, OutputType, RunOutcome, StepOutcome
from fact.core.settings import Settings
from fact.core.step_inputs import ScriptStepInput
from fact.core.types import RunResult, StepResult, WorkspaceHandle
from fact.sdk.script import REPORT_SLACK
from fact.worker.activities.control import ControlActivities
from fact.worker.activities.script import ScriptActivities
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from httpx import AsyncClient
from script_workflows import DescribedByAScript, RunnerOnly, ScriptContext, Scripted, ScriptedWithoutACheckout
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import KEY, REPO, run_input
from temporal_env import time_skipping_env
from temporalio import activity
from temporalio.testing import ActivityEnvironment

GREET = """
import json, os, sys
data = json.load(open(os.environ["FACT_INPUT"]))
NOTICE = {"title": "Preview is up", "severity": "warning", "icon": "time"}
NOTICE["chat"] = {"label": "Plan it", "message": "Plan the preview."}
print("greeting", data["name"])
print("a warning", file=sys.stderr)
with open(os.environ["FACT_EVENTS"], "a") as events:
    events.write(json.dumps({"output": {"output_type": "deployment", "url": "https://preview.example/" + data["name"]}}) + "\\n")
    events.write(json.dumps({"notify": NOTICE}) + "\\n")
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


async def _step(client: AsyncClient, run_id: str, stage_id: str) -> dict:
    steps = (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"]
    (step,) = [s for s in steps if s["stage_id"] == stage_id]
    return step


async def _log(client: AsyncClient, run_id: str, stage_id: str) -> str:
    step = await _step(client, run_id, stage_id)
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
        project="acme",
        task=run_input(run_id).task,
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
    assert (recorded.output.output_type, recorded.output.url) == (
        OutputType.DEPLOYMENT,
        "https://preview.example/widget",
    )
    assert [o.key for o in result.outputs] == ["deployment"]
    (notice,) = [n for n in fakes.of(NOTIFY) if n.notification_type == NotificationType.STEP_NOTICE]
    assert (notice.title, notice.severity, notice.icon) == ("Preview is up", "warning", "time")
    assert notice.chat.model_dump() == {"label": "Plan it", "message": "Plan the preview."}
    log = await _log(client, run_id, "greet")
    assert "greeting widget" in log
    assert "a warning" in log
    inputs = (await _step(client, run_id, "greet"))["inputs"]  # the step's Inputs, on its row
    assert inputs["input"] == {"name": "widget"}
    assert inputs["argv"] == ["python", ".fact/steps/greet.py"]


async def test_a_result_that_does_not_match_the_output_fails_the_run_and_its_step(
    scripts: ScriptActivities, settings: Settings, client: AsyncClient, run_id: str, clone: Path
) -> None:
    wrong = 'import json, os\njson.dump({"text": "hi"}, open(os.environ["FACT_RESULT"], "w"))\n'
    (clone / ".fact" / "steps" / "greet.py").write_text(wrong, encoding="utf-8")
    fakes = FakeActivities(workspaces=str(settings.workspaces_dir))
    control = ControlActivities("http://test", client)
    env = await time_skipping_env()
    async with workers(env.client, fakes, Scripted, real=[scripts.script_step, control.record_step_outcome]):
        result = await env.client.execute_workflow(
            Scripted.run, run_input(run_id), id="run-wrong", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )

    assert result.outcome == RunOutcome.FAILED
    assert "does not match Reply" in result.summary
    step = await _step(client, run_id, "greet")
    assert step["outcome"] == StepOutcome.FAILED_ERROR  # the record too, not only the workflow's copy
    assert "does not match Reply" in step["outputs"]["error"]


async def test_a_script_without_a_checkout_runs_in_its_folder_and_the_workspace_is_prepared_once(
    scripts: ScriptActivities, settings: Settings, run_id: str, clone: Path
) -> None:
    (clone / ".fact" / "steps" / "greet.py").write_text(GREET, encoding="utf-8")
    fakes = FakeActivities(workspaces=str(settings.workspaces_dir))
    env = await time_skipping_env()
    async with workers(env.client, fakes, ScriptedWithoutACheckout, real=[scripts.script_step]):
        result = await env.client.execute_workflow(
            ScriptedWithoutACheckout.run,
            run_input(run_id),
            id="run-no-checkout",
            task_queue=WORKFLOW_QUEUE,
            result_type=RunResult,
        )

    assert result.outcome == RunOutcome.SUCCEEDED
    cwd, text = result.summary.split("|")
    assert Path(cwd) == (settings.workspaces_dir / run_id / ".fact-steps" / "where-1").resolve()
    assert text == "hello widget"
    (prepared,) = fakes.of(PREPARE_WORKSPACE)  # once, with the checkout the later step needs
    assert prepared.repos
    assert [s.id for s in ScriptedWithoutACheckout.stage_manifest] == [
        "prepare",
        "where",
        "setup",
        "checkpoint",
        "greet",
    ]


async def test_a_script_with_no_input_gets_the_run_context_from_the_framework(
    scripts: ScriptActivities, settings: Settings, run_id: str
) -> None:
    run = run_input(run_id)
    task = run.task.model_copy(
        update={"labels": ["type:feature", "area:ui"], "body": "Make a widget.", "acceptance_criteria": ["It spins"]}
    )
    fakes = FakeActivities(workspaces=str(settings.workspaces_dir))
    env = await time_skipping_env()
    async with workers(env.client, fakes, ScriptContext, real=[scripts.script_step]):
        result = await env.client.execute_workflow(
            ScriptContext.run,
            run.model_copy(update={"task": task}),
            id="run-script-context",
            task_queue=WORKFLOW_QUEUE,
            result_type=RunResult,
        )

    assert json.loads(result.summary) == {  # the run made no output: it ends `nothing_to_do`, with this summary
        "run_id": run_id,
        "stage_id": "context",
        "attempt": 1,
        "project": "acme",
        "task": {
            "key": KEY,
            "title": "Add a widget",
            "labels": ["type:feature", "area:ui"],
            "body": "Make a widget.",
            "acceptance_criteria": ["It spins"],
        },
        "dry": False,
    }


async def test_a_runner_only_workflow_prepares_no_checkout_and_max_duration_is_the_limit(
    settings: Settings, run_id: str
) -> None:
    seen: list[tuple[ScriptStepInput, timedelta | None]] = []

    @activity.defn(name=SCRIPT_STEP)
    async def script_step(spec: ScriptStepInput) -> StepResult:
        seen.append((spec, activity.info().start_to_close_timeout))
        return StepResult(outcome=StepOutcome.PASSED, outputs={"result": {"cwd": "/somewhere"}})

    fakes = FakeActivities(workspaces=str(settings.workspaces_dir))
    env = await time_skipping_env()
    async with workers(env.client, fakes, RunnerOnly, real=[script_step]):
        result = await env.client.execute_workflow(
            RunnerOnly.run, run_input(run_id), id="run-runner-only", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )

    assert result.summary == "/somewhere"
    ((spec, limit),) = seen
    assert (spec.repo, spec.timeout_s, limit) == (None, 90.0, timedelta(seconds=90) + REPORT_SLACK)
    (prepared,) = fakes.of(PREPARE_WORKSPACE)
    assert prepared.repos == []
    assert [s.id for s in RunnerOnly.stage_manifest] == ["prepare", "where"]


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
    assert (opened.title, opened.body) == ("docs: Add a widget", "Done for fact:acme/widget: implement done")
    assert "describe" in [s.id for s in DescribedByAScript.stage_manifest]


GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]


def _git_repo(path: Path) -> None:
    subprocess.run([*GIT, "init", "-q", "-b", "fact/x", str(path)], check=True)  # noqa: S603
    subprocess.run([*GIT, "-C", str(path), "commit", "-q", "--allow-empty", "-m", "base"], check=True)  # noqa: S603


async def test_a_read_only_script_that_commits_gets_a_warning_on_its_step(
    scripts: ScriptActivities, clone: Path, client: AsyncClient, run_id: str
) -> None:
    _git_repo(clone)
    commit = f"import subprocess; subprocess.run({[*GIT, 'commit', '-q', '--allow-empty', '-m', 'oops']!r}, check=True)"
    handle = WorkspaceHandle(run_id=run_id, root=str(clone.parent), task_queue="sandbox", repos={REPO: str(clone)})
    spec = ScriptStepInput(
        run_id=run_id,
        stage_id="audit",
        attempt=1,
        project="acme",
        task=run_input(run_id).task,
        handle=handle,
        argv=["python", "-c", commit],
        repo=REPO,
        wants_result=False,
        writes=False,
    )

    result = await ActivityEnvironment().run(scripts.script_step, spec)

    assert result.outcome == StepOutcome.PASSED
    assert "writes=False" in result.outputs["warning"]
    assert (await _step(client, run_id, "audit"))["outputs"]["warning"] == result.outputs["warning"]
