"""
What a run did, as SQL over its row, its steps and its outputs: the one definition Insights counts and Runs filters by.

Every expression is correlated on `runs.id`, so it goes in a `select(Run, ...)`'s columns (Insights reads each run's
bucket, failed stage and whether it needed a person) or in its `where` (the Runs list's filters,
`fact.api.run_rows`). An Insights count and the Runs list filtered the same way cannot drift apart: they read the same
expression (`docs/spec/11-ui-and-notifications.md`, Insights navigation, drill-down and numbers).

- A run's classification is the `route` the latest labeling step (a `github` step with a `classification` output)
  gave its change set, `auto_merge` or `human_review`; none without a change set.
- Its bucket: its change set merged with `auto_merge` (`auto_merged`), merged otherwise (`human_review`), outcome
  `failed` or `needs_human` (`failed`), anything else (`other`, runs still going included).
- A finished run needed a person when it has a finished `gate` step (a person answered it), someone touched it (an
  instruction, a stop: `human_touches`), it ended `stopped`, or its change set was classified `human_review`.
- A failed run (`failed` or `needs_human`) failed at the stage of its last step that ended any way but `passed`, else
  at its last step.
- A run's attempts at a stage are its step rows of that stage; it reached the stage with one or more.
- A run merged in a window when a change set of its was recorded `merged` in it (the output row's `updated_at`, as
  PRs merged per day counts it, `fact.api.insight_merges`); a person acted on it before the merge when someone touched
  it (`human_touches`), answered a gate or it waited for a review (a `wait_for_review` step).
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from fact.core.enums import ChangeSetState, OutputType, RunOutcome, RunStatus, StepExecutor, StepOutcome, StepStatus
from fact.core.models import Run, RunOutputRow, Step
from sqlalchemy import ColumnElement, and_, case, exists, func, not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

FAILED = (RunOutcome.FAILED, RunOutcome.NEEDS_HUMAN)
REVIEW_STAGE = "wait_for_review"  # `ChangeSet`'s stage waiting for a person's review (`fact.sdk.review_wait`)
ROUTES = ("auto_merge", "human_review")  # the routes classify chooses


class Bucket(StrEnum):
    """How a run ended, as Insights' runs per day stacks it."""

    AUTO_MERGED = "auto_merged"
    HUMAN_REVIEW = "human_review"
    OTHER = "other"
    FAILED = "failed"


class Merge(StrEnum):
    """A change set's classification: the label classify put on its PRs."""

    AUTO_MERGED = "auto_merged"  # `fact:auto-merge`
    HUMAN_REVIEW = "human_review"  # `fact:needs-review`


class MergedBy(StrEnum):
    """Whether a person acted on a run before its change set merged, as PRs merged per day splits it."""

    PERSON = "person"
    NO_PERSON = "no_person"


MERGE_ROUTES = {Merge.AUTO_MERGED: "auto_merge", Merge.HUMAN_REVIEW: "human_review"}


def _has_change_set() -> ColumnElement[bool]:
    return exists().where(RunOutputRow.run_id == Run.id, RunOutputRow.output_type == OutputType.CHANGE_SET)


def change_set_state() -> ColumnElement[Any]:
    """Return the state of the run's change set (its first `change_set` output); NULL without one."""
    found = (
        select(RunOutputRow.state)
        .where(RunOutputRow.run_id == Run.id, RunOutputRow.output_type == OutputType.CHANGE_SET)
        .order_by(RunOutputRow.id)
        .limit(1)
    )
    return found.scalar_subquery()


