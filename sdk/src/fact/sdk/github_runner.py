"""
A `github` pool's job, a component of the run (`docs/spec/github-runners.md`, GitHub runners).

On a `github` pool (the `runner_workflow` of its slot's pool set, `fact.sdk.slots`) the run has no pool of runners: before its first workspace it
dispatches the project's runner workflow (`dispatch`, the `dispatch_github_runner` control activity, which records the
Actions run for the job's OIDC exchange), and every workspace activity goes to the run's own queue
(`runner-github-<run_id>`, `queue`), which only that job polls. At the run's end, stopped included, the Actions run
is cancelled (`cancel`, best effort; stopped while the dispatch was in flight, it is looked up by its name): the job's VM goes with it, so the run tears nothing down there.
A run granted its slot in another pool after a long wait leaves its job the same way (`leave`); back on a `github` pool
later, it dispatches a new one, never taking the job it left for it (`after`).

GitHub kills a job at its 6 h limit (`GITHUB_JOB_LIMIT`), counted from when the job started, which the job's runner
records in the workspace handle it prepares (`WorkspaceHandle.job_started_at`). From the run's `job_deadline_margin`
(the pool's, 30 minutes by default) before that limit the run starts no new step (`check_deadline`), and a workspace
activity still running at the limit is cancelled (`within_limit`): either way the run ends `needs_human`, its branch
keeping what its checkpoints pushed, as when a runner machine disappears, until workspace recovery exists. Past the
limit no workspace activity is scheduled at all, a checkpoint included: nothing polls the run's queue any more; a
checkpoint still running at the limit is cancelled too, and counts as not pushed.

`GitHubRunnerSteps` uses the run's `input`, `slots.pool` and `activity`.
"""

import asyncio
from collections.abc import Awaitable
from datetime import datetime
from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import CANCEL_GITHUB_RUNNER, DISPATCH_GITHUB_RUNNER, github_runner_queue
    from fact.core.activity_specs import spec_for
    from fact.core.github_runner_inputs import CancelGitHubRunnerInput, DispatchGitHubRunnerInput
    from fact.core.pools import GITHUB_JOB_LIMIT
    from fact.core.types import WorkspaceHandle
    from fact.sdk.component import Component
    from fact.sdk.outcomes import needs_human

if TYPE_CHECKING:
    from fact.sdk.run import Run

JOB_LIMIT_REACHED = "GitHub runner job limit reached"  # the run's end, in its status and notification


class GitHubRunnerSteps(Component):
    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self.actions_run_id: int | None = None  # the run's job, once dispatched, until cancelled
        self.dispatching = False  # a dispatch was started and has not recorded its Actions run
        self.workflow = ""  # the runner workflow last dispatched
        self.after = 0  # the Actions runs up to this id are jobs the run left: their ids grow
        self.job_started_at: datetime | None = None  # when the run's job started, from its first workspace handle

    @property
    def enabled(self) -> bool:
        """Whether the run is on a `github` pool."""
        return self.run.slots.pool.runner_workflow is not None

    @property
    def queue(self) -> str | None:
        """The queue the run's job polls, None on a pool with runners of its own."""
        return github_runner_queue(self.run.input.run_id) if self.enabled else None

    def note_workspace(self, handle: WorkspaceHandle) -> None:
        """Keep when the job that prepared `handle` started; a later workspace of the same job says the same."""
        if handle.job_started_at is not None:
            self.job_started_at = handle.job_started_at

    def _limit(self) -> datetime | None:
        """Return when GitHub kills the run's job; None before the job said when it started, or on another pool."""
        return None if self.job_started_at is None else self.job_started_at + GITHUB_JOB_LIMIT

    def past_limit(self) -> bool:
        """Say whether the job's limit has passed: nothing runs the run's workspace activities any more."""
        limit = self._limit()
        return limit is not None and workflow.now() >= limit

    def check_deadline(self) -> None:
        """Raise the run's end, `needs_human`, before a new step once the job is within its margin of its limit."""
        limit = self._limit()
        if limit is not None and workflow.now() >= limit - self.run.slots.pool.job_deadline_margin:
            raise needs_human(JOB_LIMIT_REACHED)

    def refuse_past_limit(self, name: str) -> None:
        """Raise the run's end, `needs_human`, instead of scheduling workspace activity `name` past the job's limit."""
        if spec_for(name).zone == "workspace" and self.past_limit():
            raise needs_human(JOB_LIMIT_REACHED)

    async def within_limit[T](self, name: str, call: Awaitable[T]) -> T:
        """
        Await activity `name`'s `call`; a workspace activity still running at the job's limit is cancelled.

        The run then ends `needs_human`. A stop meanwhile cancels the activity as awaiting it directly would.
        """
        limit = self._limit()
        if limit is None or spec_for(name).zone != "workspace":
            return await call
        running = asyncio.ensure_future(call)
        try:
            await workflow.wait_condition(running.done, timeout=limit - workflow.now())
        except TimeoutError:
            running.cancel()
            try:
                await running
            except (ActivityError, asyncio.CancelledError) as exc:
                workflow.logger.warning("%s cancelled at the job's limit: %s", name, exc)
            raise needs_human(JOB_LIMIT_REACHED) from None
        except asyncio.CancelledError:  # the run was stopped: cancel the activity, as awaiting it would
            running.cancel()
            await running
            raise
        return running.result()

    def _home(self) -> tuple[str, str]:
        """Return the run's home repository, where its job runs, and its default branch."""
        run_input = self.run.input
        home = run_input.home_repo
        repo = next((r for r in run_input.repos if home is None or r.full_name.lower() == home.lower()), None)
        if repo is None:
            msg = f"run {run_input.run_id} has no home repository to dispatch its job in"
            raise RuntimeError(msg)
        return repo.full_name, repo.default_branch

    async def dispatch(self) -> None:
        """Dispatch the run's job once, before its first workspace; nothing on another pool."""
        if not self.enabled or self.actions_run_id is not None:
            return
        repository, ref = self._home()
        self.workflow = self.run.slots.pool.runner_workflow or ""
        spec = DispatchGitHubRunnerInput(
            run_id=self.run.input.run_id, repository=repository, ref=ref, workflow=self.workflow, after=self.after
        )
        self.dispatching = True
        self.actions_run_id = await self.run.activity(DISPATCH_GITHUB_RUNNER, spec, int)
        self.dispatching = False

    async def cancel(self) -> None:
        """
        Cancel the run's job, if it has one; best effort, as an Actions run ends by itself within GitHub's limit.

        A dispatch cut short (the run stopped while it was in flight) may still have created the job: the cancel then
        looks it up by its name.
        """
        if self.actions_run_id is None and not self.dispatching:
            return
        repository, _ = self._home()
        spec = CancelGitHubRunnerInput(
            run_id=self.run.input.run_id,
            repository=repository,
            actions_run_id=self.actions_run_id,
            workflow=self.workflow,
            after=self.after,
        )
        try:
            await self.run.activity(CANCEL_GITHUB_RUNNER, spec, type(None))
        except ActivityError as exc:
            workflow.logger.warning("cancelling the job of run %s failed: %s", spec.run_id, exc.cause or exc)
            return
        self.actions_run_id = None
        self.dispatching = False

    async def leave(self) -> None:
        """Leave the run's job, as it goes on in another pool: cancel it and forget its limit; nothing without one."""
        left = self.actions_run_id
        await self.cancel()
        self.after = max(self.after, left or 0)
        self.actions_run_id, self.dispatching, self.job_started_at = None, False, None
