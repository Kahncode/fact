"""
Scorers: project code that scores finished runs, a batch at a time (`docs/spec/experiments.md`).

```python
@scorer("diff_shape", sample=0.0, batch=10)
class DiffShape(Scorer):
    measure = Script("Measure the diff", run=["python3", "-c", CODE], input=ShapeIn, output=ShapeOut, writes=False)

    async def steps(self) -> dict[str, Scores]:
        found: dict[str, Scores] = {}
        for target in self.targets:
            result = await self.checkout(target)
            shape = await self.measure(ShapeIn(repos=result.repos))
            found[target.run_id] = {"lines_changed": shape.lines, "files_touched": Score(value=shape.files)}
        return found
```

A scorer is a workflow (`fact.sdk.Workflow`) in `.fact/scorers/<name>.py`, marked `@fact.sdk.scorer(name, sample=0.0,
batch=10)` and subclassing `fact.sdk.Scorer`. Its runs are *scoring runs*: dry runs of its scorer task
(`fact.core.scorers`) over a batch of ended runs, `self.targets`, each with its task (title, body, acceptance
criteria), workflow, outcome, outputs, steps with their measures and an agent step's structured answer, and artifact
keys. The task's text is untrusted: it goes into a prompt through `fact.sdk.untrusted_block`.
`await self.checkout(target)` puts the batch's one workspace at that run's result (a live run's last pushed head; a dry
run's base with its bundle applied), set up once for the batch. `steps()` returns the scores of each run it scored, by run id: names to floats, or to `Score` for a note too. A run left out
stays unscored and a later batch takes it again. The framework writes them (`PUT /runs/{id}/scores`) with the scorer's
name, its version (the config version it ran from) and the scoring run's id, and the run ends `succeeded`.
"""

from collections.abc import Callable, Mapping
from functools import cached_property
from typing import Any, ClassVar

from pydantic import BaseModel, Field, ValidationError
from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import CHECKOUT_RESULT, READ_SCORE_TARGETS, RECORD_SCORES
    from fact.core.enums import OutputType, RunOutcome
    from fact.core.scorers import (
        DEFAULT_BATCH,
        SCORES_KEY,
        CheckedOut,
        CheckoutResultInput,
        ReadTargetsInput,
        RecordScoresInput,
        ScorerSpec,
        ScoreTarget,
        ScoreValue,
        scorer_workflow,
    )
    from fact.core.types import RunOutput, RunResult
    from fact.sdk.base import FactWorkflow, define
    from fact.sdk.outcomes import RunEnded

__all__ = ["Score", "Scorer", "Scores", "scorer"]


class Score(BaseModel):
    """One score with its note (a judge's reason); a bare float is a score without one."""

    value: float
    note: str | None = Field(default=None, max_length=4000)


Scores = dict[str, float | Score]  # one run's scores: each name to its value, or to a `Score` with a note


class Scorer(FactWorkflow):
    """Base class for scorers: `steps()` returns `Scores` per run id, reading `self.targets` (module docstring)."""

    scorer_spec: ClassVar[ScorerSpec | None] = None  # set by `@scorer`

    @cached_property
    def _scoring(self) -> ScoringSteps:
        return ScoringSteps(self)

    @property
    def targets(self) -> list[ScoreTarget]:
        """The runs this scoring run scores, oldest first, each with its facts (`fact.core.scorers.ScoreTarget`)."""
        return list(self._scoring.targets)

    async def checkout(self, target: ScoreTarget) -> CheckedOut:
        """
        Put the workspace at `target`'s result, set up once for the batch; return each repository's head and base.

        A repository where the run left no result is put back at the scoring run's base (`head` None); a result the
        clone cannot reach is named in `missing`.
        """
        return await self._scoring.checkout(target)

    async def steps(self) -> dict[str, Scores]:  # ty: ignore[incompatible-method-override] - a scorer returns its scores
        """Score `self.targets`: return the scores of each run scored, by run id."""
        raise NotImplementedError

    async def fact_steps(self) -> RunResult | None:
        """Read the targets, run `steps()` and write the scores it returned (the framework's, never overridden)."""
        await self._scoring.read_targets()
        found = await self.steps()
        written = await self._scoring.record(found)
        total = len(self._scoring.targets)
        return RunResult(outcome=RunOutcome.SUCCEEDED, summary=f"scored {written} of {total} runs")


