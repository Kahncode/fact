"""
What a comparison's analysis reads and answers (`docs/spec/benchmarks.md`, Results: The report).

`ComparisonData` is what fact's built-in `analyze` workflow gives its agent of a comparison that ended: each arm's
results over every task and per task, the tasks left out with why, its runs and sampled transcripts. An arm is a setup,
by its name (`fact.core.setups`). `ComparisonReport` is the agent's answer, the analysis run's `report` output: it ranks
every setup, the reference included, and names one next step. `ranking_problem` says what an answer lacks: which setups
were compared is not in its schema.
"""

from collections import Counter
from typing import Any, Literal

from fact.core.experiment_stats import ArmRun, TranscriptSample
from fact.core.experiments import DEFAULT_VARIANT
from fact.core.setups import NamedSetup
from pydantic import BaseModel, ConfigDict, Field

NextStep = Literal["ship", "try_live", "run_more", "drop"]
ADOPTING = ("ship", "try_live")  # the next steps that take a variant, never the default


class ReadComparisonInput(BaseModel):
    """`read_comparison`: the comparison the analysis run `run_id` reports on, read by its task (`GET .../comparison`)."""

    model_config = ConfigDict(frozen=True)

    run_id: str


class ComparedMeasure(BaseModel):
    """A measure of an arm, and how it changed against the reference on the same tasks."""

    value: float
    # relative for a cost or a time (-0.2: a fifth less), a difference for a score; None: the reference's own, or no
    # task both have it on
    change: float | None = None
    tasks: int = 0  # how many tasks that change was read on
    clear: bool = False  # the runs tell that change from chance


class ArmResult(BaseModel):
    """An arm's runs, over every task or one: how many ended and succeeded, then what the successful ones measured."""

    setup: str  # its name
    ended: int = 0
    running: int = 0
    succeeded: int = 0
    cost_usd: ComparedMeasure | None = None
    machine_seconds: ComparedMeasure | None = None
    scores: dict[str, ComparedMeasure] = Field(default_factory=dict)


class TaskResults(BaseModel):
    """A benchmark task of the comparison with each arm's results on it; none when it was left out."""

    key: str
    title: str | None = None
    left_out: str | None = None  # why it counts in no result
    results: list[ArmResult] = Field(default_factory=list)


class ComparisonData(BaseModel):
    """Everything a comparison's analysis reads."""

    project: str
    comparison: int  # its id
    experiment: str | None = None  # None: its setups are all the default, on several pools
    description: str = ""  # the experiment's, as declared now
    declared: bool = True  # the project still declares the experiment
    setups: list[NamedSetup]
    reference: str  # the name of the setup the others are compared with
    payloads: dict[str, dict[str, Any]] = Field(default_factory=dict)  # each variant's, as declared now
    ending: str  # `fact.core.comparisons.ComparisonEnding`
    end_reason: str | None = None  # why it ended early
    runs_each: int  # what each arm was to run on each task
    too_few_runs: bool = False
    # the machine most runs of a setup were on, where that differs between setups of one pool; else empty
    machines: dict[str, str] = Field(default_factory=dict)
    scorers: list[str] = Field(default_factory=list)
    unscored: dict[str, int] = Field(default_factory=dict)  # how many of `runs` each scorer left without a score
    results: list[ArmResult] = Field(default_factory=list)  # over every task that counts
    tasks: list[TaskResults] = Field(default_factory=list)
    runs: list[ArmRun] = Field(default_factory=list)  # those that count and ended
    transcripts: list[TranscriptSample] = Field(default_factory=list)


class RankedSetup(BaseModel):
    setup: str  # its name
    reason: str = Field(min_length=1)  # why it stands there, one line


class ComparisonReport(BaseModel):
    """An analysis run's `report` output on a comparison: the setups ranked, and one next step."""

    next_step: NextStep | None = None  # None: only pools were compared, and enough runs tell them apart
    best_setup: str  # the first of `ranking`
    summary: str = Field(min_length=1)  # one line
    ranking: list[RankedSetup] = Field(min_length=1)  # every setup once, the reference included, the best first
    report: str = Field(min_length=1)  # the whole report, markdown


def ranking_problem(report: ComparisonReport, data: ComparisonData) -> str | None:
    """Return why the report does not fit what was compared; None when it ranks each setup once, consistently."""
    names = [setup.name for setup in data.setups]
    ranked = [each.setup for each in report.ranking]
    if Counter(ranked) != Counter(names):
        return f"`ranking` must hold each of {', '.join(names)} exactly once; it held {', '.join(ranked)}."
    if report.best_setup != ranked[0]:
        return f"`best_setup` must be the first of `ranking`, {ranked[0]}; it was {report.best_setup}."
    return _step_problem(report, data)


def _step_problem(report: ComparisonReport, data: ComparisonData) -> str | None:
    """Return why the report's next step cannot be taken; None when it can."""
    step = report.next_step
    if data.experiment is None:
        if step in {None, "run_more"}:
            return None
        return f"`next_step` {step} acts on a variant, but only pools were compared: leave it out, or `run_more`."
    if step is None:
        return "`next_step` is missing."
    best = next(setup for setup in data.setups if setup.name == report.best_setup)
    if step in ADOPTING and best.variant == DEFAULT_VARIANT:
        return f"`next_step` {step} takes a variant, but the best was the default."
    return None
