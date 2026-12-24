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

An agent step runs its sessions with its `harness` (`fact.sdk.harness`: the command, its model, tools, arguments and
environment), else its workflow's (`Workflow.harness`), else the SDK's default (`fact.sdk.step_defaults.HARNESS`):
`Agent("Implement", harness=claude_code(model="opus"))`. A call may name another, keyword only:
`await self.implement(harness=codex())` runs that call's sessions on it (the resumes after a question, and the step it
runs as `then`), and the next call starts from the declared one again: nothing is kept on the declaration, which every
run shares. A harness whose secret the machine lacks pauses the pool when its session starts
(`fact.sdk.runner_configuration`). The tools its sessions get are the harness's
(`claude_code(tools=["Read", "Edit", "Bash(git:*)"])`): nothing else runs, whatever the permission mode. A step that
asks a person (`ask`, the default) resumes its session with the answer, so its harness must declare `resume`
(`fact.sdk.check`).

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

import annotationlib
import functools
import inspect
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ValidationError
from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.enums import RunOutcome, StepExecutor, StepOutcome
    from fact.core.git_inputs import StepChangesInput
    from fact.core.harness_spec import Harness
    from fact.core.payload_text import limit_text
    from fact.core.types import SUMMARY_MAX_BYTES, RunResult, StepResult
    from fact.sdk.asking import is_superseded
    from fact.sdk.changes import skips_without_change
    from fact.sdk.checkpoints import wip_message
    from fact.sdk.outcomes import RunEnded, step_ended
    from fact.sdk.runner_configuration import RunnerConfigurationError
    from fact.sdk.sessions import HandBack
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


def call_harness(step: Stage, harness: object) -> Harness | None:
    """Return the harness a step's call names (`harness=`), None when it names none; TypeError naming the step if not one."""
    if harness is not None and not isinstance(harness, Harness):
        msg = f"{step.id}: `harness` must be a harness value, such as `claude_code()` or `codex()`, not {harness!r}"
        raise TypeError(msg)
    return harness


def takes_harness(step: Step) -> bool:
    """Whether a step's call takes `harness=` (an `Agent`, `Checks` or `ChangeSet`; a `Script` or `Interactive` not)."""
    signature = inspect.signature(step.run_on, annotation_format=annotationlib.Format.FORWARDREF)  # type-only names
    return "harness" in signature.parameters