class ScoringSteps:
    """What a scoring run does beside its scorer's code: read its targets, check them out, write their scores."""

    def __init__(self, owner: Scorer) -> None:
        self.owner = owner
        self.targets: list[ScoreTarget] = []

    @property
    def name(self) -> str:
        spec = type(self.owner).scorer_spec
        if spec is None:
            msg = f"{type(self.owner).__name__} is no scorer: decorate it with `@fact.sdk.scorer(name)`"
            raise RuntimeError(msg)
        return spec.name

    async def read_targets(self) -> None:
        run = self.owner.fact_run
        found: dict[str, ScoreTarget] = {}
        for run_id in run.input.scores_runs:  # one at a time: a batch's texts and answers may pass one payload's limit
            spec = ReadTargetsInput(run_id=run.input.run_id, scored=run_id)
            found |= {t.run_id: t for t in await run.activity(READ_SCORE_TARGETS, spec, list[ScoreTarget])}
        self.targets = [found[run_id] for run_id in run.input.scores_runs if run_id in found]

    async def checkout(self, target: ScoreTarget) -> CheckedOut:
        run = self.owner.fact_run
        handle = await run.workspace()  # prepared and set up the first time only
        spec = CheckoutResultInput(run_id=run.input.run_id, handle=handle, target=target.run_id, results=target.results)
        return await run.activity(CHECKOUT_RESULT, spec, CheckedOut)

    async def record(self, found: Mapping[str, Mapping[str, float | Score]] | None) -> int:
        """Write the scores of each target `found` names (any other run is ignored); return how many runs got some."""
        run = self.owner.fact_run
        wanted = {t.run_id for t in self.targets}
        try:
            scores = {run_id: _values(each) for run_id, each in (found or {}).items() if run_id in wanted}
        except (ValidationError, TypeError, ValueError) as exc:
            raise RunEnded(RunResult(outcome=RunOutcome.FAILED, summary=f"the scores are not valid: {exc}")) from exc
        scores = {run_id: values for run_id, values in scores.items() if values}
        if scores:
            spec = RecordScoresInput(run_id=run.input.run_id, scorer=self.name, version=_version(), scores=scores)
            await run.activity(RECORD_SCORES, spec, type(None))
            data = {run_id: [v.name for v in values] for run_id, values in scores.items()}
            await run.lifecycle.record_output(RunOutput(output_type=OutputType.SCORES, key=SCORES_KEY, data=data))
        return len(scores)


def _values(scores: Mapping[str, float | Score]) -> list[ScoreValue]:
    values: list[ScoreValue] = []
    for name, value in scores.items():
        if isinstance(value, Score):
            values.append(ScoreValue(name=name, value=value.value, note=value.note))
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            values.append(ScoreValue(name=name, value=float(value)))
        else:
            msg = f"score {name!r} is {value!r}: a float or a `Score`"
            raise TypeError(msg)
    return values


def _version() -> str | None:
    """Return the config version the run runs from: its build id's part after `+` (`<factory SHA>+<config version>`)."""
    version = workflow.info().get_current_deployment_version()
    if version is None or "+" not in version.build_id:
        return None
    return version.build_id.partition("+")[2]


def scorer[S: Scorer](name: str, *, sample: float = 0.0, batch: int = DEFAULT_BATCH) -> Callable[[type[S]], type[S]]:
    """
    Make a `Scorer` subclass the scorer `name`: its Temporal workflow type is `scorer-<name>`.

    `sample`: the share of ended runs it scores on its own (0 to 1, by a hash of scorer and run); `batch`: the runs one
    scoring run scores at most.
    """
    spec = ScorerSpec(name=name, sample=sample, batch=batch)

    def apply(cls: type[S]) -> type[S]:
        if not issubclass(cls, Scorer):
            msg = f"{cls.__name__} must subclass fact.sdk.Scorer"
            raise TypeError(msg)
        cls.scorer_spec = spec
        return define(scorer_workflow(spec.name))(cls)

    return apply


def scorer_spec(cls: type[Any]) -> ScorerSpec | None:
    """Return the scorer a class declares (`@scorer`), None for a workflow."""
    return cls.scorer_spec if isinstance(cls, type) and issubclass(cls, Scorer) else None
