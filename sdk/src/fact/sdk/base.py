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

from collections.abc import Awaitable, Callable, Sequence
from functools import cached_property
from typing import Any, ClassVar

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import CriterionResult, MergeMethod, MergeResult, ReviewEvent
    from fact.core.classification import Classification
    from fact.core.experiments import RunExperiments
    from fact.core.gates import ANSWER_GATE, STATUS, STEER, GateAnswer, WorkflowStatus
    from fact.core.types import PRRef, RunInput, RunResult
    from fact.sdk.base_sync import BaseSync
    from fact.sdk.converse import Conversation
    from fact.sdk.failures import CONTEXT_MAX_BYTES, failure_context
    from fact.sdk.library_stages import ASKING_STAGES, WORKSPACE_STAGES
    from fact.sdk.pull_requests import CIOutcome
    from fact.sdk.review import Review
    from fact.sdk.run import Run
    from fact.sdk.stages import ManifestStage, Stage, as_data, declarations, derive_manifest

__all__ = ["CONTEXT_MAX_BYTES", "FactWorkflow", "Stage", "define", "failure_context"]


class FactWorkflow:
    """Base class for project workflows: the Temporal handlers, and the library steps not yet declared as stages."""

    stage_manifest: ClassVar[tuple[ManifestStage, ...]] = ()
    sandbox: ClassVar[str | None] = None  # `.fact/sandboxes/<name>/` of the home repository; None: the pool's default
    sandbox_args: ClassVar[tuple[str, ...]] = ()  # extra `docker run` arguments, after the pool's `run_args`

    def __init_subclass__(cls, **kwargs: Any) -> None:  # noqa: ANN401
        """Derive the subclass's stage manifest from its stage declarations and the lifecycle stages."""
        super().__init_subclass__(**kwargs)
        cls.stage_manifest = derive_manifest(declarations(cls), workspace=WORKSPACE_STAGES, asking=ASKING_STAGES)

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

    @property
    def input(self) -> RunInput:
        return self.fact_run.input

    @property
    def experiments(self) -> RunExperiments:
        """The variant of each experiment the run got (name and payload); one that gave it the default is absent."""
        return self.fact_run.experiments

    @property
    def prs(self) -> list[PRRef]:
        """The change set's PRs, at the head SHA last pushed (read-only: the run holds them)."""
        return list(self.fact_run.prs)

    async def gate(self, stage: Stage | str, details: dict[str, Any] | None = None) -> GateAnswer:
        """Open a gate at `stage` and wait for a person's answer (`fact.sdk.human`)."""
        return await self.fact_run.human.gate(stage, details)

    # Temporal handlers for people (`fact.core.gates`): they reach the run's `human` component.
    @workflow.update(name=ANSWER_GATE)
    def answer_gate(self, answer: GateAnswer) -> None:
        """Answer an open gate: approve or reject, with a note. The validator refuses any other gate id."""
        self.fact_run.human.answer(answer)

    @answer_gate.validator
    def _validate_answer(self, answer: GateAnswer) -> None:
        self.fact_run.human.validate_answer(answer)

    @workflow.query(name=STATUS)
    def status(self) -> WorkflowStatus:
        return self.fact_run.human.status()

    @workflow.signal(name=STEER)
    def steer(self, text: str) -> None:
        """Queue instructions for the next agent session; a running session is never interrupted."""
        self.fact_run.human.steer(text)

    # The change set's steps, on today's helpers until `ChangeSet` declares them.
    def pr_text(self, fallback_summary: str = "") -> tuple[str, str]:
        return self.fact_run.pull_requests.pr_text(fallback_summary)

    async def mark_task_done(self) -> bool:
        return await self.fact_run.tasks.mark_done()

    async def open_change_set(self, title: str, summary: str, criteria: Sequence[CriterionResult] = ()) -> list[PRRef]:
        return await self.fact_run.pull_requests.open_change_set(title, summary, criteria)

    async def push_change_set(self, criteria: Sequence[CriterionResult] | None = None) -> list[PRRef]:
        return await self.fact_run.pull_requests.push_change_set(criteria)

    async def until_ci_green(self, prs: Sequence[PRRef], fix_prompt: str, max_attempts: int) -> CIOutcome:
        return await self.fact_run.pull_requests.until_ci_green(prs, fix_prompt, max_attempts)

    async def merge_change_set(self, prs: Sequence[PRRef], method: MergeMethod = "squash") -> MergeResult:
        return await self.fact_run.pull_requests.merge_change_set(prs, method)

    async def sync_with_base(self) -> BaseSync:
        return await self.fact_run.base_sync.sync_with_base()

    async def classify(self, prs: Sequence[PRRef], review: Review | None = None) -> Classification:
        return await self.fact_run.classifier.classify(prs, review)

    async def route_to_review(
        self, prs: Sequence[PRRef], classification: Classification, reason: str
    ) -> Classification:
        return await self.fact_run.classifier.route_to_review(prs, classification, reason)

    async def notify_prs_ready(self, prs: Sequence[PRRef], reasons: Sequence[str] = ()) -> None:
        await self.fact_run.human.notify_prs_ready(prs, reasons=reasons)

    async def until_reviewed(
        self, prs: Sequence[PRRef], on_review: Callable[[ReviewEvent], Awaitable[RunResult | None]]
    ) -> RunResult | None:
        return await self.fact_run.reviews.until_reviewed(prs, on_review)

    async def review_reply(self, event: ReviewEvent) -> Conversation:
        return await self.fact_run.reviews.review_reply(event)

    async def request_review(self, pr: PRRef, reviewers: Sequence[str]) -> None:
        await self.fact_run.reviews.request_review(pr, reviewers)

    async def notify_merge_refused(self, event: ReviewEvent) -> None:
        await self.fact_run.reviews.notify_merge_refused(event)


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
        cls.run = workflow.run(run)  # type: ignore[attr-defined]
        return workflow.defn(name=name)(cls)

    return apply
