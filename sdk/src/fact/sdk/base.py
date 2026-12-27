"""
Workflow base class and its decorator, for project workflows in `.fact/workflows/`.

A project workflow subclasses `FactWorkflow` (`fact.sdk.Workflow`), is decorated with `@workflow(name)` (`define`),
declares its stages as class attributes (`Stage`, `Agent`, `Checks`) and implements only `async def steps(self)`. The
stage manifest is derived from those attributes (`fact.sdk.stages`). The framework owns the run method and runs the
lifecycle steps around `steps()` (`fact.sdk.lifecycle`). The framework's state lives on the run (`fact_run`, a
`fact.sdk.run.Run`), which also owns the components that act on it, so a subclass holds none of it and needs no
`super().__init__()`. Workflow code is replayed: it must do no I/O and read no clock; the steps only schedule
activities, by name (`fact.core.activity_contract`), so this module never imports the worker.
"""

from collections.abc import Callable
from functools import cached_property
from typing import Any, ClassVar

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.change_set_inputs import PRDescription
    from fact.core.comparison_data import ComparisonData, ComparisonReport
    from fact.core.experiment_stats import ExperimentData
    from fact.core.experiments import Assignment, ExperimentReport
    from fact.core.gates import (
        ANSWER_GATE,
        GITHUB_EVENT,
        INSTRUCT,
        SEND_MESSAGE,
        SLOT_GRANTED,
        STATUS,
        STEER,
        GateAnswer,
        GitHubEvent,
        SessionAck,
        SessionAction,
        SteeringInstruction,
        WorkflowStatus,
    )
    from fact.core.harness_spec import Harness
    from fact.core.proposal import ApplyResult, Proposal
    from fact.core.slot_grants import GrantedPool
    from fact.core.types import PRRef, RunInput, RunResult
    from fact.sdk.failures import CONTEXT_MAX_BYTES, failure_context
    from fact.sdk.library_stages import ASKING_STAGES, PLANNING_STAGES, RUNNER_STAGES, WORKSPACE_STAGES
    from fact.sdk.outcomes import needs_human
    from fact.sdk.pending_gate import PendingGate
    from fact.sdk.results_files import write_results
    from fact.sdk.review import Review
    from fact.sdk.run import Run
    from fact.sdk.run_machine import HarnessChooser
    from fact.sdk.run_workspace import SETUP_STAGE
    from fact.sdk.stages import ManifestStage, Stage, as_data, declarations, derive_manifest

__all__ = ["CONTEXT_MAX_BYTES", "FactWorkflow", "define", "failure_context"]


