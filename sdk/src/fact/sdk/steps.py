"""
The `Agent` step type: a stage declared as a class attribute, whose call runs an agent session.

```python
class Standard(Workflow):
    review = Agent("Review", prompt="review", answer=Review)

    async def steps(self) -> None:
        review = await self.review()  # an AgentResult[Review]
```

A call runs one session (`AgentSteps.session`: resumes, questions to a person) and returns an
`AgentResult`, typed by the step's `answer` model. A step that does not pass, or whose answer does not parse, ends the
run with the matching outcome (`needs_human` if the agent needs a person, else `failed`), unless the step is
`required=False`: then it is logged and the run goes on, even past an activity that failed (timed out, interrupted
twice). With `then`, a passed step runs that step next (`address = Agent(..., then=checks)`), which is also where its
stage loops back to in the manifest.

An agent step has every tool of its harness by default. `tools` lists the only ones its sessions get, in the harness's
own names and rules (Claude Code's `Read`, `Edit`, `Bash(git:*)`): nothing else runs, whatever the permission mode
(`Agent("Write the config", tools=["Read", "Glob", "Grep", "Edit", "Write", "Bash(git:*)"])`: no general shell).

An agent step `writes` by default: each session at its stage (its fixes too) ends with a checkpoint, whatever its
outcome, pushing what it committed (`fact.sdk.checkpoints`). A step not meant to change the workspace declares
`writes=False` (a review): it never checkpoints, and a session that moved a branch head gets a warning on its step.

`paths` limits what a writing step may change to those paths (globs matched whole, `*` within one folder, `**` across
any: `Agent("Learn", paths=["docs/**", "**/*.md"])`). The framework enforces it at the step's checkpoints: if the
commits its session made since its start, or the files it left uncommitted or untracked, touch any other path, every
clone is restored to its head at the step's start (its local commits only: nothing pushed is rewritten), nothing is
pushed, and the step ends `failed_error` with those paths in its outputs (`outside_paths`, repository -> paths).

`needs_change=True` declares a step that reads the run's change (a review, the address of its findings, a learn
from it): in a run without a change (`fact.sdk.changes`) it is skipped, not run, and returns a `skipped` result
with no answer. Its sessions called directly (`session`, as a fix does) are never skipped.
"""

import functools
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ValidationError
from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import RECORD_STEP_OUTCOME, StepOutcomeInput
    from fact.core.enums import StepExecutor, StepOutcome
    from fact.core.types import SUMMARY_MAX_BYTES, StepResult, limit_text
    from fact.sdk.changes import skips_without_change
    from fact.sdk.outcomes import RunEnded, step_ended
    from fact.sdk.stages import Stage

if TYPE_CHECKING:
    from fact.sdk.base import FactWorkflow
    from fact.sdk.run import Run


@dataclass(frozen=True)
class AgentResult[A: BaseModel]:
    """An `Agent` step's result: its last session's step, and its answer parsed as the step's `answer` model."""

    step: StepResult
    answer: A | None = None
    skipped: bool = False  # the step needs a change and the run has none: no session ran, nothing was recorded

    @property
    def passed(self) -> bool:
        return self.step.outcome == StepOutcome.PASSED

    @property
    def outcome(self) -> StepOutcome:
        return self.step.outcome

    @property
    def summary(self) -> str:
        return self.step.summary


def session_failed(exc: ActivityError) -> StepResult:
    """Return the `failed_error` step of a session whose activity failed (timed out, interrupted twice, never started)."""
    summary = limit_text(f"the session failed: {exc.cause or exc}", SUMMARY_MAX_BYTES)
    return StepResult(outcome=StepOutcome.FAILED_ERROR, summary=summary)


