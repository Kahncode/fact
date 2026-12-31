"""Harness for the `Standard` workflow tests: fake activities (`standard_fakes.py`) under the real names, and a test server."""

from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any

from fact.core.activity_contract import CONTROL_QUEUE, PREPARE_WORKSPACE
from fact.core.types import RunInput, RunResult
from fact.sdk.change_set_flow import MAX_BASE_SYNCS  # noqa: F401 - re-exported
from fact.worker.activity_workers import activity_name, by_zone
from fact.worker.loader import sandbox_runner
from standard_env import OPTIONS, PAST_CAP_QUEUE, POOL_QUEUE, RUNNER_QUEUE, WORKFLOW_QUEUE, load_standard
from standard_fakes import FakeActivities
from standard_inputs import run_input
from standard_results import agent_sessions, change_set_states, checks, finished  # noqa: F401 - re-exported
from temporal_env import holding_workers, terminate_if_running, time_skipping_env
from temporalio.client import Client, WorkflowHandle, WorkflowHistory
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Interceptor, Worker


@asynccontextmanager
async def workers(  # noqa: PLR0913 - the workflow, its activities and how they run
    client: Client,
    fakes: FakeActivities,
    workflow_cls: type,
    real: Sequence[Callable[..., Any]] = (),
    *,
    cached: bool = True,
    control_interceptors: Sequence[Interceptor] = (),
) -> AsyncIterator[None]:
    """
    Run `workflow_cls` on the fakes, and on the `real` activities given instead of them.

    `control_interceptors`: around the control activities, as the worker runs them (`RunScopeInterceptor`).

    Without `cached`, the workflow worker keeps no run in memory: each workflow task replays the run's history, as a
    restarted worker does, and a test may stop it and start another between two tasks.
    """
    activities = [
        fakes.record_run_started,
        fakes.record_run_finished,
        fakes.record_output,
        fakes.record_step_outcome,
        fakes.record_step_instructions,
        fakes.record_run_slot,
        fakes.read_pool_hold,
        fakes.pause_misconfigured_pool,
        fakes.prepare_workspace,
        fakes.teardown_workspace,
        fakes.save_session,
        fakes.restore_session,
        fakes.push_branch,
        fakes.checkpoint,
        fakes.branch_heads,
        fakes.worktree_states,
        fakes.describe_change_set,
        fakes.open_change_set,
        fakes.wait_for_ci,
        fakes.write_failure_logs,
        fakes.wait_for_review,
        fakes.collect_comments,
        fakes.post_replies,
        fakes.post_comment,
        fakes.request_review,
        fakes.app_slug,
        fakes.wait_for_answer,
        fakes.merge_change_set,
        fakes.classify_signals,
        fakes.label_change_set,
        fakes.update_change_set,
        fakes.sync_base,
        fakes.record_gate_opened,
        fakes.record_gate_answered,
        fakes.notify,
        fakes.write_handoff,
        fakes.report_status,
        fakes.can_use_harness,
        fakes.has_secret,
        fakes.script_step,
        fakes.agent_step,
        fakes.shell_step,
        fakes.fact_dir_changed,
        fakes.workspace_changed,
        fakes.read_open_tasks,
        fakes.rerun_ci,
        fakes.file_follow_ups,
        fakes.write_fact_docs,
    ]
    replaced = {activity_name(fn) for fn in real}
    activities = [fn for fn in activities if activity_name(fn) not in replaced] + list(real)
    zones = by_zone(activities)  # each fake on the queue of its spec's zone, as the worker registers the real ones
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(holding_workers())  # a test the timeout fails still shuts them down
        workflows = Worker(
            client,
            task_queue=WORKFLOW_QUEUE,
            workflows=[workflow_cls],
            workflow_runner=sandbox_runner(),
            **OPTIONS,
            **({} if cached else {"max_cached_workflows": 0}),
        )
        await stack.enter_async_context(workflows)
        control = Worker(
            client,
            task_queue=CONTROL_QUEUE,
            activities=zones["control"],
            interceptors=list(control_interceptors),
            **OPTIONS,
        )
        await stack.enter_async_context(control)
        workspace = Worker(client, task_queue=RUNNER_QUEUE, activities=zones["workspace"], **OPTIONS)
        await stack.enter_async_context(workspace)
        prepare = [fn for fn in zones["workspace"] if activity_name(fn) == PREPARE_WORKSPACE]
        await stack.enter_async_context(Worker(client, task_queue=POOL_QUEUE, activities=prepare, **OPTIONS))
        await stack.enter_async_context(Worker(client, task_queue=PAST_CAP_QUEUE, activities=prepare, **OPTIONS))
        yield


_standard = load_standard()
STANDARD = _standard.Standard
MAX_FIX_ATTEMPTS = _standard.MAX_FIX_ATTEMPTS


@asynccontextmanager
async def started_standard(
    fakes: FakeActivities,
    workflow_id: str,
    run: RunInput | None = None,
    workflow_cls: type = STANDARD,
    real: Sequence[Callable[..., Any]] = (),
) -> AsyncIterator[tuple[WorkflowEnvironment, WorkflowHandle]]:
    """
    Start `Standard` (or `workflow_cls`, a variant) on a time-skipping server; the test drives it and awaits the result.

    `real`: activities given instead of the fakes, or beside them (`workers`).
    """
    env = await time_skipping_env()
    async with workers(env.client, fakes, workflow_cls, real):
        fakes.client = env.client
        handle = await env.client.start_workflow(
            workflow_cls.run, run or run_input(), id=workflow_id, task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            yield env, handle
        finally:
            await terminate_if_running(handle)


async def run_standard(
    fakes: FakeActivities,
    workflow_id: str,
    run: RunInput | None = None,
    workflow_cls: type = STANDARD,
    real: Sequence[Callable[..., Any]] = (),
) -> tuple[RunResult, WorkflowHistory]:
    """Run `Standard` (or `workflow_cls`) to its end (on `run`, else `run_input()`); `fakes.gate_decisions` answers."""
    async with started_standard(fakes, workflow_id, run, workflow_cls, real) as (_, handle):
        result = await handle.result()
        history = await handle.fetch_history()
    return result, history
