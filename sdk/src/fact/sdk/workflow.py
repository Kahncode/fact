"""
Workflow base class and stage manifest for project workflows in `.fact/workflows/`.

A project workflow subclasses `FactWorkflow`, declares its stages with `@stages([...])` and calls the helpers, which
run the factory's activities by name (see `fact.core.activity_contract`), so this module never imports the worker.
Workflow code is replayed: it must do no I/O and read no clock; the helpers only schedule activities.
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict
from datetime import datetime, timedelta
from typing import Any, ClassVar

from temporalio import workflow
from temporalio.exceptions import ActivityError, FailureError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import (
        PREPARE_WORKSPACE,
        RECORD_RUN_FINISHED,
        RECORD_RUN_STARTED,
        SHELL_STEP,
        TEARDOWN_WORKSPACE,
        Check,
        CheckResult,
        OpenChangeSetInput,
        PostCostCommentInput,
        RunFinishedInput,
        RunStartedInput,
        RunWaitingInput,
        ShellStepInput,
    )
    from fact.core.enums import RunOutcome, StepOutcome
    from fact.core.experiments import RunExperiments
    from fact.core.types import PRRef, RunInput, RunResult, StepResult, WorkspaceHandle, WorkspaceSpec
    from fact.sdk.activities import call_activity
    from fact.sdk.agents import AgentSteps
    from fact.sdk.asking import AskSteps
    from fact.sdk.base_sync import BaseSyncSteps
    from fact.sdk.classify import ClassifySteps
    from fact.sdk.converse import ConverseSteps
    from fact.sdk.failures import CONTEXT_MAX_BYTES, failure_context
    from fact.sdk.human import HumanSteps
    from fact.sdk.pull_requests import PullRequestSteps
    from fact.sdk.review_wait import ReviewWaitSteps
    from fact.sdk.stages import Stage, stages
    from fact.sdk.step_defaults import resolve, timeout_s
    from fact.sdk.stop import StopSteps
    from fact.sdk.task_status import TaskStatusSteps

__all__ = ["CONTEXT_MAX_BYTES", "FactWorkflow", "Stage", "failure_context", "stages"]

# the work is pushed (or no longer wanted), so the workspace goes; any other end leaves it on disk, holding its branch
SHELL_SLACK_S = 60  # on top of the check's own timeout, for reporting the step
PUSHED_OUTCOMES = frozenset({RunOutcome.PR_OPENED, RunOutcome.MERGED, RunOutcome.CLOSED, RunOutcome.ABANDONED})


class FactWorkflow(
    AgentSteps,
    AskSteps,
    PullRequestSteps,
    ReviewWaitSteps,
    ConverseSteps,
    ClassifySteps,
    BaseSyncSteps,
    HumanSteps,
    StopSteps,
    TaskStatusSteps,
):
    """Base class for project workflows: bookkeeping and step helpers; agents, PRs, review, gates, stop in mixins."""

    stage_manifest: ClassVar[tuple[Stage, ...]] = ()
    sandbox: ClassVar[str | None] = None  # `.fact/sandboxes/<name>/` of the home repository; None: the pool's default
    sandbox_args: ClassVar[tuple[str, ...]] = ()  # extra `docker run` arguments, after the pool's `run_args`

    def __init__(self) -> None:
        super().__init__()
        self._input: RunInput | None = None
        self._handle: WorkspaceHandle | None = None
        self._attempts: dict[str, int] = {}
        self.check_results: list[CheckResult] = []  # from the last `until_green` round, for the PR description
        self.pr_title: str | None = None  # from the last agent session whose structured answer had a `title`
        self.pr_summary: str | None = None  # likewise, `summary`
        self.assumptions: list[str] = []  # every passed agent session's `assumptions`, for the PR description
        self.spec_ambiguous = False  # an agent session found the spec ambiguous
        self.prs: list[PRRef] = []  # from the last `open_change_set`, with the head SHA it pushed
        self.merged_by_fact = False  # `merge_change_set` merged the change set: its end notifies no one
        self.pushed_at: datetime | None = None  # workflow time of the last push
        self.handled_reviews: list[int] = []  # reviews `wait_for_review` returned, each acted on once
        self._review_deadline: datetime | None = None  # the end of the run's 30 days of review
        self._replied_at: datetime | None = None  # when the last review round read its comments
        self._change_set: OpenChangeSetInput | None = None  # its input, to push again after a CI fix

    @classmethod
    def manifest(cls) -> list[dict[str, Any]]:
        """Return the stage manifest as plain data."""
        return [asdict(s) for s in cls.stage_manifest]

    @property
    def input(self) -> RunInput:
        if self._input is None:
            msg = "the run has not started: call `execute` from the workflow's run method"
            raise RuntimeError(msg)
        return self._input

    @property
    def experiments(self) -> RunExperiments:
        """The variant of each experiment the run got (name and payload); one that gave it the default is absent."""
        return self.input.experiments

    @property
    def handle(self) -> WorkspaceHandle:
        if self._handle is None:
            msg = "no workspace: call `prepare` first"
            raise RuntimeError(msg)
        return self._handle

    async def execute(self, run_input: RunInput, body: Callable[[], Awaitable[RunResult]]) -> RunResult:
        """
        Record the run as started, run `body`, and record how it finished: `failed` if it raised a Temporal failure.

        The start carries the worker deployment version (build id `<factory SHA>+<home SHA>`) the run is pinned to.
        A run that ends in `PUSHED_OUTCOMES` tears its workspace down; any other leaves it for a person. A stopped
        (cancelled) run ends through `stop`. Every ending that recorded its outcome then posts the cost comment on the
        run's PRs, last, so it covers every step.

        Any other exception is a bug in workflow code: it fails the workflow task, which Temporal retries once the
        code is fixed, so the run is not recorded as finished.
        """
        self._input = run_input
        version = workflow.info().get_current_deployment_version()  # from the workflow task: replay-safe
        started = RunStartedInput(run_id=run_input.run_id, worker_version=version.build_id if version else None)
        try:
            await self._record(RECORD_RUN_STARTED, started)
            await self.report_task("run_started")
            result = await body()
        except (FailureError, asyncio.CancelledError) as exc:  # a cancelled activity may raise either
            if self.stop_requested():
                return await self.stop()
            if isinstance(exc, FailureError):
                await self.record_run_end(RunOutcome.FAILED)
            raise
        if self.stop_requested() and result.outcome not in PUSHED_OUTCOMES:
            return await self.stop()  # stopped as it ended: free the branch for the restart
        self._stopping = True  # the work is over (pushed): a late stop must not stop its bookkeeping
        await self._record(RECORD_RUN_FINISHED, RunFinishedInput(run_id=run_input.run_id, outcome=result.outcome))
        await self.report_run_end(result)
        if result.outcome in PUSHED_OUTCOMES:
            await self._teardown()
        await self.post_cost_comment(self.prs)
        return result

    async def record_run_end(self, outcome: RunOutcome) -> None:
        """Record how the run ended, then post the cost comment on its PRs (if any), so it covers every step."""
        self._stopping = True  # the run's work is over: a stop arriving now must not skip its bookkeeping
        await self._record(RECORD_RUN_FINISHED, RunFinishedInput(run_id=self.input.run_id, outcome=outcome))
        await self.post_cost_comment(self.prs)

    def next_attempt(self, stage_id: str) -> int:
        """Return the next attempt number of `stage_id` (1, 2, ...): a run's steps are unique by stage and attempt."""
        self.raise_if_stopped()
        self._attempts[stage_id] = self._attempts.get(stage_id, 0) + 1
        self.note_stage(stage_id, self._attempts[stage_id])
        return self._attempts[stage_id]

    async def prepare(self) -> WorkspaceHandle:
        """Create the workspace once; it lasts as long as the run, so its branches and PR never change."""
        if self._handle is not None:
            return self._handle
        run = self.input
        spec = WorkspaceSpec(
            run_id=run.run_id,
            task_key=run.task.key,
            repos=run.repos,
            sandbox=self.sandbox,  # None: the worker maps it to the pool default of the run's own version
            sandbox_args=list(self.sandbox_args),
        )
        self._handle = await self._activity(PREPARE_WORKSPACE, spec, WorkspaceHandle)
        return self._handle

    async def setup(self, stage_id: str = "setup") -> StepResult | None:
        """Run each repository's `.fact/repo.yaml` `setup` commands; return the first step that failed, else None."""
        for repo in self.handle.repos:
            step = await self._shell(stage_id, repo, "setup")
            if step.outcome != StepOutcome.PASSED:
                return step
        return None

    async def until_green(
        self,
        checks: Sequence[Check],
        fix_prompt: str,
        max_attempts: int,
        *,
        stage_id: str = "checks",
        fix_stage: str = "implement",
    ) -> StepOutcome:
        """
        Run every check in every repository; on failure, a fresh `fix_stage` session gets the failures as context.

        `max_attempts` caps the fix sessions, so checks run at most `max_attempts + 1` times. Returns `passed`, or
        `failed_checks` once the fixes are exhausted or a fix session does not pass. Fixes never write the PR text.
        """
        for fixes in range(max_attempts + 1):
            failures = await self._run_checks(checks, stage_id)
            if not failures:
                return StepOutcome.PASSED
            if fixes == max_attempts:
                break
            fixed = await self.agent(fix_stage, fix_prompt, context=failure_context(failures), pr_text=False)
            if fixed.outcome != StepOutcome.PASSED:
                break  # an errored or over-budget session: another round would only spend more
        return StepOutcome.FAILED_CHECKS

    async def _run_checks(self, checks: Sequence[Check], stage_id: str) -> list[tuple[CheckResult, StepResult]]:
        results: list[tuple[CheckResult, StepResult]] = []
        repos = list(self.handle.repos)
        for repo in repos:
            for check in checks:
                step = await self._shell(stage_id, repo, check)
                name = check if len(repos) == 1 else f"{check} ({repo})"
                results.append((CheckResult(name=name, outcome=step.outcome, summary=step.summary), step))
        self.check_results = [r for r, _ in results]
        return [(r, s) for r, s in results if r.outcome != StepOutcome.PASSED]

    async def _shell(self, stage_id: str, repo: str, check: Check) -> StepResult:
        run = self.input
        limit_s = timeout_s(resolve(run.step_defaults).shell)
        spec = ShellStepInput(
            run_id=run.run_id,
            stage_id=stage_id,
            attempt=self.next_attempt(stage_id),
            handle=self.handle,
            repo=repo,
            check=check,
            timeout_s=limit_s,
        )
        duration = timedelta(seconds=limit_s + SHELL_SLACK_S)
        result = await self._activity(SHELL_STEP, spec, StepResult, max_duration=duration)
        self.note_outcome(stage_id, spec.attempt, result.outcome)
        return result

    async def _activity[T](
        self, name: str, arg: object, result_type: type[T], *, max_duration: timedelta | None = None
    ) -> T:
        """Run activity `name` as its spec says (`fact.sdk.activities`), unless the run was stopped."""
        self.raise_if_stopped()
        return await call_activity(name, arg, result_type, handle=self._handle, max_duration=max_duration)

    async def _teardown(self) -> None:
        """Best effort: a workspace left behind only takes disk space."""
        if self._handle is None:
            return
        try:
            await self._activity(TEARDOWN_WORKSPACE, self._handle, type(None))
        except ActivityError as exc:
            workflow.logger.warning("teardown failed for run %s: %s", self._handle.run_id, exc.cause or exc)

    async def _record(
        self, name: str, arg: RunStartedInput | RunFinishedInput | RunWaitingInput | PostCostCommentInput
    ) -> None:
        """Bookkeeping and evidence are best effort: an API or GitHub outage must not fail a run that did its work."""
        try:
            await self._activity(name, arg, type(None))
        except ActivityError as exc:
            workflow.logger.warning("%s failed for run %s: %s", name, arg.run_id, exc.cause or exc)
