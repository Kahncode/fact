"""
The run: the framework's state of one workflow run, and the components that act on it.

A `FactWorkflow` owns one `Run` (`FactWorkflow.fact_run`, made the first time anything needs it), so a project's
subclass holds no framework state and needs no `super().__init__()`. Steps find what they need here themselves:

- the run's input, attempt numbers and stop state;
- its default workspace, prepared (and set up) the first time a step needs it, and again after a long wait tore it
  down (`workspace`, `fact.sdk.long_waits`);
- what the change set is made of: the last checks, the PR text and assumptions agents wrote, the PRs pushed;
- the components (`lifecycle`, `human`, `agents`, ...), the parts of the framework that once were mixins.
"""

import asyncio
from datetime import datetime, timedelta
from functools import cached_property
from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_inputs import (
        CheckResult,
        CriterionResult,
        RecordOutputInput,
        RunFinishedInput,
        RunStartedInput,
    )
    from fact.core.change_set_inputs import OpenChangeSetInput
    from fact.core.conversation import RecordMessageInput
    from fact.core.experiments import RecordExposureInput
    from fact.core.follow_ups import FollowUp
    from fact.core.harness_spec import Harness
    from fact.core.step_inputs import StepInstructionsInput, StepOutcomeInput
    from fact.core.types import (
        PRRef,
        RunInput,
        RunOutput,
        StageSettings,
        StepResult,
        WorkspaceHandle,
    )
    from fact.sdk.action_steps import ActionSteps
    from fact.sdk.activities import call_activity
    from fact.sdk.agents import AgentSteps
    from fact.sdk.asking import AskSteps
    from fact.sdk.base_sync import BaseSyncSteps
    from fact.sdk.checkpoints import CheckpointSteps
    from fact.sdk.ci_reruns import CIRerunSteps
    from fact.sdk.classify import ClassifySteps
    from fact.sdk.converse import ConverseSteps
    from fact.sdk.dry_runs import DryRunSteps
    from fact.sdk.experiments import ExperimentSteps
    from fact.sdk.follow_ups import FollowUpSteps
    from fact.sdk.github_runner import GitHubRunnerSteps
    from fact.sdk.heads import HeadSteps
    from fact.sdk.human import HumanSteps
    from fact.sdk.interactive import InteractiveSteps
    from fact.sdk.lifecycle import LifecycleSteps
    from fact.sdk.long_waits import LongWaitSteps
    from fact.sdk.planning import PlanningSteps
    from fact.sdk.pool_holds import PoolHoldSteps
    from fact.sdk.pull_requests import PullRequestSteps
    from fact.sdk.review_wait import ReviewWaitSteps
    from fact.sdk.run_machine import FirstUsable, HarnessChooser, RunMachine
    from fact.sdk.run_workspace import RunWorkspace
    from fact.sdk.slots import SlotSteps, needs_slot
    from fact.sdk.step_defaults import HARNESS
    from fact.sdk.stop import StopSteps
    from fact.sdk.task_status import TaskStatusSteps
    from fact.sdk.wakes import Wakes

if TYPE_CHECKING:
    from fact.sdk.base import FactWorkflow

BookkeepingInput = (
    RunStartedInput
    | RunFinishedInput
    | RecordOutputInput
    | StepOutcomeInput
    | StepInstructionsInput
    | RecordMessageInput
    | RecordExposureInput
)


