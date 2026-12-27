"""
Scorers (`docs/spec/experiments.md`, Scorers): project code that scores finished runs, a batch at a time.

A scorer is a small workflow in `.fact/scorers/<name>.py` (`fact.sdk.scorer`). Its *scorer task*, the internal task
`fact:<project>/scorer-<name>`, is made when a worker first reports it (`ScorerSpec`, with each new config version's
repositories) and runs its *scoring runs*: dry runs (trigger `score`) of its workflow, `scorer-<name>`, over a batch of
ended runs, named in `RunInput.scores_runs`. Never ready for the scheduler, never closed while the scorer exists, not
in the Tasks list.

A scoring run reads each scored run's facts (`ScoreTarget`: its task with its text, workflow, outcome, outputs, steps
with their measures, structured answers and artifact keys, and where its result is, `TargetResult`), puts its one workspace at each result in turn
(`CheckoutResultInput`) and writes the scores it found (`RecordScoresInput`), each named with its scorer and version.

Which runs a scorer scores: its *waiting runs*, the ended runs something asks it for (its `sample`, by a hash of
scorer and run as experiments assign, `sampled`; a benchmark's fill; a stored Score past runs range; an experiment's
analysis) and has not had scored yet, each once per ask whatever its version (`fact.api.scorer_waits`).
"""

import re
from datetime import datetime
from decimal import Decimal
from typing import Any

from fact.core.db import Base
from fact.core.experiments import bucket
from fact.core.model_columns import _ts
from fact.core.types import WorkspaceHandle
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import JSON, Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

SCORERS_DIR = "scorers"  # `.fact/scorers/<name>.py`
SCORER_TASK_PREFIX = "scorer-"  # a scorer task's name: `scorer-<name>`, its key `fact:<project>/scorer-<name>`
SCORER_WORKFLOW_PREFIX = "scorer-"  # a scorer's Temporal workflow type: `scorer-<name>`
NAME_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,62}$"
_NAME = re.compile(NAME_PATTERN)
TASK_KEY = re.compile(r"^fact:[^/]+/scorer-([a-z0-9][a-z0-9_-]*)$")
DEFAULT_BATCH = 10
MAX_BATCH = 100
SCORE_NOTE_MAX_CHARS = 4000
SCORES_KEY = "scores"  # a scoring run's output: the names of the scores it wrote, by scored run


def valid_name(name: str) -> bool:
    """Whether `name` may name a scorer: lowercase letters, digits, `-` and `_`, as a task key and workflow type hold."""
    return bool(_NAME.fullmatch(name))


def scorer_task_name(name: str) -> str:
    """Return the name of scorer `name`'s task in its project (`fact:<project>/scorer-<name>`)."""
    return f"{SCORER_TASK_PREFIX}{name}"


def scorer_workflow(name: str) -> str:
    """Return the Temporal workflow type of scorer `name`: what its scoring runs run."""
    return f"{SCORER_WORKFLOW_PREFIX}{name}"


def is_scorer_task(key: str) -> bool:
    """Whether `key` names a scorer task: never ready for the scheduler, never in the Tasks list."""
    return TASK_KEY.fullmatch(key) is not None


def sampled(scorer: str, run_id: str, sample: float) -> bool:
    """Whether the scorer's `sample` rate asks for the run: the run's bucket for the scorer, as experiments hash."""
    return sample > 0 and bucket(f"scorer:{scorer}", run_id) < sample


class ScorerSpec(BaseModel):
    """A scorer as `@fact.sdk.scorer(name, sample=0.0, batch=10)` declares it, reported by the worker that loaded it."""

    model_config = ConfigDict(frozen=True)

    name: str = Field(pattern=NAME_PATTERN)
    sample: float = Field(default=0.0, ge=0.0, le=1.0)  # the share of ended runs it scores on its own
    batch: int = Field(default=DEFAULT_BATCH, ge=1, le=MAX_BATCH)  # the runs one scoring run scores at most