class Step(Stage):
    """A stage whose declaration is also a step type: read on a workflow, it is bound to that workflow's run."""

    def __get__(self, instance: FactWorkflow | None, owner: type) -> Any:  # noqa: ANN401 - the step or its call
        """Return the declaration on the class, and on a workflow the step's call, bound to that workflow's run."""
        if instance is None:
            return self
        return functools.partial(self.call, instance.fact_run)

    async def call(self, run: Run, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        """Run the step; a runner configuration error a slot of it raises waits for a person's fix, then it runs again."""
        while True:
            try:
                return await self.run_on(run, *args, **kwargs)
            except RunnerConfigurationError as exc:
                if not await run.pool_holds.wait_until_configured(exc, self.id):
                    raise RunEnded(RunResult(outcome=RunOutcome.FAILED, summary=str(exc))) from exc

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
        paths: Sequence[str] | None = None,
        needs_change: bool = False,
        harness: Harness | None = None,
    ) -> None:
        super().__init__(label, StepExecutor.AGENT, loops_to=then)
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
        self.harness = harness  # its sessions' harness (`fact.sdk.harness`); None: the workflow's
        self.paths = tuple(paths or ())  # the only paths its sessions may change; empty: any
        self.needs_change = needs_change  # it reads the run's change: skipped in a run without one

    @property
    def prompt(self) -> str:
        return self._prompt or self.id

    @property
    def needs_resume(self) -> bool:
        """A step that asks a person resumes its session with the answer: its harness must declare `resume`."""
        return self.ask

    async def run_on(
        self, run: Run, context: str = "", *, required: bool | None = None, harness: Harness | None = None
    ) -> AgentResult[A]:
        """
        Run the step: one session, then `then` if it passed. `required` overrides the declaration's.

        `harness` is this call's, over the step's and the workflow's: its session, its resumes and `then` (one that
        takes a harness) run on it.

        A step that `needs_change` in a run without one runs nothing and records nothing: its result is `skipped`,
        passed with no answer, and `then` does not run.
        """
        if self.needs_change and await skips_without_change(run, self.id):
            summary = f"{self.id} skipped: the run has no change"
            return AgentResult(step=StepResult(outcome=StepOutcome.PASSED, summary=summary), skipped=True)
        harness = call_harness(self, harness)
        required = self.required if required is None else required
        result = await self.session(run, context, required=required, harness=harness)
        if not result.passed:
            if required:
                raise RunEnded(step_ended(self.id, result.step))
            workflow.logger.warning("%s ended %s: %s; the run goes on", self.id, result.outcome, result.summary)
            return result
        if self.then is not None:
            on = harness is not None and takes_harness(self.then)
            await (self.then.call(run, harness=harness) if on else self.then.call(run))
        return result

    async def session(  # noqa: PLR0913 - the session's options, each a keyword
        self,
        run: Run,
        context: str = "",
        *,
        prompt: str | None = None,
        pr_text: bool | None = None,
        required: bool = True,
        supersede_on_base_merge: bool = False,
        hand_back: HandBack | None = None,
        harness: Harness | None = None,
    ) -> AgentResult[A]:
        """
        Run one session at this stage (with `prompt` instead of the step's, for a fix) and parse its answer.

        `harness` is the call's (a `Checks` or `ChangeSet` call's, for its fixes), over the step's own.

        Not `required`, an activity that failed gives a `failed_error` result instead of failing the run. A step that
        `writes` checkpoints at the end, whatever happened, a stop included. With `supersede_on_base_merge` (a CI fix),
        a question answered across a base merge ends the session `superseded` instead of resuming it
        (`AgentSteps.session`). `hand_back` takes a blocked answer back before it is resumed or asked about
        (`fact.sdk.sessions.HandBack`).
        """
        pr_text = self.pr_text if pr_text is None else pr_text
        outside: dict[str, list[str]] = {}
        ended: StepResult | None = None  # how the session ended, for its checkpoint; None when it raised
        since: dict[str, str] | None = None  # each clone's head at the start, for what the step changed
        try:
            if self.paths:
                await run.checkpoints.limit_to(self.paths)
            if self.writes:  # a limit read them already
                limit = run.checkpoints.limit
                since = dict(limit.since) if self.paths and limit is not None else await run.checkpoints.heads()
            prompt = prompt or run.stage(self.id).prompt or self.prompt  # the workflow file's prompt over the code's
            step = await run.agents.session(
                self.id,
                prompt,
                context,
                pr_text=pr_text,
                ask=self.ask,
                writes=self.writes,
                harness=call_harness(self, harness) or self.harness,
                supersede_on_base_merge=supersede_on_base_merge,
                hand_back=hand_back,
            )
        except ActivityError as exc:  # timed out, interrupted twice, or the step could not start
            run.raise_if_stopped()
            if required:
                raise
            step = session_failed(exc)
            ended = step
        else:
            ended = step
        finally:
            try:
                if self.writes:  # the session's uncommitted work is committed first, as WIP, passed or not
                    stopped = run.stop_requested()
                    attempt = run.attempts(self.id)
                    wip = wip_message(self.id, attempt, ended, stopped=stopped)
                    changes = (
                        None if since is None else StepChangesInput(stage_id=self.id, attempt=attempt, since=since)
                    )
                    await run.checkpoints.checkpoint(wip=wip, changes=changes)
            finally:
                if self.paths:
                    outside = run.checkpoints.unlimit()
        if outside:
            step = await run.checkpoints.refuse_step(self.id, step, outside, self.paths)
        elif self.writes:
            step = await run.checkpoints.record_changes(step)
        return self.parse(step)

    def parse(self, step: StepResult) -> AgentResult[A]:
        """Parse a passed step's answer; one that does not parse makes the step `failed_error`. A superseded one has none."""
        if self.answer is None or step.outcome != StepOutcome.PASSED or is_superseded(step):
            return AgentResult(step=step)
        try:
            answer = self.answer.model_validate({k: step.outputs.get(k) for k in self.answer.model_fields})
        except ValidationError as exc:
            summary = limit_text(f"the {self.id} ended without a valid structured answer: {exc}", SUMMARY_MAX_BYTES)
            return AgentResult(step=step.model_copy(update={"outcome": StepOutcome.FAILED_ERROR, "summary": summary}))
        return AgentResult(step=step, answer=answer)
