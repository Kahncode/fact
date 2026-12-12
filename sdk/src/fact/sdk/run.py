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
from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import PREPARE_WORKSPACE, TEARDOWN_WORKSPACE
    from fact.core.activity_inputs import (
        CheckResult,
        CriterionResult,
        RecordOutputInput,
        RunFinishedInput,
        RunStartedInput,
    )
    from fact.core.change_set_inputs import OpenChangeSetInput, PostCostCommentInput
    from fact.core.conversation import RecordMessageInput
    from fact.core.enums import StepOutcome
    from fact.core.experiments import RunExperiments
    from fact.core.follow_ups import FollowUp
    from fact.core.harness_spec import Harness
    from fact.core.sandboxes import LIGHT_SANDBOX
    from fact.core.step_inputs import StepInstructionsInput, StepOutcomeInput
    from fact.core.types import (
        PRRef,
        RunInput,
        RunOutput,
        StageSettings,
        StepResult,
        WorkspaceHandle,
        WorkspaceSpec,
    )
    from fact.sdk.activities import call_activity
    from fact.sdk.agents import AgentSteps
    from fact.sdk.asking import AskSteps
    from fact.sdk.base_sync import BaseSyncSteps
    from fact.sdk.checkpoints import CHECKPOINT_STAGE, CheckpointSteps
    from fact.sdk.checks import shell_step
    from fact.sdk.classify import ClassifySteps
    from fact.sdk.converse import ConverseSteps
    from fact.sdk.follow_ups import FollowUpSteps
    from fact.sdk.github_runner import GitHubRunnerSteps
    from fact.sdk.heads import HeadSteps
    from fact.sdk.human import HumanSteps
    from fact.sdk.interactive import InteractiveSteps
    from fact.sdk.lifecycle import LifecycleSteps
    from fact.sdk.long_waits import LongWaitSteps
    from fact.sdk.outcomes import needs_human
    from fact.sdk.planning import PlanningSteps
    from fact.sdk.pull_requests import PullRequestSteps
    from fact.sdk.review_wait import ReviewWaitSteps
    from fact.sdk.slots import SlotSteps, needs_slot
    from fact.sdk.step_defaults import HARNESS
    from fact.sdk.stop import StopSteps
    from fact.sdk.task_status import TaskStatusSteps
    from fact.sdk.wakes import Wakes

if TYPE_CHECKING:
    from fact.sdk.base import FactWorkflow

SETUP_STAGE = "setup"
BookkeepingInput = (
    RunStartedInput
    | RunFinishedInput
    | PostCostCommentInput
    | RecordOutputInput
    | StepOutcomeInput
    | StepInstructionsInput
    | RecordMessageInput
)


