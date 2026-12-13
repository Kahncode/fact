"""
What a run did, as SQL over its row, its steps and its outputs: the one definition Insights counts and Runs filters by.

Every expression is correlated on `runs.id`, so it goes in a `select(Run, ...)`'s columns (Insights reads each run's
bucket, failed stage and whether it needed a person) or in its `where` (the Runs list's filters,
`fact.api.run_rows`). An Insights count and the Runs list filtered the same way cannot drift apart: they read the same
expression (`docs/spec/11-ui-and-notifications.md`, Insights navigation, drill-down and numbers).

- How a run's change set merged is what its change set output records (`MergeReview`, the data's
  `MERGE_REVIEW_FIELD`): `auto_merged` (fact merged it with no person's review) or `human_review` (a maintainer
  approved it before fact merged it, or a person merged it); none unless it merged. A merged change set that records
  nothing counts as a human review: only what fact recorded merging alone is auto merged. A workflow's own steps (a
  classify step's route, the PR labels) are never read.
- Its bucket: its change set merged auto merged (`auto_merged`), merged with a human review (`human_review`), outcome
  `failed` or `needs_human` (`failed`), anything else (`other`, runs still going included).
- A finished run needed a person when it has a finished `gate` step (a person answered it), someone touched it (an
  instruction, a stop: `human_touches`), it ended `stopped`, it waited for a review (a `wait_for_review` step), or its
  change set merged with a human review.
- A failed run (`failed` or `needs_human`) failed at the stage of its last step that ended any way but `passed`, else
  at its last step.
- A run's attempts at a stage are its step rows of that stage; it reached the stage with one or more.
- A project's runs are its own and those the factory ran for it (`Run.for_project_id`, AI edit: `counts_for`), which
  its overview counts, cost included, and the factory's does not; a workflow's own figures stay its project's runs.
- A run merged in a window when a change set of its was recorded `merged` in it (the output row's `updated_at`, as
  change sets merged per day counts it, `fact.api.insight_merges`); a person acted on it before the merge when someone
  touched it (`human_touches`), answered a gate or it waited for a review (a `wait_for_review` step).
- A run ended in a window when its `ended_at` is in it, the day How long a run takes and What a run costs count it on
  (`fact.api.insight_workflow`); it has cost in a window when one of its finished steps that reported a cost or ran an
  agent ended in it, the steps cost per day sums (`fact.api.insight_days`).
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from fact.core.enums import (
    ChangeSetState,
    MergeReview,
    OutputType,
    RunOutcome,
    RunStatus,
    StepExecutor,
    StepOutcome,
    StepStatus,
)
from fact.core.models import Run, RunOutputRow, Step
from fact.core.run_output_keys import MERGE_REVIEW_FIELD
from sqlalchemy import ColumnElement, and_, case, exists, func, not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

FAILED = (RunOutcome.FAILED, RunOutcome.NEEDS_HUMAN)
REVIEW_STAGE = "wait_for_review"  # `ChangeSet`'s stage waiting for a person's review (`fact.sdk.review_wait`)


class Bucket(StrEnum):
    """How a run ended, as Insights' runs per day stacks it."""

    AUTO_MERGED = "auto_merged"
    HUMAN_REVIEW = "human_review"
    OTHER = "other"
    FAILED = "failed"


class Merge(StrEnum):
    """How a merged change set merged, the Runs filter Insights links to: `MergeReview`'s values."""

    AUTO_MERGED = MergeReview.AUTO_MERGED.value
    HUMAN_REVIEW = MergeReview.HUMAN_REVIEW.value


class MergedBy(StrEnum):
    """Whether a person acted on a run before its change set merged, as Insights' change sets merged per day splits it."""

    PERSON = "person"
    NO_PERSON = "no_person"


def counts_for(project_id: int) -> ColumnElement[bool]:
    """Match the runs a project's Insights count: its own, and the factory's that worked for it (its AI edits)."""
    return func.coalesce(Run.for_project_id, Run.project_id) == project_id


def merge_review() -> ColumnElement[Any]:
    """
    Return how the run's change set (its first `change_set` output) merged, a `MergeReview` value; NULL unless merged.

    A merged change set that records nothing is a human review.
    """
    recorded = func.coalesce(RunOutputRow.data[MERGE_REVIEW_FIELD].as_string(), MergeReview.HUMAN_REVIEW.value)
    found = (
        select(case((RunOutputRow.state == ChangeSetState.MERGED, recorded), else_=None))
        .where(RunOutputRow.run_id == Run.id, RunOutputRow.output_type == OutputType.CHANGE_SET)
        .order_by(RunOutputRow.id)
        .limit(1)
    )
    return found.scalar_subquery()


def bucket() -> ColumnElement[Any]:
    """Return the run's `Bucket`."""
    merged = merge_review()
    return case(
        (merged == MergeReview.AUTO_MERGED.value, Bucket.AUTO_MERGED.value),
        (merged == MergeReview.HUMAN_REVIEW.value, Bucket.HUMAN_REVIEW.value),
        (Run.outcome.in_(FAILED), Bucket.FAILED.value),
        else_=Bucket.OTHER.value,
    )


def in_bucket(value: Bucket) -> ColumnElement[bool]:
    return bucket() == value.value


def merged_as(value: Merge) -> ColumnElement[bool]:
    """Match a run whose change set merged as `value`: the runs Insights counts in the bucket of the same name."""
    return merge_review() == value.value


def _touched_by_person() -> ColumnElement[bool]:
    answered = exists().where(
        Step.run_id == Run.id, Step.executor == StepExecutor.GATE, Step.status == StepStatus.FINISHED
    )
    waited = exists().where(Step.run_id == Run.id, Step.stage_id == REVIEW_STAGE)
    reviewed = func.coalesce(merge_review() == MergeReview.HUMAN_REVIEW.value, False)
    return or_(answered, Run.human_touches > 0, Run.outcome == RunOutcome.STOPPED, waited, reviewed)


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


def ended_between(start: datetime | None = None, end: datetime | None = None) -> ColumnElement[bool]:
    """Match a run that ended in [`start`, `end`) (each bound when given)."""
    window = [Run.ended_at >= start] if start is not None else []
    window += [Run.ended_at < end] if end is not None else []
    return and_(Run.ended_at.is_not(None), *window)


def costed_steps(start: datetime | None = None, end: datetime | None = None) -> list[ColumnElement[bool]]:
    """Match the steps cost per day counts in [`start`, `end`): finished, ended in it, with a cost or an agent run."""
    window = [Step.ended_at >= start] if start is not None else []
    window += [Step.ended_at < end] if end is not None else []
    return [Step.status == StepStatus.FINISHED, *window, or_(Step.cost_usd.is_not(None), Step.harness.is_not(None))]


def cost_between(start: datetime | None = None, end: datetime | None = None) -> ColumnElement[bool]:
    """Match a run with a step cost per day counts in [`start`, `end`) (each bound when given)."""
    return exists().where(Step.run_id == Run.id, *costed_steps(start, end))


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
