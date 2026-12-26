"""
What a comparison measured (`docs/spec/benchmarks.md`, Results): numbers alone, from the runs that count for it.

How many of an arm's runs succeeded comes first. Cost, machine time and scores are the medians of those that succeeded
alone, and an arm with none has none: a run that gave up is cheap, and would make its variant look cheap. A run with a
step of unknown cost has no cost here.

Each task is compared with itself, then the changes are combined, so a large task does not hide a small one. A cost's
or a time's change is relative (-0.2: a fifth less), combined as a geometric mean, so that twice and half cancel out;
a score's is a difference, as a score may be zero, combined as a mean. An arm's own value over several tasks is the
mean of its tasks' medians; only its change compares the arms on the same tasks.

A change is *clear* when the runs tell the two arms apart: were they the same, each task's runs could have been dealt to
them any other way, and few of those ways (`CHANCE`) change as much on the same side. They are ranked by the arms'
means, as many ways share a median. One run each on a few tasks, or two of an arm on one task, are never clear: there
are too few ways to deal them.
"""

import itertools
import math
import random
import statistics
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field

from fact.core.experiments import DEFAULT_VARIANT
from pydantic import BaseModel, Field

type _Pair = tuple[list[float], list[float]]  # what a task's runs of an arm read, then the default's

ENOUGH = (
    5  # an arm's ended runs before its numbers say anything, as an experiment's arms (`docs/as-built/web-pages.md`)
)
DRAWS = 200
CHANCE = 0.05  # on each side


@dataclass(frozen=True)
class MeasuredRun:
    """A run that counts, with what it measured."""

    task_key: str
    arm: str
    ended: bool
    succeeded: bool
    cost_usd: float | None = None  # None: not known whole
    machine_seconds: float = 0
    scores: dict[str, float] = field(default_factory=dict)


class ComparedMeasure(BaseModel):
    """A measure of an arm, and how it changed against the default on the same tasks."""

    value: float
    # relative for a cost or a time (-0.2: a fifth less), a difference for a score; None: the default's own, or no task
    # both have it on
    change: float | None = None
    tasks: int = 0  # how many tasks that change was read on
    clear: bool = False  # the runs tell that change from chance


class ArmResult(BaseModel):
    """An arm's runs, over every task or one: how many ended and succeeded, then what the successful ones measured."""

    variant: str  # `default` for the default
    ended: int = 0
    running: int = 0
    succeeded: int = 0
    cost_usd: ComparedMeasure | None = None
    machine_seconds: ComparedMeasure | None = None
    scores: dict[str, ComparedMeasure] = Field(default_factory=dict)


@dataclass(frozen=True)
class _Reading:
    """How a measure is read from a run, compared on a task and combined over tasks."""

    of: Callable[[MeasuredRun], float | None]
    change: Callable[[float, float], float | None]
    combine: Callable[[Sequence[float]], float]


def _ratio(value: float, default: float) -> float | None:
    return value / default if value > 0 and default > 0 else None


def _relative(of: Callable[[MeasuredRun], float | None]) -> _Reading:
    return _Reading(of, _ratio, lambda ratios: statistics.geometric_mean(ratios) - 1)


def _score(name: str) -> _Reading:
    return _Reading(lambda run: run.scores.get(name), lambda value, default: value - default, statistics.fmean)


COST, TIME = _relative(lambda run: run.cost_usd), _relative(lambda run: run.machine_seconds)


def _values(runs: Sequence[MeasuredRun], task: str, arm: str, reading: _Reading) -> list[float]:
    """Return what the arm's successful runs of the task read."""
    own = [run for run in runs if run.succeeded and run.task_key == task and run.arm == arm]
    return [value for run in own if (value := reading.of(run)) is not None]


def _splits(pair: _Pair) -> Iterator[_Pair]:
    """Every way to deal a task's runs to its two arms, as many to each as it has."""
    runs, size = [*pair[0], *pair[1]], len(pair[0])
    for chosen in itertools.combinations(range(len(runs)), size):
        yield [runs[i] for i in chosen], [run for i, run in enumerate(runs) if i not in chosen]


def _shuffled(pair: _Pair, rng: random.Random) -> _Pair:
    runs, size = [*pair[0], *pair[1]], len(pair[0])
    rng.shuffle(runs)
    return runs[:size], runs[size:]


def _dealt(pairs: Sequence[_Pair]) -> Iterable[Sequence[_Pair]]:
    """Return every way to deal the tasks' runs to the arms, or `DRAWS` at random when there are more."""
    if math.prod(math.comb(len(own) + len(default), len(own)) for own, default in pairs) <= DRAWS:
        return itertools.product(*(_splits(pair) for pair in pairs))
    rng = random.Random(len(pairs))  # noqa: S311 - a statistic, the same at each read
    return [pairs, *([_shuffled(pair, rng) for pair in pairs] for _ in range(DRAWS - 1))]


def _mean_change(pairs: Sequence[_Pair], reading: _Reading) -> float | None:
    """Return the change of the means over `pairs`; None when it can be read on none."""
    means = [(statistics.fmean(own), statistics.fmean(default)) for own, default in pairs]
    changes = [change for own, default in means if (change := reading.change(own, default)) is not None]
    return reading.combine(changes) if changes else None


def _is_clear(pairs: Sequence[_Pair], change: float, reading: _Reading) -> bool:
    """Whether `change`, over `pairs` (each a task's values of an arm and of the default), is more than chance."""
    found = _mean_change(pairs, reading)
    if found is None:
        return False
    changes = [_mean_change(dealt, reading) for dealt in _dealt(pairs)]
    as_far = sum(each is None or (each >= found if change > 0 else each <= found) for each in changes)
    return as_far <= len(changes) * CHANCE


def _measure(runs: Sequence[MeasuredRun], arm: str, tasks: Sequence[str], reading: _Reading) -> ComparedMeasure | None:
    values: list[float] = []
    changes: list[float] = []
    pairs: list[_Pair] = []
    for task in tasks:
        own, default = (_values(runs, task, each, reading) for each in (arm, DEFAULT_VARIANT))
        if not own:
            continue
        values.append(statistics.median(own))
        if not default or arm == DEFAULT_VARIANT:
            continue
        if (changed := reading.change(values[-1], statistics.median(default))) is not None:
            changes.append(changed)
            pairs.append((own, default))
    if not values:
        return None
    change = reading.combine(changes) if changes else None
    return ComparedMeasure(
        value=statistics.fmean(values),
        change=change,
        tasks=len(changes),
        clear=change is not None and _is_clear(pairs, change, reading),
    )


def results(
    runs: Sequence[MeasuredRun], arms: Sequence[str], tasks: Sequence[str], scores: Sequence[str]
) -> list[ArmResult]:
    """Return each arm's result over `tasks`, in the order of `arms`; `scores` the names to read, in order."""
    found: list[ArmResult] = []
    for arm in arms:
        own = [run for run in runs if run.arm == arm and run.task_key in tasks]
        measured = {name: _measure(runs, arm, tasks, _score(name)) for name in scores}
        found.append(
            ArmResult(
                variant=arm,
                ended=sum(run.ended for run in own),
                running=sum(not run.ended for run in own),
                succeeded=sum(run.succeeded for run in own),
                cost_usd=_measure(runs, arm, tasks, COST),
                machine_seconds=_measure(runs, arm, tasks, TIME),
                scores={name: each for name, each in measured.items() if each is not None},
            )
        )
    return found


def too_few(found: Sequence[ArmResult]) -> bool:
    """Whether an arm has too few ended runs for the comparison to conclude."""
    return any(arm.ended < ENOUGH for arm in found)
