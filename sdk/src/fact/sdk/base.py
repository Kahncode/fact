"""
Workflow base class, its decorator and the stage manifest for project workflows in `.fact/workflows/`.

A project workflow subclasses `FactWorkflow`, is decorated with `@workflow(name)` (`define`, exported by `fact.sdk`),
declares its stages with `@stages([...])` and implements only `async def steps(self)`, calling the helpers. The
framework owns the run method and runs the lifecycle steps around `steps()` (`fact.sdk.lifecycle`). The helpers run the
factory's activities by name (see `fact.core.activity_contract`), so this module never imports the worker. Workflow
code is replayed: it must do no I/O and read no clock; the helpers only schedule activities.
"""

from collections.abc import Callable, Sequence
from dataclasses import asdict
from datetime import datetime, timedelta
from typing import Any, ClassVar

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import (
        PREPARE_WORKSPACE,
        SHELL_STEP,
        TEARDOWN_WORKSPACE,
        Check,
        CheckResult,
        OpenChangeSetInput,
        PostCostCommentInput,
        RecordOutputInput,
        RunFinishedInput,
        RunStartedInput,
        RunWaitingInput,
        ShellStepInput,
    )
    from fact.core.enums import StepOutcome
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
    from fact.sdk.lifecycle import LifecycleSteps
    from fact.sdk.pull_requests import PullRequestSteps
    from fact.sdk.review_wait import ReviewWaitSteps
    from fact.sdk.stages import Stage, stages
    from fact.sdk.step_defaults import resolve, timeout_s
    from fact.sdk.stop import StopSteps
    from fact.sdk.task_status import TaskStatusSteps

__all__ = ["CONTEXT_MAX_BYTES", "FactWorkflow", "Stage", "define", "failure_context", "stages"]

SHELL_SLACK_S = 60  # on top of the check's own timeout, for reporting the step


class FactWorkflow(
    LifecycleSteps,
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
    """Base class for project workflows: step helpers; lifecycle, agents, PRs, review, gates, stop in mixins."""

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
            msg = "the run has not started: decorate the workflow with `@workflow(name)`, which runs it"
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
        self,
        name: str,
        arg: RunStartedInput | RunFinishedInput | RunWaitingInput | PostCostCommentInput | RecordOutputInput,
    ) -> None:
        """Bookkeeping and evidence are best effort: an API or GitHub outage must not fail a run that did its work."""
        try:
            await self._activity(name, arg, type(None))
        except ActivityError as exc:
            workflow.logger.warning("%s failed for run %s: %s", name, arg.run_id, exc.cause or exc)


def define[W: FactWorkflow](name: str) -> Callable[[type[W]], type[W]]:
    """
    Make a `FactWorkflow` subclass the workflow `name`: Temporal's `workflow.defn`, with the framework's run method.

    The run method runs the lifecycle around the class's `steps()` (`fact.sdk.lifecycle`); a class defining its own
    `run` is refused, as the framework owns the run.
    """

    def apply(cls: type[W]) -> type[W]:
        if not issubclass(cls, FactWorkflow):
            msg = f"{cls.__name__} must subclass FactWorkflow"
            raise TypeError(msg)
        if "run" in vars(cls):
            msg = f"{cls.__name__} defines `run`: the framework owns the run method; implement `steps` instead"
            raise TypeError(msg)

        # no annotation on `self`: Temporal would read it as the workflow's first argument
        async def run(self, run_input: RunInput) -> RunResult:  # noqa: ANN001
            return await self.run_lifecycle(run_input)

        run.__module__, run.__qualname__ = cls.__module__, f"{cls.__qualname__}.run"  # Temporal: defined on `cls`
        cls.run = workflow.run(run)  # type: ignore[attr-defined]
        return workflow.defn(name=name)(cls)

    return apply