class Run(RunWorkspace, RunMachine):
    """The framework's state of one run, and its components."""

    def __init__(self, owner: FactWorkflow) -> None:
        self.workflow = owner
        self._input: RunInput | None = None
        self.handle: WorkspaceHandle | None = None  # the default workspace, once a step needed it
        self.checked_out = False  # `handle` holds the repositories' clones, not only a place in the runner
        self.set_up = False  # each repository's `setup` ran in `handle`
        self.stopping = False  # the run's work is over: a stop arriving now must not skip its bookkeeping
        self._attempts: dict[str, int] = {}
        self.check_results: list[CheckResult] = []  # from the last checks round, for the PR description
        self.pr_title: str | None = None  # from the last agent session whose structured answer had a `title`
        self.pr_summary: str | None = None  # likewise, `summary`
        self.pr_fallback: str | None = None  # the first such session's step summary, without a `summary` answer
        self.criteria: list[CriterionResult] = []  # the review's verdict per criterion, for the PR description
        self.assumptions: list[str] = []  # every passed agent session's `assumptions`, for the PR description
        self.spec_ambiguous = False  # an agent session found the spec ambiguous
        self.follow_ups: list[FollowUp] = []  # every passed agent session's `follow_ups`, filed at the run's end
        self.rejected_follow_ups: list[str] = []  # answers that were not valid follow-ups (with a `status`), listed
        self.prs: list[PRRef] = []  # from the last push, with the head SHA it pushed
        self.pushed_heads: set[str] = (
            set()
        )  # every commit fact pushed (PR pushes, checkpoints); with `heads.start`, the run's own commits
        self.pushed: dict[str, str] = {}  # full name -> the last commit pushed there, for the handoff note
        self.merged_by_fact = False  # `merge_change_set` merged the change set: its end notifies no one
        self.fact_merged: set[tuple[str, int]] = set()  # the PRs (repo, number) `merge_change_set` merged
        # a maintainer's approval was acted on (`merge_approved`), or a person merged a PR: the merged change set had a
        # human review; else fact merged it with no one's review, auto merged (`MergeReview`)
        self.human_review = False
        self.pushed_at: datetime | None = None  # workflow time of the last push
        self.change_set: OpenChangeSetInput | None = None  # the last `open_change_set` input, to push again
        self.outputs: dict[str, RunOutput] = {}  # what the run produced, by key, as its steps last recorded it
        self.changed = False  # the run was seen to have a change (`fact.sdk.changes`): it keeps it
        # why the run had nothing to change: an agent's `nothing_to_do` reason, or its summary once a person did what it
        # asked; a run that ends with no change set ends `nothing_to_do` with it (`fact.sdk.lifecycle`)
        self.nothing_to_do: str | None = None
        self.last_step: StepResult | None = None  # the last agent step's result: an Apply records its tasks there
        self.slots = SlotSteps(self)
        self.dry_runs = DryRunSteps(self)
        self.lifecycle = LifecycleSteps(self)
        self.human = HumanSteps(self)
        self.stops = StopSteps(self)
        self.tasks = TaskStatusSteps(self)
        self.agents = AgentSteps(self)
        self.asking = AskSteps(self)
        self.conversations = ConverseSteps(self)
        self.interactive = InteractiveSteps(self)
        self.pull_requests = PullRequestSteps(self)
        self.reviews = ReviewWaitSteps(self)
        self.classifier = ClassifySteps(self)
        self.base_sync = BaseSyncSteps(self)
        self.checkpoints = CheckpointSteps(self)
        self.checkpoints.planning = type(owner).planning
        self.long_waits = LongWaitSteps(self)
        self.heads = HeadSteps(self)  # the commits the run owns: a task branch holding another ends it
        self.wakes = Wakes(self)
        self.github_runner = GitHubRunnerSteps(self)
        self.follow_up_steps = FollowUpSteps(self)
        self.plan_commit = PlanningSteps(self)

    @cached_property
    def actions(self) -> ActionSteps:
        """The steps of a session's running action, Commit plan or Open PR (`fact.sdk.action_steps`)."""
        return ActionSteps(self)

    @cached_property
    def pool_holds(self) -> PoolHoldSteps:
        """A paused pool's hold on the run at its next step that needs the runner, and a usage limit's wait."""
        return PoolHoldSteps(self)

    @cached_property
    def ci_reruns(self) -> CIRerunSteps:
        """CI re-run once per head commit for a CI fix's temporary cause, and its flaky tests filed (`fact.sdk.ci_reruns`)."""
        return CIRerunSteps(self)

    @cached_property
    def experiments(self) -> ExperimentSteps:
        """The run's experiments (`self.experiment(name)`): the variants it got, and the exposures it recorded."""
        return ExperimentSteps(self)

    def start(self, run_input: RunInput) -> None:
        self._input = run_input
        if run_input.starts_without_slot:
            self.slots.start_without()

    @property
    def input(self) -> RunInput:
        if self._input is None:
            msg = "the run has not started: decorate the workflow with `@workflow(name)`, which runs it"
            raise RuntimeError(msg)
        return self._input

    def stage(self, stage_id: str) -> StageSettings:
        """Return what the run's workflow file sets for `stage_id` (`.fact/workflows/<name>.yaml`); empty if none."""
        return self.input.stages.get(stage_id) or StageSettings()

    def harness(self, own: Harness | HarnessChooser | None = None) -> Harness | FirstUsable:
        """Return an interactive step's harness, or its list of them: its `own`, else its workflow's, else the SDK's default."""
        declared = own or type(self.workflow).harness or HARNESS
        if not isinstance(declared, (Harness, FirstUsable)):
            msg = "an interactive step needs a harness value or `first_usable([...])`: its turns resume one session"
            raise TypeError(msg)
        return declared

    async def chosen_harness(self, own: Harness | HarnessChooser | None = None) -> Harness:
        """Return the harness of the session about to start, chosen as `harness` does, a chooser called for it."""
        declared = own or type(self.workflow).harness or HARNESS
        chosen = declared if isinstance(declared, Harness) else await declared(self)
        if not isinstance(chosen, Harness):
            msg = f"a `harness` chooser must return a harness value, such as `claude_code()`, not {chosen!r}"
            raise TypeError(msg)
        return chosen

    def attempts(self, stage_id: str) -> int:
        """Return how many attempts of `stage_id` started so far."""
        return self._attempts.get(stage_id, 0)

    def next_attempt(self, stage_id: str, *, deadline: bool = True) -> int:
        """
        Return the next attempt number of `stage_id` (1, 2, ...): a run's steps are unique by stage and attempt.

        `deadline=False` is for the run's own bookkeeping after its work (filing its follow-ups), which a GitHub runner
        job's deadline does not stop: it runs no workspace activity.
        """
        self.raise_if_stopped()
        if deadline and not self.stopping:
            self.github_runner.check_deadline()
        self._attempts[stage_id] = self._attempts.get(stage_id, 0) + 1
        self.human.note_stage(stage_id, self._attempts[stage_id])
        return self._attempts[stage_id]

    def claim_attempt(self, stage_id: str, attempt: int) -> None:
        """Count `attempt` of `stage_id` as started, without making it the stage reached (a checkpoint's step)."""
        self._attempts[stage_id] = max(self._attempts.get(stage_id, 0), attempt)

    @staticmethod
    def stop_requested() -> bool:
        """Return whether a person asked to stop the run: Temporal delivered a cancellation of the workflow."""
        return workflow.in_workflow() and workflow.cancellation_reason() is not None

    def raise_if_stopped(self) -> None:
        """Raise `CancelledError` before a new step of a stopped run, so no step starts after the stop."""
        if not self.stopping and self.stop_requested():
            raise asyncio.CancelledError

    async def activity[T](
        self,
        name: str,
        arg: object,
        result_type: type[T],
        *,
        max_duration: timedelta | None = None,
    ) -> T:
        """
        Run activity `name` as its spec says (`fact.sdk.activities`), unless the run was stopped; compute needs a slot.

        On a `github` pool, a workspace activity is bound by the job's time limit (`GitHubRunnerSteps.within_limit`).
        An activity a stop interrupts raises `CancelledError`, never the `ActivityError` a best-effort caller logs:
        Temporal delivers the stop once, so a caller going on would lose it and wait for good.
        """
        self.raise_if_stopped()
        self.github_runner.refuse_past_limit(name)
        if needs_slot(name):
            await self.slots.acquire()
        self.interactive.note_activity(name)  # a running turn's phase: what the person waits on
        call = call_activity(
            name,
            arg,
            result_type,
            handle=self.handle,
            pool=self.slots.pool.pool,
            max_duration=max_duration,
            run_queue=self.github_runner.queue,
            dry=self.input.dry,
        )
        started = workflow.now()
        try:
            return await self.github_runner.within_limit(name, call)
        except ActivityError:
            self.raise_if_stopped()
            raise
        finally:
            self.interactive.note_ran(name, started)  # a running turn's timings

    async def record(self, name: str, arg: BookkeepingInput) -> None:
        """Bookkeeping and evidence are best effort: an API or GitHub outage must not fail a run that did its work."""
        try:
            await self.activity(name, arg, type(None))
        except ActivityError as exc:
            workflow.logger.warning("%s failed for run %s: %s", name, arg.run_id, exc.cause or exc)
