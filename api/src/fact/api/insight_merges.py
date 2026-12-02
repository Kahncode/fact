"""
PRs merged per day (`docs/spec/11-ui-and-notifications.md`, Insights): each PR on the UTC day its change set merged.

A change set's merge time is its output row's `updated_at`: the row is written last when it is recorded `merged` (by
the run when fact merges, by the task sync when a person does, within one pass), and nothing writes it after. The
window holds the change sets merged in [`from`, `to`), whenever their run was created. A change set counts each of its
PRs. Its PRs needed a person when, before the merge, someone acted on its run: a gate answered (`gate` step finished),
an instruction or a stop (`human_touches`), or the run waited for a review (a `wait_for_review` step, which only runs
when a person has to approve or merge); a change set `merge_all` merged before review needed no one.
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from fact.api.insight_schemas import DayMerges
from fact.core.enums import ChangeSetState, OutputType, StepExecutor, StepStatus
from fact.core.models import Run, RunOutputRow, Step
from sqlalchemy import or_, select

if TYPE_CHECKING:
    from datetime import date

    from fact.api.insights import Window
    from sqlalchemy.ext.asyncio import AsyncSession

REVIEW_STAGE = "wait_for_review"  # `ChangeSet`'s stage waiting for a person's review (`fact.sdk.review_wait`)


async def _people(session: AsyncSession, runs: list[Run]) -> set[str]:
    """Return the runs a person acted on: touched, a gate answered, or a wait for review."""
    touched = {run.id for run in runs if run.human_touches > 0}
    gated = or_(
        Step.stage_id == REVIEW_STAGE, (Step.executor == StepExecutor.GATE) & (Step.status == StepStatus.FINISHED)
    )
    query = select(Step.run_id).where(Step.run_id.in_([run.id for run in runs]), gated).distinct()
    return touched | set((await session.scalars(query)).all())


async def merged_days(
    session: AsyncSession, window: Window, *, project_id: int | None, workflow_type: str | None
) -> list[DayMerges]:
    """Count the PRs merged on each of `days`, of one project (or every one) and one workflow (or every one)."""
    query = (
        select(RunOutputRow, Run)
        .join(Run, Run.id == RunOutputRow.run_id)
        .where(
            RunOutputRow.output_type == OutputType.CHANGE_SET,
            RunOutputRow.state == ChangeSetState.MERGED,
            RunOutputRow.updated_at >= window.start,
            RunOutputRow.updated_at < window.end,
        )
    )
    if project_id is not None:
        query = query.where(Run.project_id == project_id)
    if workflow_type is not None:
        query = query.where(Run.workflow_type == workflow_type)
    found = (await session.execute(query)).all()
    people = await _people(session, [run for _, run in found]) if found else set()
    counts: dict[date, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for output, run in found:
        bucket = "needed_person" if run.id in people else "no_person"
        counts[output.updated_at.date()][bucket] += max(1, len(output.data.get("prs", [])))
    return [DayMerges(day=day, **counts.get(day, {})) for day in window.days()]
