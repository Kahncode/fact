"""A `Script` naming `fact-check` alone runs the copy the runner installed for the worker's version (`fact_tools`)."""

from pathlib import Path

import pytest
from fact.core.enums import StepOutcome
from fact.core.settings import Settings
from fact.core.step_inputs import ScriptStepInput
from fact.core.types import WorkspaceHandle
from fact.core.version import VERSION
from fact.worker.activities.script import ScriptActivities
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from httpx import AsyncClient
from standard_inputs import REPO, run_input
from temporalio.testing import ActivityEnvironment


@pytest.fixture
def scripts(settings: Settings, client: AsyncClient, tmp_path: Path) -> ScriptActivities:
    return ScriptActivities(LocalRunner(settings), StepReporter("http://test", client, log_dir=tmp_path / "logs"))


async def _log(client: AsyncClient, run_id: str, stage_id: str) -> str:
    steps = (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"]
    (step,) = [s for s in steps if s["stage_id"] == stage_id]
    return (await client.get(f"/api/v1/artifacts/{step['log_ref']}")).text


async def test_fact_check_named_alone_runs_the_workers_own_version_and_fails_at_once_when_missing(
    scripts: ScriptActivities, settings: Settings, client: AsyncClient, run_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    clone = settings.workspaces_dir / run_id / "widget"
    (clone / ".fact").mkdir(parents=True)
    handle = WorkspaceHandle(run_id=run_id, root=str(clone.parent), task_queue="sandbox", repos={REPO: str(clone)})
    spec = ScriptStepInput(
        run_id=run_id,
        stage_id="check",
        attempt=1,
        project="acme",
        task=run_input(run_id).task,
        handle=handle,
        repo=REPO,
        argv=["fact-check", ".fact"],
        wants_result=False,
    )

    checked = await ActivityEnvironment().run(scripts.script_step, spec)  # `.fact/` holds no workflow: a problem
    log = await _log(client, run_id, "check")

    async def missing(*_args: object) -> None:
        return None

    monkeypatch.setattr(LocalRunner, "fact_tool", missing)
    refused = await ActivityEnvironment().run(scripts.script_step, spec.model_copy(update={"attempt": 2}))

    assert checked.outputs["exit_code"] == 1
    assert f"fact {VERSION}: " in log  # the worker's own version, from its environment: no uvx, nothing fetched
    assert "uvx" not in log
    assert refused.outcome == StepOutcome.FAILED_ERROR
    assert "fact runner update" in refused.summary