def classification() -> ColumnElement[Any]:
    """Return the route classify last gave the run's change set (`ROUTES`); NULL without a change set or a classification."""
    route = Step.outputs[("classification", "route")].as_string()
    latest = (
        select(route)
        .where(
            Step.run_id == Run.id,
            Step.executor == StepExecutor.GITHUB,
            Step.outputs.is_not(None),
            route.in_(ROUTES),
        )
        .order_by(Step.ended_at.desc(), Step.attempt.desc(), Step.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    return case((_has_change_set(), latest), else_=None)


def bucket() -> ColumnElement[Any]:
    """Return the run's `Bucket`."""
    merged = change_set_state() == ChangeSetState.MERGED
    return case(
        (merged, case((classification() == "auto_merge", Bucket.AUTO_MERGED.value), else_=Bucket.HUMAN_REVIEW.value)),
        (Run.outcome.in_(FAILED), Bucket.FAILED.value),
        else_=Bucket.OTHER.value,
    )


def in_bucket(value: Bucket) -> ColumnElement[bool]:
    return bucket() == value.value


def merged_as(value: Merge) -> ColumnElement[bool]:
    """Match a run whose change set was classified `value`, merged or not."""
    return classification() == MERGE_ROUTES[value]


def _touched_by_person() -> ColumnElement[bool]:
    answered = exists().where(
        Step.run_id == Run.id, Step.executor == StepExecutor.GATE, Step.status == StepStatus.FINISHED
    )
    reviewed = func.coalesce(classification() == "human_review", False)
    return or_(answered, Run.human_touches > 0, Run.outcome == RunOutcome.STOPPED, reviewed)


def needed_person() -> ColumnElement[bool]:
    """Match a finished run a person had to act on."""
    return and_(Run.status == RunStatus.FINISHED, _touched_by_person())


def needed_no_person() -> ColumnElement[bool]:
    """Match a finished run no person had to act on."""
    return and_(Run.status == RunStatus.FINISHED, not_(_touched_by_person()))


def merged_between(start: datetime | None = None, end: datetime | None = None) -> ColumnElement[bool]:
    """Match a run with a change set recorded `merged` in [`start`, `end`) (each bound when given)."""
    window = [RunOutputRow.updated_at >= start] if start is not None else []
    window += [RunOutputRow.updated_at < end] if end is not None else []
    return exists().where(
        RunOutputRow.run_id == Run.id,
        RunOutputRow.output_type == OutputType.CHANGE_SET,
        RunOutputRow.state == ChangeSetState.MERGED,
        *window,
    )


def acted_before_merge() -> ColumnElement[bool]:
    """Match a run a person acted on before its change set merged: touched, a gate answered or a wait for review."""
    gated = or_(
        Step.stage_id == REVIEW_STAGE, and_(Step.executor == StepExecutor.GATE, Step.status == StepStatus.FINISHED)
    )
    return or_(Run.human_touches > 0, exists().where(Step.run_id == Run.id, gated))


def merged_by(value: MergedBy) -> ColumnElement[bool]:
    acted = acted_before_merge()
    return acted if value == MergedBy.PERSON else not_(acted)


def failed_stage() -> ColumnElement[Any]:
    """Return the stage the run failed at; NULL unless it failed (`FAILED`) with a step."""
    bad = and_(Step.outcome.is_not(None), Step.outcome != StepOutcome.PASSED)
    when = func.coalesce(Step.ended_at, Step.started_at, Step.queued_at)
    last = (
        select(Step.stage_id)
        .where(Step.run_id == Run.id)
        .order_by(case((bad, 1), else_=0).desc(), when.desc().nulls_last(), Step.attempt.desc(), Step.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    return case((Run.outcome.in_(FAILED), last), else_=None)


def failed_at(stage_id: str) -> ColumnElement[bool]:
    return failed_stage() == stage_id


def attempts(run_id: ColumnElement[Any], stage_id: ColumnElement[Any] | str) -> ColumnElement[Any]:
    """How many attempts (step rows) the run made of the stage."""
    attempt = aliased(Step)
    found = select(func.count(attempt.id)).where(attempt.run_id == run_id, attempt.stage_id == stage_id)
    return found.scalar_subquery()


def attempts_between(stage_id: str, least: int | None = None, most: int | None = None) -> ColumnElement[bool]:
    """Match a run that reached the stage, with at least `least` attempts and at most `most` there (each when given)."""
    count = attempts(Run.id, stage_id)
    return and_(count >= max(least or 1, 1), *([count <= most] if most is not None else []))


def reached(stage_id: str) -> ColumnElement[bool]:
    return attempts_between(stage_id)


@dataclass(frozen=True)
class RunFacts:
    """What Insights counts of one run, read through the expressions above."""

    bucket: Bucket
    needed_person: bool
    failed_stage: str | None
    attempts: dict[str, int] = field(default_factory=dict)  # by stage id, the stages it reached


async def run_facts(session: AsyncSession, run_ids: Sequence[str]) -> dict[str, RunFacts]:
    """Each run's `RunFacts`."""
    if not run_ids:
        return {}
    pairs = select(Step.run_id, Step.stage_id, attempts(Step.run_id, Step.stage_id)).where(Step.run_id.in_(run_ids))
    reached_stages: dict[str, dict[str, int]] = defaultdict(dict)
    for run_id, stage_id, count in (await session.execute(pairs.distinct())).all():
        reached_stages[run_id][stage_id] = count
    query = select(Run.id, bucket(), needed_person(), failed_stage()).where(Run.id.in_(run_ids))
    return {
        run_id: RunFacts(Bucket(found), bool(needed), stage, reached_stages.get(run_id, {}))
        for run_id, found, needed, stage in (await session.execute(query)).all()
    }