class FactWorkflow:
    """Base class for project workflows: the Temporal handlers, the run's state, gates, and the `rework` hook."""

    stage_manifest: ClassVar[tuple[ManifestStage, ...]] = ()
    # `.fact/sandboxes/<name>/` of the home repository, or `stock`, fact's stock image; None: the project's
    # `default_sandbox`, else the stock image
    sandbox: ClassVar[str | None] = None
    sandbox_args: ClassVar[tuple[str, ...]] = ()  # extra `docker run` arguments, after the pool's `run_args`
    # a light workspace (planning, onboarding): the repositories checked out as worktrees of the runner's repository
    # cache, no `setup` run, nothing of them executed; a person waits on it, so it starts and resumes past the pool's
    # cap; on a `docker` pool its sandbox is fact's stock image unless `sandbox` names one
    light_workspace: ClassVar[bool] = False
    # each repository cloned shallow and blobless (`--depth 1 --filter=blob:none`): onboarding reads only the tip
    shallow_clone: ClassVar[bool] = False
    # a planning run: checkpoints push the session's work branch, and only its commit (`commit_plan`) lands it on the
    # default branch, through a PR under the planning paths (`fact.sdk.checkpoints`, `fact.sdk.planning`)
    planning: ClassVar[bool] = False
    # whether the run's end notifies and is reported to its task (`fact.sdk.lifecycle`); False: a gate's chat, which
    # ends with its gate (the person answered it, or its run ended) and leaves the gated run's task alone
    notify_end: ClassVar[bool] = True
    # the harness of every agent session whose step names none (`fact.sdk.harness`); None: the SDK's default,
    # `fact.sdk.step_defaults.HARNESS`. An async function of the run chooses it per session (`fact.sdk.run_machine`)
    harness: ClassVar[Harness | HarnessChooser | None] = None

    def __init_subclass__(cls, **kwargs: Any) -> None:  # noqa: ANN401
        """Derive the subclass's stage manifest from its stage declarations and the lifecycle stages."""
        super().__init_subclass__(**kwargs)
        workspace = tuple(s for s in WORKSPACE_STAGES if not (cls.light_workspace and s.id == SETUP_STAGE))
        cls.stage_manifest = derive_manifest(
            declarations(cls),
            runner=RUNNER_STAGES,
            workspace=workspace,
            planning=PLANNING_STAGES if cls.planning else (),
            asking=ASKING_STAGES,
        )

    @cached_property
    def fact_run(self) -> Run:
        """The run: the framework's state and components, made the first time anything needs them."""
        return Run(self)

    @classmethod
    def manifest(cls) -> list[dict[str, Any]]:
        """Return the stage manifest as plain data."""
        return as_data(cls.stage_manifest)

    async def steps(self) -> RunResult | None:
        """Run the project's graph: return None once done, or a `RunResult` to end the run another way."""
        raise NotImplementedError

    async def fact_steps(self) -> RunResult | None:
        """Run what the lifecycle runs: `steps()` (a scorer's also writes the scores it returns, `fact.sdk.scorers`)."""
        return await self.steps()

    @property
    def input(self) -> RunInput:
        return self.fact_run.input

    async def experiment(self, name: str) -> Assignment | None:
        """
        Return the run's variant of experiment `name` (its name and payload), or None for the default.

        Call it where the code branches: the first call per experiment records that the run reached the branch (its
        *exposure*: the experiment, its arm, the stage it had reached), so the experiment's analysis and scorers count
        only the runs it could have changed (`fact.sdk.experiments`). Only the project's own `.fact/` calls it: a base's
        files never do (`fact.sdk.check`).
        """
        return await self.fact_run.experiments.experiment(name)

    async def analysed_experiment(self) -> ExperimentData:
        """Read the experiment the analysis task names (fact's built-in `analyze`): its exposed runs per arm, transcripts."""
        return await self.fact_run.experiments.analysed()

    async def analysed_comparison(self) -> ComparisonData | None:
        """Read the comparison the analysis task names (fact's built-in `analyze`); None when it names an experiment."""
        return await self.fact_run.experiments.analysed_comparison()

    async def record_report(self, report: ExperimentReport | ComparisonReport) -> None:
        """Record an experiment's or a comparison's report as the run's `report` output (fact's built-in `analyze`)."""
        await self.fact_run.experiments.record_report(report)

    async def write_results(self) -> None:
        """Write the runs a results chat is about, and their transcripts, in its workspace (fact's built-in `results`)."""
        await write_results(self.fact_run)

    @property
    def prs(self) -> list[PRRef]:
        """The change set's PRs, at the head SHA last pushed (read-only: the run holds them)."""
        return list(self.fact_run.prs)

    async def apply_proposal(self, proposal: Proposal, *, notify: bool = False) -> ApplyResult:
        """
        Write a proposal through the project's task source (the `apply_proposal` control activity).

        For a run that files tasks on its own, such as `report` (a planning session commits instead: `commit_plan`).
        The tasks it creates are marked with this run, so applying again updates them instead of creating them twice.
        What every Apply wrote so far is the run's `tasks` output, so a run that applied ends `succeeded`, not
        `nothing_to_do`; what this one wrote is also the `tasks` output of the run's last agent step.

        `notify` tells a person of each task created (a `task_filed` notification, with Plan and Drop): for a
        run nobody watches, such as `report`.
        """
        return await self.fact_run.plan_commit.write(proposal, notify=notify)

    async def commit_plan(self, proposal: Proposal) -> ApplyResult:
        """
        Commit a planning session's plan: `await self.plan(commit=self.commit_plan)` (`fact.sdk.planning`).

        Lands the session's spec work through a PR (its files under the planning paths, as GitHub lists them,
        squash-merged as soon as GitHub's rules allow it), then writes the tasks, the
        session's own tracker task edited or superseded as the proposal says; what it wrote is the run's `tasks`
        output. A failure raises `fact.sdk.planning.CommitError`, which the interactive step says and survives:
        committing again retries, landing nothing and creating nothing twice.
        """
        return await self.fact_run.plan_commit.commit(proposal)

    async def commit_pr(self, description: PRDescription) -> str:
        """
        Commit an editing session by opening its work branch as a PR: `await self.edit(commit=self.commit_pr)`.

        AI edit's Open PR (`fact.sdk.planning`, `open_pr`): it checkpoints, pushes the work branch and opens its PR
        with `description` (the session's output: the agent's title and summary), records the change set `open` and
        ends the session, so the run ends `succeeded`. fact never merges it, and sends no `prs_ready`: the person who
        asked reviews and merges it on GitHub. A failure raises `fact.sdk.planning.CommitError`, which the session says
        and survives: opening again retries.
        """
        return await self.fact_run.plan_commit.open_pr(description)

    async def gate(
        self,
        stage: Stage | str,
        details: dict[str, Any] | None = None,
        *,
        approve: str | None = None,
        decline: str | None = None,
    ) -> GateAnswer:
        """
        Open a gate at `stage`, a choice for a person, and wait for their answer (`fact.sdk.human`).

        Its card shows `details["summary"]` and two buttons, named Approve and Decline unless `approve` and `decline`
        say what they do: `await self.gate(self.release, {...}, approve="Deploy", decline="Don't deploy")`.
        """
        return await self.fact_run.human.gate(stage, details, approve=approve, decline=decline)

    async def open_gate(self, stage: Stage | str, details: dict[str, Any] | None = None) -> PendingGate:
        """
        Open a gate at `stage` beside the run's other stages, which go on; `await gate.wait()` waits on it later.

        Its answer is recorded as soon as it comes, and `wait` (`fact.sdk.pending_gate.PendingGate`) returns it, waiting for it as `gate` does when it has not come yet.
        """
        return await self.fact_run.human.open_beside(stage, details)

    # Temporal handlers for people (`fact.core.gates`): they reach the run's `human` component.
    @workflow.update(name=ANSWER_GATE)
    def answer_gate(self, answer: GateAnswer) -> None:
        """Answer an open gate: approve or reject, with a note. The validator refuses any other gate id."""
        self.fact_run.human.answer(answer)

    @answer_gate.validator
    def _validate_answer(self, answer: GateAnswer) -> None:
        self.fact_run.human.validate_answer(answer)

    @workflow.update(name=SEND_MESSAGE)
    def send_message(self, action: SessionAction) -> SessionAck:
        """Act in the interactive step the run is in: send, edit, commit, apply or finish (`fact.sdk.interactive`)."""
        return self.fact_run.interactive.act(action)

    @send_message.validator
    def _validate_send_message(self, action: SessionAction) -> None:
        self.fact_run.interactive.validate(action)

    @workflow.query(name=STATUS)
    def status(self) -> WorkflowStatus:
        return self.fact_run.human.status().model_copy(update={"session": self.fact_run.interactive.status()})

    @workflow.signal(name=INSTRUCT)
    def instruct(self, instruction: SteeringInstruction) -> None:
        """Take a person's instruction: the running agent session gets it where its harness can, else the next one."""
        self.fact_run.human.steer(instruction)

    @workflow.signal(name=STEER)
    def steer(self, text: str) -> None:
        """Take a person's instruction without its author, as an older API sends it."""
        self.fact_run.human.steer(text)

    @workflow.signal(name=SLOT_GRANTED)
    def slot_granted(self, pool: GrantedPool) -> None:
        """`start_next` gave the run, asking for a slot, one of `pool`'s: it goes on there (`fact.sdk.slots`)."""
        self.fact_run.slots.granted(pool)

    @workflow.signal(name=GITHUB_EVENT)
    def github_event(self, event: GitHubEvent) -> None:
        """Wake a wait on the event's PR or issue (a webhook delivery): it reads GitHub now (`fact.sdk.wakes`)."""
        self.fact_run.wakes.note(event)

    async def rework(self, context: str) -> Review | None:
        """
        Rework the change as a review asked (`context`, from its `review_reply` session), before `ChangeSet` pushes it.

        A workflow whose `ChangeSet` may meet a review asking for changes runs its chain again here (implement, checks,
        review, ...) and returns the new review, if any. The default cannot: it ends the run `needs_human`.
        """
        msg = f"a review asked for changes, and {type(self).__name__} defines no `rework`: {context[:200]}"
        raise needs_human(msg)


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
            return await self.fact_run.lifecycle.run_lifecycle(run_input)

        run.__module__, run.__qualname__ = cls.__module__, f"{cls.__qualname__}.run"  # Temporal: defined on `cls`
        cls.run = workflow.run(run)  # ty: ignore[missing-attribute] - `FactWorkflow` declares no `run`: this adds it
        return workflow.defn(name=name)(cls)

    return apply
