"""The whole log of each failed check, in the workspace and named in the fix session's context (`fact.sdk.failure_logs`)."""

import re
from pathlib import Path

from fact.core.activity_contract import AGENT_STEP, WRITE_FAILURE_LOGS
from fact.core.enums import RunOutcome
from fact.core.settings import Settings
from fact.core.types import RunResult
from fact.worker.activities.failure_logs import FailureLogActivities
from fact.worker.activities.script import ScriptActivities
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from httpx import AsyncClient
from script_workflows import CheckedByAScript
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import agent_sessions, run_standard, workers
from standard_inputs import run_input
from temporal_env import time_skipping_env


async def test_a_script_used_as_a_check_gives_the_fix_its_whole_log(
    settings: Settings, client: AsyncClient, run_id: str, tmp_path: Path
) -> None:
    (settings.workspaces_dir / run_id / "widget").mkdir(parents=True)  # the clone, as the fakes name it
    runner, reporter = LocalRunner(settings), StepReporter("http://test", client, log_dir=tmp_path / "logs")
    real = [ScriptActivities(runner, reporter).script_step, FailureLogActivities(runner, reporter).write_failure_logs]
    fakes = FakeActivities(workspaces=str(settings.workspaces_dir))
    env = await time_skipping_env()
    async with workers(env.client, fakes, CheckedByAScript, real=real):
        await env.client.execute_workflow(
            CheckedByAScript.run, run_input(run_id), id="run-smoke", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )

    _, fix = fakes.of(AGENT_STEP)
    named = re.search(r"whole log is in the workspace at `(.+?)`", fix.context)
    assert named is not None
    assert "E the first line" in Path(named[1]).read_text(encoding="utf-8")  # noqa: ASYNC240 - a small file


async def test_a_log_that_cannot_be_written_leaves_the_excerpt_and_the_fix_runs() -> None:
    fakes = FakeActivities(test_failures=1, broken=WRITE_FAILURE_LOGS)
    result, _ = await run_standard(fakes, "run-check-log-refused")

    assert result.outcome == RunOutcome.SUCCEEDED
    assert ("implement", 2, "fix_checks") in agent_sessions(fakes)
    fix = fakes.of(AGENT_STEP)[1]
    assert "FAILED test_widget" in fix.context
    assert "whole log" not in fix.context
