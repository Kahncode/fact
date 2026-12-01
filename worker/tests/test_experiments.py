"""A run's experiments reach workflow code and every activity, and `claude_entrypoint` labels Claude Code."""

import json
import sys
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from fact.core.experiments import Assignment, RunExperiments
from fact.core.settings import Settings
from fact.core.types import RunInput, Task, WorkspaceHandle
from fact.sdk.base import FactWorkflow
from fact.sdk.experiments import ExperimentsInterceptor as WorkflowExperiments
from fact.worker.experiments import ExperimentsInterceptor, run_experiments
from fact.worker.harnesses import ClaudeCodeHarness, HarnessRequest, claude_code
from fact.worker.runners import LocalRunner
from temporal_env import time_skipping_env
from temporalio import activity, workflow
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

QUEUE = "experiments-test"
FAKE = [sys.executable, str(Path(__file__).parent / "fixtures" / "fake_claude.py")]
LABELLED = {"claude_entrypoint": Assignment(variant="labelled", payload={"entrypoint": "fact"})}


@activity.defn(name="read_experiments")
async def read_experiments() -> RunExperiments:
    return run_experiments()


@workflow.defn(name="reads_experiments")
class ReadsExperiments(FactWorkflow):
    @workflow.run
    async def run(self, run_input: RunInput) -> list[RunExperiments]:
        self.fact_run.start(run_input)
        seen = await workflow.execute_activity(
            "read_experiments", result_type=RunExperiments, start_to_close_timeout=timedelta(seconds=30)
        )
        return [self.experiments, seen]


@pytest.mark.parametrize("experiments", [LABELLED, {}])
async def test_workflow_and_activities_read_the_runs_experiments(experiments: RunExperiments) -> None:
    env = await time_skipping_env()
    task = Task(key="gh:acme/widget#1", id="X-1", title="t")
    run_input = RunInput(run_id=f"run-{uuid.uuid4().hex[:8]}", project="acme", task=task, experiments=experiments)
    async with Worker(
        env.client,
        task_queue=QUEUE,
        workflows=[ReadsExperiments],
        activities=[read_experiments],
        workflow_runner=UnsandboxedWorkflowRunner(),
        interceptors=[WorkflowExperiments(), ExperimentsInterceptor()],
    ):
        result = await env.client.execute_workflow(
            ReadsExperiments.run, run_input, id=run_input.run_id, task_queue=QUEUE, result_type=list[RunExperiments]
        )
    assert result == [experiments, experiments]


@pytest.mark.parametrize(("experiments", "entrypoint"), [(LABELLED, "fact"), ({}, None)])
async def test_claude_entrypoint_is_set_by_the_experiment_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, experiments: RunExperiments, entrypoint: str | None
) -> None:
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "cli")  # a worker started from a Claude Code session
    monkeypatch.setattr(claude_code, "run_experiments", lambda: experiments)
    record = tmp_path / "record.json"
    handle = WorkspaceHandle(run_id="r1", root=str(tmp_path), task_queue="sandbox")
    request = HarnessRequest(prompt="x", handle=handle, env={"FAKE_RECORD": str(record)})

    await ClaudeCodeHarness(LocalRunner(Settings()), FAKE).run(request, tmp_path / "t.jsonl")

    assert json.loads(record.read_text(encoding="utf-8"))["entrypoint"] == entrypoint
