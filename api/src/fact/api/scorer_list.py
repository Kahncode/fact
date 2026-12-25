"""
A project's scorers for Improve's Scorers view (`docs/spec/experiments.md`, Scorers).

Each scorer still defined (`fact.core.scorers.ScorerRow`, as its worker last reported it), by name, with what it does
read from state: the score names it wrote (`run_scores`), how many runs it scored, what its last scoring run ran as
(its steps' executors: `agent` for a judge, `script` for static analysis), the cost of its scoring runs over the last
`COST_DAYS` days, and what asks for it in the project's `.fact/project.yaml`: the experiments that list it and the
benchmarks (`BENCHMARKS`). A config the API cannot read leaves `used_by` empty.
"""

from datetime import timedelta
from decimal import Decimal

from fact.api.pools import project_config
from fact.api.project_home import HomeError
from fact.api.projects import ref_of
from fact.core import clock
from fact.core.config_files import ConfigError
from fact.core.logging import get_logger
from fact.core.models import Project, Run, RunScore, Step
from fact.core.project_config import ProjectConfig
from fact.core.scorers import ScorerRow
from fact.core.settings import Settings
from pydantic import BaseModel
from sqlalchemy import NotNullable, func, select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

COST_DAYS = 30
BENCHMARKS = "benchmarks"  # `used_by`: the project's `benchmarks.scorers` lists it


class ScorerOut(BaseModel):
    name: str
    version: str  # the config version it was last reported with: scores of another version are another series
    sample: float  # the share of ended runs it scores on its own
    batch: int  # the runs one scoring run scores at most
    task_key: str  # its scorer task, whose runs are its scoring runs
    scores: list[str] = []  # the names of the scores it wrote, any version
    runs_as: list[str] = []  # its last scoring run's step executors (`agent`, `script`, ...); []: it never ran
    used_by: list[str] = []  # the experiments that list it, then `benchmarks`
    runs_scored: int = 0  # the runs it wrote a score for, any version
    cost_usd: Decimal = Decimal(0)  # its scoring runs' cost over the last `COST_DAYS` days


async def _config(settings: Settings, project: Project) -> ProjectConfig | None:
    try:
        return await project_config(settings, ref_of(project))
    except (HomeError, ConfigError) as exc:
        log.info("scorers_config_unread", project=project.name, error=str(exc))
        return None


def _used_by(config: ProjectConfig | None, name: str) -> list[str]:
    if config is None:
        return []
    used = [experiment for experiment, declared in config.experiments.items() if name in declared.scorers]
    return [*used, BENCHMARKS] if name in config.benchmarks.scorers else used


async def _scores(session: AsyncSession, project: Project) -> tuple[dict[str, list[str]], dict[str, int]]:
    """Each scorer's score names, and how many of the project's runs it scored."""
    query = (
        select(NotNullable(RunScore.scorer), RunScore.name, func.count(func.distinct(RunScore.run_id)))
        .join(Run, Run.id == RunScore.run_id)
        .where(Run.project_id == project.id, RunScore.scorer.is_not(None))
        .group_by(RunScore.scorer, RunScore.name)
    )
    names: dict[str, list[str]] = {}
    for scorer, name, _ in await session.execute(query):
        names.setdefault(scorer, []).append(name)
    runs = (
        select(NotNullable(RunScore.scorer), func.count(func.distinct(RunScore.run_id)))
        .join(Run, Run.id == RunScore.run_id)
        .where(Run.project_id == project.id, RunScore.scorer.is_not(None))
        .group_by(RunScore.scorer)
    )
    counts = {scorer: int(count) for scorer, count in await session.execute(runs)}
    return {scorer: sorted(found) for scorer, found in names.items()}, counts


async def _cost(session: AsyncSession, task_key: str) -> Decimal:
    since = clock.now() - timedelta(days=COST_DAYS)
    query = select(func.coalesce(func.sum(Run.cost_usd), 0)).where(
        func.lower(Run.task_key) == task_key.lower(), Run.created_at >= since
    )
    return Decimal(str(await session.scalar(query) or 0))


async def _runs_as(session: AsyncSession, task_key: str) -> list[str]:
    last = await session.scalar(
        select(Run.id)
        .where(func.lower(Run.task_key) == task_key.lower())
        .order_by(Run.created_at.desc(), Run.id.desc())
        .limit(1)
    )
    if last is None:
        return []
    return sorted(await session.scalars(select(Step.executor).where(Step.run_id == last).distinct()))


async def project_scorers(settings: Settings, session: AsyncSession, project: Project) -> list[ScorerOut]:
    """Return the project's scorers still defined, by name, each with its scores, its use and its cost."""
    rows = await session.scalars(
        select(ScorerRow)
        .where(ScorerRow.project_id == project.id, ScorerRow.deleted_at.is_(None))
        .order_by(ScorerRow.name)
    )
    config = await _config(settings, project)
    names, counts = await _scores(session, project)
    return [
        ScorerOut(
            name=row.name,
            version=row.version,
            sample=row.sample,
            batch=row.batch,
            task_key=row.task_key,
            scores=names.get(row.name, []),
            runs_as=await _runs_as(session, row.task_key),
            used_by=_used_by(config, row.name),
            runs_scored=counts.get(row.name, 0),
            cost_usd=await _cost(session, row.task_key),
        )
        for row in rows
    ]