class Step(Stage):
    """A stage whose declaration is also a step type: read on a workflow, it is bound to that workflow's run."""

    def __get__(self, instance: FactWorkflow | None, owner: type) -> Any:  # noqa: ANN401 - the step or its call
        """Return the declaration on the class, and on a workflow the step's call, bound to that workflow's run."""
        if instance is None:
            return self
        return functools.partial(self.run_on, instance.fact_run)

    async def run_on(self, run: Run, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        raise NotImplementedError


class Agent[A: BaseModel](Step):
    """
    An agent session on `.fact/prompts/<prompt>.md`.

    The prompt is the workflow file's `prompt` for its stage, else `prompt`, else the stage's id.
    """

    needs_workspace = True

    def __init__(  # noqa: PLR0913 - the step's options, each a keyword
        self,
        label: str,
        *,
        prompt: str | None = None,
        answer: type[A] | None = None,
        required: bool = True,
        then: Step | None = None,
        pr_text: bool = True,
        ask: bool = True,
        writes: bool = True,
        tools: Sequence[str] | None = None,
        paths: Sequence[str] | None = None,
        needs_change: bool = False,
    ) -> None:
        super().__init__(label, StepExecutor.AGENT, loops_to=then)
        if tools is not None and (isinstance(tools, str) or not all(isinstance(t, str) and t.strip() for t in tools)):
            msg = f"Agent {label!r}: `tools` is a list of tool names, such as ['Read', 'Edit', 'Bash(git:*)']"
            raise TypeError(msg)
        if paths is not None and (isinstance(paths, str) or not all(isinstance(p, str) and p.strip() for p in paths)):
            msg = f"Agent {label!r}: `paths` is a list of glob patterns, such as ['docs/**', '**/*.md']"
            raise TypeError(msg)
        if paths and not writes:
            msg = f"Agent {label!r}: `paths` limits what a step writes; a `writes=False` step checkpoints nothing"
            raise TypeError(msg)
        self._prompt = prompt
        self.answer = answer
        self.required = required
        self.then = then
        self.pr_text = pr_text  # a passed session's `title` and `summary` become the PR's (off for a review)
        self.ask = ask
        self.asks = ask
        self.writes = writes  # each session ends with a checkpoint; False: it is not meant to change the workspace
        self.tools = tuple(tools or ())  # the only tools its sessions get; empty: every tool of the harness
        self.paths = tuple(paths or ())  # the only paths its sessions may change; empty: any
        self.needs_change = needs_change  # it reads the run's change: skipped in a run without one

    @property
    def prompt(self) -> str:
        return self._prompt or self.id

    async def run_on(self, run: Run, context: str = "", *, required: bool | None = None) -> AgentResult[A]:
        """
        Run the step: one session, then `then` if it passed. `required` overrides the declaration's.

        A step that `needs_change` in a run without one runs nothing and records nothing: its result is `skipped`,
        passed with no answer, and `then` does not run.
        """
        if self.needs_change and await skips_without_change(run, self.id):
            summary = f"{self.id} skipped: the run has no change"
            return AgentResult(step=StepResult(outcome=StepOutcome.PASSED, summary=summary), skipped=True)
        required = self.required if required is None else required
        result = await self.session(run, context, required=required)
        if not result.passed:
            if required:
                raise RunEnded(step_ended(self.id, result.step))
            workflow.logger.warning("%s ended %s: %s; the run goes on", self.id, result.outcome, result.summary)
            return result
        if self.then is not None:
            await self.then.run_on(run)
        return result

    async def session(
        self,
        run: Run,
        context: str = "",
        *,
        prompt: str | None = None,
        pr_text: bool | None = None,
        required: bool = True,
    ) -> AgentResult[A]:
        """
        Run one session at this stage (with `prompt` instead of the step's, for a fix) and parse its answer.

        Not `required`, an activity that failed gives a `failed_error` result instead of failing the run. A step that
        `writes` checkpoints at the end, whatever happened, a stop included.
        """
        pr_text = self.pr_text if pr_text is None else pr_text
        outside: dict[str, list[str]] = {}
        try:
            if self.paths:
                await run.checkpoints.limit_to(self.paths)
            prompt = prompt or run.stage(self.id).prompt or self.prompt  # the workflow file's prompt over the code's
            step = await run.agents.session(
                self.id, prompt, context, pr_text=pr_text, ask=self.ask, writes=self.writes, tools=self.tools
            )
        except ActivityError as exc:  # timed out, interrupted twice, or the step could not start
            run.raise_if_stopped()
            if required:
                raise
            step = session_failed(exc)
        finally:
            try:
                if self.writes:
                    await run.checkpoints.checkpoint()
            finally:
                if self.paths:
                    outside = run.checkpoints.unlimit()
        if outside:
            step = await self._refused(run, step, outside)
        return self.parse(step)

    async def _refused(self, run: Run, step: StepResult, outside: dict[str, list[str]]) -> StepResult:
        """End the step `failed_error` (one that did not pass keeps its outcome), naming the paths outside `paths`."""
        listed = "; ".join(f"{name}: {', '.join(paths)}" for name, paths in outside.items())
        summary = f"{self.id} changed paths outside {', '.join(self.paths)}, so nothing was pushed: {listed}"
        outcome = StepOutcome.FAILED_ERROR if step.outcome == StepOutcome.PASSED else step.outcome
        step_id = step.outputs.get("step_id")
        outputs = {k: v for k, v in step.outputs.items() if k != "step_id"} | {"outside_paths": outside}
        corrected = step.model_copy(
            update={"outcome": outcome, "summary": limit_text(summary, SUMMARY_MAX_BYTES), "outputs": outputs}
        )
        workflow.logger.warning("%s", corrected.summary)
        run.human.note_outcome(self.id, run.attempts(self.id), outcome)
        if isinstance(step_id, str):  # the activity created the step's row: record the outcome there
            spec = StepOutcomeInput(run_id=run.input.run_id, step_id=step_id, outcome=outcome, outputs=outputs)
            await run.record(RECORD_STEP_OUTCOME, spec)
        return corrected

    def parse(self, step: StepResult) -> AgentResult[A]:
        """Parse a passed step's answer; one that does not parse makes the step `failed_error`."""
        if self.answer is None or step.outcome != StepOutcome.PASSED:
            return AgentResult(step=step)
        try:
            answer = self.answer.model_validate({k: step.outputs.get(k) for k in self.answer.model_fields})
        except ValidationError as exc:
            summary = limit_text(f"the {self.id} ended without a valid structured answer: {exc}", SUMMARY_MAX_BYTES)
            return AgentResult(step=step.model_copy(update={"outcome": StepOutcome.FAILED_ERROR, "summary": summary}))
        return AgentResult(step=step, answer=answer)
