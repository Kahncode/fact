"""
Change sets merged per day (`docs/spec/ui-insights.md`, Insights): each on the UTC day it merged.

A change set's merge time is its output row's `updated_at`: the row is written last when it is recorded `merged` (by
the run when fact merges, by the task sync when a person does, within one pass), and nothing writes it after. The
window holds the change sets merged in [`from`, `to`), whenever their run was created. A change set counts once, however
many PRs it holds, as the Runs list counts its run once. It needed a person when, before the merge, someone acted on its
run: a gate answered (`gate` step finished), an instruction or a stop (`human_touches`), or the run waited for a review
(a `wait_for_review` step, which only runs when a person has to approve or merge); a change set `merge_all` merged
before review needed no one. The Runs list filters the same runs with `merged_since`, `merged_until` and `merged_by`
(`fact.api.run_predicates`).
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from fact.api.insight_schemas import DayMerges
from fact.api.run_predicates import acted_before_merge, counts_for
from fact.core.enums import ChangeSetState, OutputType
from fact.core.models import Run, RunOutputRow
from sqlalchemy import select

if TYPE_CHECKING:
    from datetime import date

    from fact.api.insights import Window
    from sqlalchemy.ext.asyncio import AsyncSession


async def merged_days(
    session: AsyncSession, window: Window, *, project_id: int | None, workflow_type: str | None
) -> list[DayMerges]:
    """Count the change sets merged on each of `days`, of one project (or every one) and one workflow (or every one)."""
    query = (
        select(RunOutputRow.updated_at, acted_before_merge())
        .select_from(RunOutputRow)
        .join(Run, Run.id == RunOutputRow.run_id)
        .where(
            RunOutputRow.output_type == OutputType.CHANGE_SET,
            RunOutputRow.state == ChangeSetState.MERGED,
            RunOutputRow.updated_at >= window.start,
            RunOutputRow.updated_at < window.end,
        )
    )
    if project_id is not None:
        query = query.where(Run.project_id == project_id if workflow_type is not None else counts_for(project_id))
    if workflow_type is not None:
        query = query.where(Run.workflow_type == workflow_type)
    counts: dict[date, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for merged_at, acted in (await session.execute(query)).all():
        bucket = "needed_person" if acted else "no_person"
        counts[merged_at.date()][bucket] += 1
    return [DayMerges(day=day, **counts.get(day, {})) for day in window.days()]
