"""Harness for a `Standard` run on a `github` pool: the fake dispatch and cancel of its job, and the job's worker."""

import asyncio
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from fact.core.activity_contract import CANCEL_GITHUB_RUNNER, DISPATCH_GITHUB_RUNNER, github_runner_queue
from fact.core.github_runner_inputs import CancelGitHubRunnerInput, DispatchGitHubRunnerInput
from fact.core.types import RunInput, RunResult
from standard_env import OPTIONS, WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import STANDARD, workers
from standard_inputs import run_input
from temporal_env import time_skipping_env
from temporalio import activity
from temporalio.client import WorkflowHandle
from temporalio.worker import Worker

ACTIONS_RUN = 9001
QUEUE = github_runner_queue("run-1")


@dataclass
class GitHubPool(FakeActivities):
    """The control zone's dispatch and cancel of the run's job; `in_flight` holds the dispatch until it is cancelled."""

    in_flight: asyncio.Event | None = None

    @activity.defn(name=DISPATCH_GITHUB_RUNNER)
    async def dispatch_github_runner(self, spec: DispatchGitHubRunnerInput) -> int:
        self._call(DISPATCH_GITHUB_RUNNER, spec)
        if self.in_flight is not None:
            self.in_flight.set()
            while True:  # until the stop cancels it, at a heartbeat
                activity.heartbeat()
                await asyncio.sleep(0.05)
        return ACTIONS_RUN + len(self.of(DISPATCH_GITHUB_RUNNER)) - 1  # GitHub's ids grow

    @activity.defn(name=CANCEL_GITHUB_RUNNER)
    async def cancel_github_runner(self, spec: CancelGitHubRunnerInput) -> None:
        self._call(CANCEL_GITHUB_RUNNER, spec)


def github_run(**update: object) -> RunInput:
    return run_input().model_copy(update={"runner_pool": "actions", "runner_workflow": "fact-runner.yaml", **update})


@asynccontextmanager
async def started(
    fakes: GitHubPool,
    workflow_id: str,
    run: RunInput | None = None,
    real: Sequence[Callable[..., Any]] = (),
) -> AsyncIterator[WorkflowHandle]:
    """Start `Standard` on `run` (a `github` pool's by default); `real` replaces more fakes, as `workers` does."""
    env = await time_skipping_env()
    activities = [fakes.dispatch_github_runner, fakes.cancel_github_runner, *real]
    async with (
        workers(env.client, fakes, STANDARD, activities),
        Worker(env.client, task_queue=QUEUE, activities=[fakes.prepare_workspace], **OPTIONS),  # the job alone
    ):
        fakes.client = env.client
        yield await env.client.start_workflow(
            STANDARD.run, run or github_run(), id=workflow_id, task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )


def names(fakes: GitHubPool) -> list[str]:
    return [n for n, _ in fakes.calls]
