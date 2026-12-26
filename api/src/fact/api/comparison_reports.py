"""
A comparison's reports (`docs/spec/benchmarks.md`, Results: The report): the `report` outputs of its analysis runs.

They are found through the comparison's analysis task (`fact.api.analyses`); the latest is the one shown. The list reads
a page's next steps and lines alone, never a report's text.
"""

from collections.abc import Sequence

from fact.api.comparison_schemas import ComparisonReportOut, ComparisonVerdict
from fact.core.comparison_data import ComparisonReport
from fact.core.experiments import REPORT_KEY
from fact.core.logging import get_logger
from fact.core.models import Project, Run, RunOutputRow
from fact.core.tasks import analysed_comparison_id, analyze_comparison_name, internal_key
from pydantic import ValidationError
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


def _of(project: Project, comparison_ids: Sequence[int]) -> list[ColumnElement[bool]]:
    keys = [internal_key(project.name, analyze_comparison_name(each)).lower() for each in comparison_ids]
    return [Run.project_id == project.id, func.lower(Run.task_key).in_(keys), RunOutputRow.key == REPORT_KEY]


async def report_lines(
    session: AsyncSession, project: Project, comparison_ids: Sequence[int]
) -> dict[int, ComparisonVerdict]:
    """Return the next step and the line of each comparison's latest report, by comparison."""
    query = (
        select(Run.task_key, RunOutputRow.run_id, RunOutputRow.state, RunOutputRow.data["summary"].as_string())
        .join(Run, Run.id == RunOutputRow.run_id)
        .where(*_of(project, comparison_ids))
        .order_by(RunOutputRow.updated_at, RunOutputRow.id)
    )
    found: dict[int, ComparisonVerdict] = {}
    for task_key, run_id, next_step, summary in await session.execute(query):
        comparison_id = analysed_comparison_id(task_key)
        try:
            line = ComparisonVerdict.model_validate({"next_step": next_step, "summary": summary})
        except ValidationError:
            log.warning("comparison_report_unread", run_id=run_id)
            continue
        if comparison_id is not None:
            found[comparison_id] = line
    return found


async def latest_report(session: AsyncSession, project: Project, comparison_id: int) -> ComparisonReportOut | None:
    """Return the comparison's latest report whole; None when none was written."""
    query = (
        select(RunOutputRow)
        .join(Run, Run.id == RunOutputRow.run_id)
        .where(*_of(project, [comparison_id]))
        .order_by(RunOutputRow.updated_at.desc(), RunOutputRow.id.desc())
    )
    for row in await session.scalars(query):
        try:
            report = ComparisonReport.model_validate(row.data or {})
        except ValidationError:
            log.warning("comparison_report_unread", run_id=row.run_id)
            continue
        return ComparisonReportOut(run_id=row.run_id, recorded_at=row.updated_at, **report.model_dump())
    return None
