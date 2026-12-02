"""A run's experiments reach workflow code and every activity."""

import uuid
from datetime import timedelta

import pytest
from fact.core.experiments import Assignment, RunExperiments
from fact.core.types import RunInput, Task
from fact.sdk.base import FactWorkflow
from fact.sdk.experiments import ExperimentsInterceptor as WorkflowExperiments
from fact.worker.experiments import ExperimentsInterceptor, run_experiments
from temporal_env import time_skipping_env
from temporalio import activity, workflow
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

QUEUE = "experiments-test"
ASSIGNED = {"greeting": Assignment(variant="formal", payload={"text": "Good morning"})}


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


@pytest.mark.parametrize("experiments", [ASSIGNED, {}])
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
