"""
Workflow versions (`docs/spec/05-domain-model.md`, Terms; `docs/spec/16-decisions.md`).

A run's version is the shape of its stage manifest (`runs.manifest`): each stage's id, executor and `loops_to`, in order,
labels left out. Versions are numbered per project and workflow type, v1, v2, ..., in the order of each shape's first
run (by `created_at`) over every run of the workflow, so a version keeps its number whatever the window. A run without
a manifest has no version.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from fact.api.insight_figures import attempts_per_stage, median_total, success_rate
from fact.api.insight_schemas import VersionInsight, VersionStage
from fact.api.insight_stages import utc
from fact.core.models import Run, Step
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

type Manifest = list[dict[str, Any]]
type Shape = tuple[tuple[Any, Any, Any], ...]


def shape(manifest: Manifest) -> Shape:
    """Return the stage graph's shape: each stage's id, executor and `loops_to`, in order, labels aside."""
    return tuple((stage.get("id"), stage.get("executor"), stage.get("loops_to")) for stage in manifest)


@dataclass
class Version:
    number: int
    first_run_at: datetime
    last_run_at: datetime
    manifest: Manifest  # its newest run's, for the labels


@dataclass
class History:
    """Every version of one workflow, by number from 1, and the version of each run that has one."""

    versions: list[Version] = field(default_factory=list)
    of_run: dict[str, int] = field(default_factory=dict)
    latest_manifest: Manifest | None = None  # the newest run's, whatever its version

    def get(self, number: int) -> Version | None:
        return self.versions[number - 1] if 1 <= number <= len(self.versions) else None

    def first_versions(self) -> dict[str, int]:
        """Each stage id's first version whose manifest has it."""
        first: dict[str, int] = {}
        for version in self.versions:
            for stage in version.manifest:
                first.setdefault(stage.get("id"), version.number)
        return first


async def read_history(session: AsyncSession, project_id: int, workflow_type: str) -> History:
    query = (
        select(Run.id, Run.created_at, Run.manifest)
        .where(Run.project_id == project_id, Run.workflow_type == workflow_type, Run.manifest.is_not(None))
        .order_by(Run.created_at, Run.id)
    )
    history = History()
    numbers: dict[Shape, int] = {}
    for run_id, created_at, manifest in (await session.execute(query)).all():
        if not manifest:
            continue
        key, at = shape(manifest), utc(created_at)
        if key not in numbers:
            numbers[key] = len(history.versions) + 1
            history.versions.append(Version(numbers[key], at, at, manifest))
        version = history.versions[numbers[key] - 1]
        version.last_run_at, version.manifest = at, manifest
        history.of_run[run_id] = version.number
        history.latest_manifest = manifest
    return history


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
    old, new = {s.get("id") for s in before}, {s.get("id") for s in after}
    return _stages(after, new - old), _stages(before, old - new)


def version_insights(history: History, runs: Sequence[Run], steps: Sequence[Step]) -> list[VersionInsight]:
    """One entry per version with a run among `runs` (the window's), newest first."""
    by_version: dict[int, list[Run]] = defaultdict(list)
    for run in runs:
        if run.id in history.of_run:
            by_version[history.of_run[run.id]].append(run)
    by_run: dict[str, list[Step]] = defaultdict(list)
    for step in steps:
        by_run[step.run_id].append(step)
    rows = []
    for number in sorted(by_version, reverse=True):
        version, group = history.versions[number - 1], by_version[number]
        before = history.get(number - 1)
        added, removed = _changes(before.manifest if before else None, version.manifest)
        rows.append(
            VersionInsight(
                number=number,
                current=number == len(history.versions),
                first_run_at=version.first_run_at,
                last_run_at=version.last_run_at,
                added=added,
                removed=removed,
                runs=len(group),
                success_rate=success_rate(group),
                median_total_seconds=median_total(group),
                attempts_per_stage=attempts_per_stage([s for r in group for s in by_run[r.id]]),
            )
        )
    return rows
