"""
Workflow versions (`docs/spec/glossary.md`, Terms; `docs/spec/README.md`).

A run's version is the shape of its stage manifest (`runs.manifest`): each stage's id, executor and `loops_to`, in order,
labels left out. Versions are numbered per project and workflow type, v1, v2, ..., in the order of each shape's first
run (by `created_at`) over every run of the workflow, so a version keeps its number whatever the period. SQL tells the
versions apart by the shape's hash (`runs.manifest_shape`), so a run without one has no version: it recorded no
manifest, or ran before the column existed.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from fact.api.day_figures import ValuedSummary
from fact.api.insight_figures import figures
from fact.api.insight_schemas import VersionInsight, VersionStage
from fact.core.models import Run
from fact.core.stage_manifest_models import Manifest
from sqlalchemy import ColumnElement, Subquery, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass
class Version:
    number: int
    shape: str  # its runs' `manifest_shape`
    first_run_at: datetime
    last_run_at: datetime
    manifest: Manifest  # its newest run's, for the labels


@dataclass
class History:
    """Every version of one workflow, by number from 1."""

    versions: list[Version] = field(default_factory=list)
    newest: Version | None = None  # the newest run's, whatever its number

    def get(self, number: int) -> Version | None:
        return self.versions[number - 1] if 1 <= number <= len(self.versions) else None

    def first_versions(self) -> dict[str, int]:
        """Each stage id's first version whose manifest has it."""
        first: dict[str, int] = {}
        for version in self.versions:
            for stage in version.manifest:
                first.setdefault(stage["id"], version.number)
        return first


def _by_version(project_id: int, workflow_type: str, *where: ColumnElement[bool]) -> Subquery:
    """Group the workflow's runs (and `where`) by version: its shape, and the time and id of its first and newest run."""

    def place(*order: ColumnElement[Any]) -> ColumnElement[int]:
        return func.row_number().over(partition_by=Run.manifest_shape, order_by=order)

    runs = (
        select(
            Run.id,
            Run.created_at,
            Run.manifest_shape,
            place(Run.created_at.asc(), Run.id.asc()).label("from_first"),
            place(Run.created_at.desc(), Run.id.desc()).label("from_last"),
        )
        .where(Run.project_id == project_id, Run.workflow_type == workflow_type, Run.manifest_shape.is_not(None))
        .where(*where)
        .subquery()
    )
    return (
        select(
            runs.c.manifest_shape,
            func.min(runs.c.created_at).label("first_at"),
            func.max(runs.c.created_at).label("last_at"),
            func.max(case((runs.c.from_first == 1, runs.c.id))).label("first_id"),
            func.max(case((runs.c.from_last == 1, runs.c.id))).label("last_id"),
        )
        .group_by(runs.c.manifest_shape)
        .subquery()
    )


async def read_history(session: AsyncSession, project_id: int, workflow_type: str, before: datetime) -> History:
    """Read one row per version with a run created before `before`, with its newest such run's manifest."""
    found = _by_version(project_id, workflow_type, Run.created_at < before)
    query = (
        select(
            found.c.manifest_shape,
            found.c.first_at,
            found.c.last_at,
            Run.manifest,
            func.row_number().over(order_by=(found.c.last_at.desc(), found.c.last_id.desc())),
        )
        .join(Run, Run.id == found.c.last_id)
        .order_by(found.c.first_at, found.c.first_id)
    )
    history = History()
    for number, row in enumerate((await session.execute(query)).all(), start=1):
        version_shape, first_at, last_at, manifest, from_newest = row
        version = Version(number, version_shape, first_at, last_at, manifest or [])
        history.versions.append(version)
        if from_newest == 1:
            history.newest = version
    return history


async def version_shapes(session: AsyncSession, project_id: int, workflow_type: str) -> Sequence[str]:
    """Read each version's `runs.manifest_shape`, in the order of their numbers, with no manifest."""
    found = _by_version(project_id, workflow_type)
    return (await session.scalars(select(found.c.manifest_shape).order_by(found.c.first_at, found.c.first_id))).all()


def _stages(manifest: Manifest, ids: set[str]) -> list[VersionStage]:
    return [
        VersionStage(id=stage["id"], label=stage.get("label") or stage["id"])
        for stage in manifest
        if stage.get("id") in ids
    ]


def _changes(before: Manifest | None, after: Manifest) -> tuple[list[VersionStage], list[VersionStage]]:
    """Return the stages added and removed from `before` to `after`; none for the first version."""
    if before is None:
        return [], []
    old, new = {s["id"] for s in before}, {s["id"] for s in after}
    return _stages(after, new - old), _stages(before, old - new)


def version_insights(history: History, summaries: Sequence[ValuedSummary]) -> list[VersionInsight]:
    """One entry per version with a run in `summaries` (the period's), newest first."""
    by_shape: dict[str, list[ValuedSummary]] = defaultdict(list)
    for summary in summaries:
        by_shape[summary.shape].append(summary)
    rows = []
    for version in reversed(history.versions):
        if not (group := by_shape.get(version.shape)):
            continue
        before = history.get(version.number - 1)
        added, removed = _changes(before.manifest if before else None, version.manifest)
        numbers = figures(group)
        rows.append(
            VersionInsight(
                number=version.number,
                current=version.number == len(history.versions),
                first_run_at=version.first_run_at,
                last_run_at=version.last_run_at,
                added=added,
                removed=removed,
                runs=numbers.runs,
                success_rate=numbers.success_rate,
                median_machine_seconds=numbers.median_machine_seconds,
                attempts_per_stage=numbers.attempts_per_stage,
            )
        )
    return rows
