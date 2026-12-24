"""
An experiment's numbers per arm (`docs/spec/experiments.md`, Experiments): what its analysis reads.

Each exposed run (`ArmRun`) has its built-in measures (`MEASURES`, from what fact records of every run) and the latest
value of each of its scores. An arm (`ArmSummary`) compares by medians with a bootstrap interval (`Estimate`): fact's
volume is small, so a mean would follow one outlier, and the interval says how far the median could move. The same per
work type and per complexity, since a variant may help one sort of task and hurt another. The bootstrap is seeded, so
the same runs always give the same intervals.
"""

import random
import statistics
from collections.abc import Callable, Iterable, Sequence

from pydantic import BaseModel, ConfigDict, Field

# the built-in measures of a run, each a number (`ArmRun.measures`)
MEASURES = (
    "cost_usd",
    "wall_seconds",
    "machine_seconds",
    "human_wait_seconds",
    "human_touches",
    "turns",
    "steps",  # every step attempt: retries, fixes and review rounds included
    "succeeded",  # 1 when it ended `succeeded`, else 0: the median of an arm is its majority
)
RESAMPLES = 1000
LEVEL = 0.9  # the interval's coverage
SEED = "fact-experiment"  # the bootstrap's: the same runs give the same intervals


class ReadExperimentInput(BaseModel):
    """`read_experiment`: the experiment the analysis run `run_id` analyses, read by its task (`GET .../experiment`)."""

    model_config = ConfigDict(frozen=True)

    run_id: str


class Estimate(BaseModel):
    """A median over `n` runs, with its bootstrap interval (`low` to `high`, `LEVEL` coverage)."""

    n: int
    median: float
    low: float
    high: float


class ArmRun(BaseModel):
    """One exposed, ended live run: its arm, where it was exposed, its task's sort and its measures and scores."""

    run_id: str
    variant: str
    stage: str | None = None  # the stage it had reached when exposed
    task_key: str
    work_type: str | None = None
    complexity: str | None = None
    outcome: str | None = None
    measures: dict[str, float] = Field(default_factory=dict)
    scores: dict[str, float] = Field(default_factory=dict)  # each score's latest value, by name


class ArmSummary(BaseModel):
    """An arm's exposed runs: how many, how they ended, and the estimates of each measure and score, whole and split."""

    variant: str
    runs: int = 0
    outcomes: dict[str, int] = Field(default_factory=dict)
    measures: dict[str, Estimate] = Field(default_factory=dict)
    scores: dict[str, Estimate] = Field(default_factory=dict)
    by_work_type: dict[str, dict[str, Estimate]] = Field(default_factory=dict)  # each measure and score, by work type
    by_complexity: dict[str, dict[str, Estimate]] = Field(default_factory=dict)


class TranscriptSample(BaseModel):
    """The end of one agent step's transcript of a sampled run (cut, saying so), for the agent to explain differences."""

    run_id: str
    variant: str
    stage_id: str
    text: str


class ExperimentData(BaseModel):
    """Everything an analysis reads: the experiment's declaration, its arms, its exposed runs and sampled transcripts."""

    project: str
    experiment: str
    description: str = ""
    declared: bool = True  # still in the project's `.fact/project.yaml`; False: ended, its history in its runs
    variants: dict[str, float] = Field(default_factory=dict)  # each variant's probability, as declared
    scorers: list[str] = Field(default_factory=list)
    arms: list[ArmSummary] = Field(default_factory=list)
    runs: list[ArmRun] = Field(default_factory=list)
    transcripts: list[TranscriptSample] = Field(default_factory=list)
    unscored: dict[str, int] = Field(default_factory=dict)  # how many of `runs` each of `scorers` left without a score


def estimate(values: Sequence[float], seed: str = SEED) -> Estimate | None:
    """Return the median of `values` with its bootstrap interval; None for no value."""
    if not values:
        return None
    middle = statistics.median(values)
    if len(values) == 1:
        return Estimate(n=1, median=middle, low=middle, high=middle)
    rng = random.Random(f"{seed}:{len(values)}")  # noqa: S311 - a statistic, not a secret
    medians = sorted(statistics.median(rng.choices(values, k=len(values))) for _ in range(RESAMPLES))
    tail = (1 - LEVEL) / 2
    low, high = medians[int(tail * (RESAMPLES - 1))], medians[round((1 - tail) * (RESAMPLES - 1))]
    return Estimate(n=len(values), median=middle, low=low, high=high)


def _estimates(runs: Sequence[ArmRun], read: Callable[[ArmRun], dict[str, float]]) -> dict[str, Estimate]:
    names = sorted({name for run in runs for name in read(run)})
    found: dict[str, Estimate] = {}
    for name in names:
        if (got := estimate([read(run)[name] for run in runs if name in read(run)], name)) is not None:
            found[name] = got
    return found


def _split(runs: Sequence[ArmRun], key: Callable[[ArmRun], str | None]) -> dict[str, dict[str, Estimate]]:
    groups: dict[str, list[ArmRun]] = {}
    for run in runs:
        groups.setdefault(key(run) or "unknown", []).append(run)
    return {
        group: _estimates(members, lambda run: {**run.measures, **run.scores})
        for group, members in sorted(groups.items())
    }


def summarise(variant: str, runs: Sequence[ArmRun]) -> ArmSummary:
    """Return the arm `variant` of `runs` (each of that arm)."""
    outcomes: dict[str, int] = {}
    for run in runs:
        outcomes[run.outcome or "unknown"] = outcomes.get(run.outcome or "unknown", 0) + 1
    return ArmSummary(
        variant=variant,
        runs=len(runs),
        outcomes=outcomes,
        measures=_estimates(runs, lambda run: run.measures),
        scores=_estimates(runs, lambda run: run.scores),
        by_work_type=_split(runs, lambda run: run.work_type),
        by_complexity=_split(runs, lambda run: run.complexity),
    )


def arms(variants: Iterable[str], runs: Sequence[ArmRun]) -> list[ArmSummary]:
    """Return the default arm, then each variant's in order, then any other arm a run was exposed in (ended ones)."""
    order = ["default", *variants]
    order += sorted({run.variant for run in runs} - set(order))
    return [summarise(variant, [run for run in runs if run.variant == variant]) for variant in order]