class Run:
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

    def start(self, run_input: RunInput) -> None:
        self._input = run_input

    @property
    def input(self) -> RunInput:
        if self._input is None:
            msg = "the run has not started: decorate the workflow with `@workflow(name)`, which runs it"
            raise RuntimeError(msg)
        return self._input

    @property
    def experiments(self) -> RunExperiments:
        return self.input.experiments

    def stage(self, stage_id: str) -> StageSettings:
        """Return what the run's workflow file sets for `stage_id` (`.fact/workflows/<name>.yaml`); empty if none."""
        return self.input.stages.get(stage_id) or StageSettings()

    def harness(self, own: Harness | None = None) -> Harness:
        """Return the harness a session runs with: the step's `own`, else its workflow's, else the SDK's default."""
        return own or type(self.workflow).harness or HARNESS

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

    async def workspace(self) -> WorkspaceHandle:
        """
        Return the run's default workspace, preparing it and running each repository's `setup` the first time.

        A light workspace (`FactWorkflow.light_workspace`) runs no `setup`: nothing of the repositories is executed.

        Its branches and PR never change. It lasts until the run ends or enters a long wait, which tears it down
        (`fact.sdk.long_waits`): the next call prepares a fresh one from the pushed task branches, puts back the agent
        sessions saved before the wait, and runs setup again. A setup that does not pass ends the run `needs_human`.

        Setup runs right after the workspace is prepared, before anything else touches it. Then a resumed branch the
        base moved past takes the base (`BaseSyncSteps.catch_up`), its conflicts resolved in the set up workspace, and
        setup runs once more only when that merge changed a file setup reads.
        """
        if self.handle is not None and self.set_up:
            return self.handle
        if not self.checked_out:
            self.handle = await self._prepare(checkout=True)
            self.checked_out = True
            await self.long_waits.restore()
        self.set_up = True
        if type(self.workflow).light_workspace:
            return self.handle
        await self._set_up(self.handle)
        if await self.base_sync.catch_up():
            await self._set_up(self.handle)
        return self.handle

    async def checkout(self) -> WorkspaceHandle:
        """
        Return the run's default workspace with its checkout, preparing it if needed but running no `setup`.

        For a framework session that only reads its context and the prompts (the follow-ups' `dedupe`): the workspace
        as it is when a step set it up, else a fresh checkout, which a later `workspace()` still sets up.
        """
        if not self.checked_out:
            self.handle = await self._prepare(checkout=True)
            self.checked_out = True
            await self.long_waits.restore()
        if self.handle is None:  # `_prepare` with a checkout keeps it
            msg = "the workspace was prepared without a handle"
            raise RuntimeError(msg)
        return self.handle

    async def _set_up(self, handle: WorkspaceHandle) -> None:
        """Run each repository's `setup`; one that does not pass ends the run `needs_human`."""
        for repo in handle.repos:
            step = await shell_step(self, handle, SETUP_STAGE, repo, "setup")
            if step.outcome != StepOutcome.PASSED:
                summary = f"setup ended {step.outcome}: {step.summary}"
                raise needs_human(summary)

    async def runner(self) -> WorkspaceHandle:
        """
        Return a workspace in the run's runner for a step that needs no checkout (`Script(workspace=False)`).

        The run's workspace once a step prepared it. Else it prepares it: with the checkout (but not yet set up)
        when a stage of the workflow will need one, so the workspace is prepared once; without repositories when
        none will.
        """
        if self.handle is None:
            checkout = any(s.id in {SETUP_STAGE, CHECKPOINT_STAGE} for s in type(self.workflow).stage_manifest)
            self.handle = await self._prepare(checkout=checkout)
            self.checked_out = checkout
            if checkout:
                await self.long_waits.restore()
        return self.handle

    async def _prepare(self, *, checkout: bool) -> WorkspaceHandle:
        cls = type(self.workflow)
        spec = WorkspaceSpec(
            run_id=self.input.run_id,
            task_key=self.input.task.key,
            repos=self.input.repos if checkout else [],
            # None: the worker maps it to the pool default of the run's own version; a light one takes the stock image
            sandbox=cls.sandbox or (LIGHT_SANDBOX if cls.light_workspace else None),
            sandbox_args=list(cls.sandbox_args),
            shallow=cls.shallow_clone,
            light=cls.light_workspace,
        )
        await self.github_runner.dispatch()  # a `github` pool's run: its job, the only runner of its queue
        handle = await self.activity(PREPARE_WORKSPACE, spec, WorkspaceHandle)
        self.github_runner.note_workspace(handle)  # its job's start, from which its time limit counts
        if checkout:  # a branch taken over during a long wait ends the run before any step runs on it
            self.handle = handle  # so the run's end tears it down
            self.heads.prepared(handle)
        return handle

    def forget_workspace(self) -> None:
        """Forget the workspace a long wait tore down: the next step that needs one prepares and sets it up again."""
        self.handle = None
        self.checked_out = False
        self.set_up = False

    async def teardown(self) -> None:
        """Best effort: a workspace left behind only takes disk space."""
        if self.handle is None:
            return
        try:
            await self.activity(TEARDOWN_WORKSPACE, self.handle, type(None))
        except ActivityError as exc:
            workflow.logger.warning("teardown failed for run %s: %s", self.handle.run_id, exc.cause or exc)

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
        """
        self.raise_if_stopped()
        self.github_runner.refuse_past_limit(name)
        if needs_slot(name):
            await self.slots.acquire()
        call = call_activity(
            name,
            arg,
            result_type,
            handle=self.handle,
            pool=self.input.runner_pool,
            max_duration=max_duration,
            run_queue=self.github_runner.queue,
        )
        return await self.github_runner.within_limit(name, call)

    async def record(self, name: str, arg: BookkeepingInput) -> None:
        """Bookkeeping and evidence are best effort: an API or GitHub outage must not fail a run that did its work."""
        try:
            await self.activity(name, arg, type(None))
        except ActivityError as exc:
            workflow.logger.warning("%s failed for run %s: %s", name, arg.run_id, exc.cause or exc)
