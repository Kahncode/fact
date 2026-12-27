"""
Home's row of each project with a problem to fix (`docs/spec/ui-home.md`, Home's Inbox), and what its devices are told.

One row per project: its most severe problem a person must fix (`fact.api.project_problems.has_row`), and how many more
problems it has, as its banner counts them. Read from the stored problems (`fact.api.project_problem_items`) in two
queries, whatever the number of projects.
"""

from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from fact.api.project_problem_items import case_of, is_problem, machine_of
from fact.api.project_problem_model import ProblemCase
from fact.api.project_problems import has_row, rank
from fact.core.enums import NotificationSeverity
from fact.core.models import Notification
from fact.core.refusals import FACTORY_REFUSED
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


class ProblemRow(BaseModel):
    """A project's row on Home."""

    project: str
    headline: str  # its most severe problem to fix
    severity: NotificationSeverity
    more: int  # its other problems, those with no row of their own included
    since: datetime


@dataclass(frozen=True)
class Stored:
    """One stored problem."""

    id: int
    case: ProblemCase
    severity: NotificationSeverity
    title: str
    since: datetime


@dataclass(frozen=True)
class ToFix:
    """A project's problems to fix, the most severe first, and how many problems it has in all."""

    project: str
    problems: list[Stored]
    total: int

    def row(self) -> ProblemRow:
        first = self.problems[0]
        return ProblemRow(
            project=self.project,
            headline=first.title,
            severity=first.severity,
            more=self.total - 1,
            since=first.since,
        )


async def to_fix(session: AsyncSession, names: Mapping[int, str]) -> list[ToFix]:
    """Return those of the projects `names` (by id) with a problem to fix, the most severe first, then by name."""
    found = await _stored(session, names)
    fixes = {project_id: [p for p in each if has_row(p.case, p.severity)] for project_id, each in found.items()}
    shown = {names[project_id]: project_id for project_id, each in fixes.items() if each}
    if not shown:
        return []
    factory = await _factory_problems(session, shown)
    rows = [ToFix(name, sorted(fixes[key], key=_rank), len(found[key]) + factory[name]) for name, key in shown.items()]
    return sorted(rows, key=lambda each: (_rank(each.problems[0]), each.project))


def _rank(problem: Stored) -> tuple[int, int]:
    return rank(problem.case, problem.severity)


async def _stored(session: AsyncSession, names: Mapping[int, str]) -> dict[int, list[Stored]]:
    """Return the open problems of each project, the newest first; a machine refused for two causes is one problem."""
    item = Notification
    query = (
        select(
            item.project_id,
            item.id,
            item.notification_type,
            item.dedupe_key,
            item.refusal["class"].as_string(),
            item.severity,
            item.title,
            item.created_at,
        )
        .where(item.resolved_at.is_(None), item.project_id.in_(names), is_problem())
        .order_by(item.id.desc())
    )
    found: dict[int, list[Stored]] = defaultdict(list)
    machines: set[tuple[int, str]] = set()
    for project_id, item_id, notification_type, key, refusal_class, severity, title, since in await session.execute(
        query
    ):
        case = case_of(notification_type, key, refusal_class)
        if case == ProblemCase.RUNNER_PROBLEM:
            machine = (project_id, machine_of(key) or key)
            if machine in machines:
                continue
            machines.add(machine)
        found[project_id].append(Stored(item_id, case, NotificationSeverity(severity), title, since))
    return found


async def _factory_problems(session: AsyncSession, names: Mapping[str, int]) -> Counter[str]:
    """Count the open factory refusals naming each project: its own problems too, though the factory's items."""
    item = Notification
    named = item.refusal["project"].as_string()
    query = select(named).where(
        item.resolved_at.is_(None),
        item.project_id.is_(None),
        item.dedupe_key.startswith(FACTORY_REFUSED, autoescape=True),
        named.in_(sorted(names)),
    )
    return Counter(await session.scalars(query))
