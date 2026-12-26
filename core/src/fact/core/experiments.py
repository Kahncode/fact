"""
Experiments: alternative paths a share of a project's runs takes (`docs/spec/experiments.md`).

A project declares them under `experiments` in `.fact/project.yaml` (`ExperimentConfig`: its variants, a prose
`description` for the analysis agent, the `scorers` that score its exposed runs and an optional `analyze` cron). When a
run starts, `assign` gives it a variant or the default of each one, by hashing the experiment's name with the run's id
(a benchmark run takes every default but for the variant a comparison forces);
the run's *experiments* keep only those that gave a variant (`RunExperiments`). They are stored on the run
(`runs.experiments`) and passed in `RunInput.experiments`, which only the SDK reads: workflow code asks for one with
`self.experiment(name)`, whose first call per experiment records the run's *exposure* (`RecordExposureInput`, table
`run_exposures`, `fact.core.exposures`), of an experiment its project declares (`RunInput.declared_experiments`): a base's
code may read one its project does not declare, which gives the default and records nothing. Nothing outside workflow code reads them.
"""

import hashlib
import re
from collections.abc import Mapping
from typing import Any, Literal, Self

from croniter import croniter
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator

DEFAULT_VARIANT = "default"  # reserved: the project as it is, never a variant's name
NAME_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,62}$"  # an experiment's name: part of its analysis task's key
_NAME = re.compile(NAME_PATTERN)
CRON_FIELDS = 5  # `analyze`: minute, hour, day of month, month, day of week, in UTC
REPORT_KEY = "report"  # an analysis run's output: its `ExperimentReport`, or a comparison's `ComparisonReport`
_TOLERANCE = 1e-9  # probabilities such as 0.1 + 0.2 + 0.7 add up to a hair over 1
_HASH_BYTES = 8


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class VariantConfig(_Model):
    # the share of runs that get this variant; 0: none is assigned it, and it can still be forced (a comparison)
    probability: float = Field(ge=0, le=1)
    payload: dict[str, Any] = {}  # handed to the code as is


class ExperimentConfig(_Model):
    """One experiment's variants, in config order (the runs none of them takes get the default), and its analysis."""

    variants: dict[str, VariantConfig] = Field(min_length=1)
    # prose for the analysis agent: what is tried, what would count as a win, what to watch
    description: str = ""
    scorers: list[str] = []  # the scorers that score its exposed runs, in both arms, before each analysis
    analyze: str | None = None  # a 5-field cron (UTC): when its analysis runs on its own; None: only on demand

    @field_validator("scorers")
    @classmethod
    def _scorer_names(cls, value: list[str]) -> list[str]:
        if bad := [name for name in value if not _NAME.fullmatch(name)]:
            msg = f"scorers: {', '.join(bad)} is not a scorer's name"
            raise ValueError(msg)
        return value

    @field_validator("analyze")
    @classmethod
    def _cron(cls, value: str | None) -> str | None:
        if value is not None and (len(value.split()) != CRON_FIELDS or not croniter.is_valid(value)):
            msg = f"analyze: {value!r} is not a {CRON_FIELDS}-field cron expression (UTC)"
            raise ValueError(msg)
        return value

    @model_validator(mode="after")
    def _check_variants(self) -> Self:
        if DEFAULT_VARIANT in self.variants:
            msg = f"variants: {DEFAULT_VARIANT} is reserved for the runs no variant takes"
            raise ValueError(msg)
        total = sum(v.probability for v in self.variants.values())
        if total > 1 + _TOLERANCE:
            msg = f"variants: probabilities add up to {total:g}, over 1"
            raise ValueError(msg)
        return self


class Assignment(BaseModel):
    """The variant of an experiment a run got, with its payload."""

    model_config = ConfigDict(frozen=True)

    variant: str
    payload: dict[str, Any] = {}


RunExperiments = dict[str, Assignment]  # experiment name to the variant the run got; defaults are absent
_ADAPTER = TypeAdapter(RunExperiments)


def bucket(experiment: str, run_id: str) -> float:
    """Return a stable number in [0, 1) for this experiment and run: the same everywhere, independent per experiment."""
    digest = hashlib.sha256(f"{experiment}:{run_id}".encode()).digest()
    return int.from_bytes(digest[:_HASH_BYTES], "big") / (1 << (8 * _HASH_BYTES))


def assign_one(experiment: str, config: ExperimentConfig, run_id: str) -> Assignment | None:
    """Return the variant whose share of [0, 1), in config order, holds the run's bucket; None for the default."""
    point = bucket(experiment, run_id)
    upper = 0.0
    for name, variant in config.variants.items():
        upper += variant.probability
        if point < upper:
            return Assignment(variant=name, payload=variant.payload)
    return None


def assign(
    experiments: Mapping[str, ExperimentConfig],
    run_id: str,
    forced: tuple[str, str] | None = None,
    *,
    by_probability: bool = True,
) -> RunExperiments:
    """
    Return the run's experiments: each one that gave it a variant; `{}` when it got only defaults.

    `forced` (experiment, variant) overrides the hash for that experiment: the run gets that variant, or the default
    for `DEFAULT_VARIANT` (a comparison, Run on a task, a restart of a forced run). ValueError when the project
    declares no such experiment or variant. Without `by_probability` (a benchmark run), every experiment but the forced
    one gives the default.
    """
    found: RunExperiments = {}
    if by_probability:
        found = {name: a for name, config in experiments.items() if (a := assign_one(name, config, run_id)) is not None}
    if forced is None:
        return found
    experiment, variant = forced
    config = experiments.get(experiment)
    if config is None or (variant != DEFAULT_VARIANT and variant not in config.variants):
        msg = f"no variant {variant!r} of experiment {experiment!r} to force"
        raise ValueError(msg)
    found.pop(experiment, None)
    if variant != DEFAULT_VARIANT:
        found[experiment] = Assignment(variant=variant, payload=config.variants[variant].payload)
    return found


def valid_name(name: str) -> bool:
    """Whether `name` may name an experiment: lowercase letters, digits, `-` and `_`, as a task key holds."""
    return bool(_NAME.fullmatch(name))


def variant_of(experiments: RunExperiments, name: str) -> str:
    """Return the arm of experiment `name` the run is in: its variant's name, else `DEFAULT_VARIANT`."""
    got = experiments.get(name)
    return got.variant if got is not None else DEFAULT_VARIANT


def dump(experiments: RunExperiments) -> dict[str, Any]:
    """Return the run's experiments as plain JSON data, as stored on the run."""
    return _ADAPTER.dump_python(experiments, mode="json")


def load(raw: object) -> RunExperiments:
    """Read the run's experiments back from `dump`'s data."""
    return _ADAPTER.validate_python(raw)


class RecordExposureInput(BaseModel):
    """`record_exposure`: the run reached experiment `experiment` in arm `variant`, at stage `stage` (None: before any)."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    experiment: str = Field(pattern=NAME_PATTERN)
    variant: str
    stage: str | None = None


Recommendation = Literal["continue", "ship", "drop"]
Confidence = Literal["directional", "moderate", "strong"]


class ExperimentReport(BaseModel):
    """An analysis run's `report` output: what changed, how sure it is and what it recommends."""

    recommendation: Recommendation
    confidence: Confidence  # `directional` until the counts allow more
    summary: str = Field(min_length=1)  # one or two sentences
    report: str = Field(min_length=1)  # the whole report, markdown
