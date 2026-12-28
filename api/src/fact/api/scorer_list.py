"""
A project's scorers for Improve's Scorers view and a scorer's page (`docs/spec/experiments.md`, Scorers).

Each scorer still defined (`fact.core.scorers.ScorerRow`, as its worker last reported it), by name, with what it does
read from state: the score names it wrote (`run_scores`), how many runs it scored, what its last scoring run ran as
(its steps' executors: `agent` for a judge, `script` for static analysis), the cost of its scoring runs over the last
`COST_DAYS` days, and what asks for it in the project's `.fact/project.yaml`: the experiments that list it and the
benchmarks (`BENCHMARKS`). A config the API cannot read leaves `used_by` empty. `held` says that its task carries
`fact:needs-human`, as after its failure cap: it scores nothing until a person reschedules it, and its task is in no
list. What one of its scores was over time, and the runs it scored, are in `fact.api.scorer_scores`.
"""

from collections.abc import Sequence
from datetime import timedelta
from decimal import Decimal

from fact.api.pools import project_config
from fact.api.project_home import HomeError
from fact.api.projects import ref_of
from fact.api.tracker_links import GITHUB
from fact.core.config_files import ConfigError
from fact.core.holds import NEEDS_HUMAN
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run, RunScore, Step
from fact.core.project_config import FACT_DIR, ProjectConfig
from fact.core.scorers import SCORERS_DIR, ScorerRow
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask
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
    # its file on GitHub; None in a project that extends a base, whose scorer it may be
    file_url: str | None = None
    held: bool = False  # its task waits for a person: it scores nothing until they reschedule it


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


def _file_url(config: ProjectConfig | None, project: Project, name: str) -> str | None:
    if config is None or config.extends is not None:
        return None
    return f"{GITHUB}/{project.home_repo}/blob/HEAD/{FACT_DIR}/{SCORERS_DIR}/{name}.py"


async def _scores(
    session: AsyncSession, project: Project, scorers: Sequence[str]
) -> tuple[dict[str, list[str]], dict[str, int]]:
    """Each of `scorers`' score names, and how many of the project's runs it scored."""
    query = (
        select(NotNullable(RunScore.scorer), RunScore.name, func.count(func.distinct(RunScore.run_id)))
        .join(Run, Run.id == RunScore.run_id)
        .where(Run.project_id == project.id, RunScore.scorer.in_(scorers))
        .group_by(RunScore.scorer, RunScore.name)
    )
    names: dict[str, list[str]] = {}
    for scorer, name, _ in await session.execute(query):
        names.setdefault(scorer, []).append(name)
    runs = (
        select(NotNullable(RunScore.scorer), func.count(func.distinct(RunScore.run_id)))
        .join(Run, Run.id == RunScore.run_id)
        .where(Run.project_id == project.id, RunScore.scorer.in_(scorers))
        .group_by(RunScore.scorer)
    )
    counts = {scorer: int(count) for scorer, count in await session.execute(runs)}
    return {scorer: sorted(found) for scorer, found in names.items()}, counts


async def _cost(session: AsyncSession, task_key: str) -> Decimal:
    since = utcnow() - timedelta(days=COST_DAYS)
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


async def _held(session: AsyncSession, task_keys: Sequence[str]) -> set[str]:
    """Return those of `task_keys`, lower-cased, whose task is held for a person (`fact:needs-human`)."""
    key = func.lower(MirroredTask.key)
    query = select(key, MirroredTask.labels).where(key.in_([each.lower() for each in task_keys]))
    return {
        found
        for found, labels in await session.execute(query)
        if NEEDS_HUMAN.lower() in (label.lower() for label in labels)
    }


async def _out(
    settings: Settings, session: AsyncSession, project: Project, rows: Sequence[ScorerRow]
) -> list[ScorerOut]:
    if not rows:
        return []
    config = await _config(settings, project)
    names, counts = await _scores(session, project, [row.name for row in rows])
    held = await _held(session, [row.task_key for row in rows])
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
            file_url=_file_url(config, project, row.name),
            held=row.task_key.lower() in held,
        )
        for row in rows
    ]


async def project_scorers(settings: Settings, session: AsyncSession, project: Project) -> list[ScorerOut]:
    """Return the project's scorers still defined, by name, each with its scores, its use and its cost."""
    rows = await session.scalars(
        select(ScorerRow)
        .where(ScorerRow.project_id == project.id, ScorerRow.deleted_at.is_(None))
        .order_by(ScorerRow.name)
    )
    return await _out(settings, session, project, list(rows))


async def scorer_out(settings: Settings, session: AsyncSession, project: Project, scorer: ScorerRow) -> ScorerOut:
    """Return one scorer, with what the list gives for it."""
    return (await _out(settings, session, project, [scorer]))[0]