class ScorerRow(Base):
    """
    A scorer of a project, as the last worker that loaded its project reported it (`fact.api.scorer_tasks`).

    `version` is the config version it was reported with: scores of another version are another series. `ranges` are
    the stored Score past runs ranges (`[{"start": iso, "end": iso, "asked_at": iso, "version": str}]`), each asking it
    for the runs that ended in it and that `version`, its version when it was asked, had not scored.
    `deleted_at`: no longer in the project's `.fact/`; its task is closed, kept as history.

    `sample_read_*` say how far its sample was applied (`fact.api.scorer_waits.advance_sample`, which writes them
    together): the end time and id of the last run passed, the `sample` rate it was applied with (another one starts
    again), and `sample_read_open`, the sampled runs whose end may still be recorded before that one. None: not yet.
    """

    __tablename__ = "scorers"
    __table_args__ = (UniqueConstraint("project_id", "name", name="uq_scorers_project_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    task_key: Mapped[str] = mapped_column(String(300))
    sample: Mapped[float] = mapped_column(Float, default=0.0)
    batch: Mapped[int] = mapped_column(Integer, default=DEFAULT_BATCH)
    version: Mapped[str] = mapped_column(String(64))
    ranges: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = _ts(nullable=False, default_now=True)
    deleted_at: Mapped[datetime | None] = _ts()
    sample_read_rate: Mapped[float | None] = mapped_column(Float)
    sample_read_ended_at: Mapped[datetime | None] = _ts()
    sample_read_run_id: Mapped[str | None] = mapped_column(String(32))
    sample_read_open: Mapped[list[str] | None] = mapped_column(JSON)


class TargetStep(BaseModel):
    """One step of a scored run: its measures, its answer, and the artifact keys of its log, transcript and diff."""

    stage_id: str
    name: str | None = None
    attempt: int = 1
    executor: str
    outcome: str | None = None
    harness: str | None = None
    model: str | None = None
    seconds: float | None = None  # wall time, from its start to its end, or to its stage's next attempt if sooner
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: Decimal | None = None
    turns: int | None = None
    # an agent step's structured answer, whole, as the step recorded it (`steps.outputs`); None when it recorded none
    answer: dict[str, Any] | None = None
    log: str | None = None  # artifact keys
    transcript: str | None = None
    diff: str | None = None  # the step's changes (`steps.changes_ref`)


class TargetResult(BaseModel):
    """
    Where a scored run's result is in one repository.

    A live run's last pushed head (`head`, its base found in the clone); a dry run's base with its bundle applied
    (`base` and `bundle`, an artifact key); neither: the run left no result there.
    """

    full_name: str
    head: str | None = None
    base: str | None = None
    bundle: str | None = None


class ScoreTarget(BaseModel):
    """A run a scoring run scores, as `self.targets` lists it (`fact.sdk.Scorer`)."""

    run_id: str
    task_key: str
    task_title: str = ""
    task_body: str = ""  # whole, as the task's text is when the scoring run reads it; "" when fact does not hold it
    acceptance_criteria: list[str] = Field(default_factory=list)  # the checklist of the body, as a run's task has it
    workflow: str
    outcome: str | None = None
    trigger: str
    dry: bool = False
    started_at: datetime | None = None
    ended_at: datetime | None = None
    seconds: float = 0.0  # machine time
    cost_usd: Decimal = Decimal(0)
    outputs: dict[str, dict[str, Any]] = Field(default_factory=dict)  # by key: `output_type`, `state`, `url`, `data`
    steps: list[TargetStep] = Field(default_factory=list)
    results: list[TargetResult] = Field(default_factory=list)

    @property
    def artifacts(self) -> dict[str, list[str]]:
        """The artifact keys of its steps, by kind: `diff`, `transcripts` and `logs`, in step order."""
        return {
            "diff": [s.diff for s in self.steps if s.diff],
            "transcripts": [s.transcript for s in self.steps if s.transcript],
            "logs": [s.log for s in self.steps if s.log],
        }


class ReadTargetsInput(BaseModel):
    """
    `read_score_targets`: the facts of `scored`, one of the runs the scoring run `run_id` scores.

    One run at a time (`GET /runner/runs/{id}/score-targets?scored=`): a task's text and its steps' answers are whole,
    and a batch of them together could pass what one Temporal payload holds.
    """

    model_config = ConfigDict(frozen=True)

    run_id: str
    scored: str


class CheckoutResultInput(BaseModel):
    """`checkout_result`: put each repository of the scoring run's workspace at the scored run's result."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    handle: WorkspaceHandle
    target: str  # the scored run
    results: list[TargetResult]


class CheckedOutRepo(BaseModel):
    """One repository after `checkout_result`: its folder, the result checked out (None: none) and its base."""

    path: str
    head: str | None = None
    base: str | None = None


class CheckedOut(BaseModel):
    """The workspace at a scored run's result, by full name; `missing` names each result the clone could not reach."""

    repos: dict[str, CheckedOutRepo] = Field(default_factory=dict)
    missing: list[str] = Field(default_factory=list)


class ScoreValue(BaseModel):
    """One score of one run: a name, a float and an optional note (a judge's reason)."""

    name: str = Field(min_length=1, max_length=100)
    value: float
    note: str | None = Field(default=None, max_length=SCORE_NOTE_MAX_CHARS)

    @field_validator("value")
    @classmethod
    def _finite(cls, value: float) -> float:
        if value != value or value in {float("inf"), float("-inf")}:  # noqa: PLR0124 - NaN is the one value != itself
            msg = "a score is a finite number"
            raise ValueError(msg)
        return value


class RecordScoresInput(BaseModel):
    """`record_scores`: the scoring run's scores, by scored run, each written with its scorer and version."""

    model_config = ConfigDict(frozen=True)

    run_id: str  # the scoring run
    scorer: str
    version: str | None  # the config version it ran from
    scores: dict[str, list[ScoreValue]]
