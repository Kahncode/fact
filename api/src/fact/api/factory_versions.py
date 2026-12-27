"""
The factory versions, for `GET /api/v1/version`: the API's own, and every older one still holding open runs.

The API records its version at start (`record_current`): a factory SHA it has not run before becomes current, and the
one current until then stops being current now (`FactoryVersion.superseded_at`, which the drain limit counts from,
`docs/spec/upgrades.md`, Upgrades). Every runner reads the API's version every minute and runs
it next to its own (`fact.cli.api_follow`); at start it also serves each version listed here with open runs, found
from those runs' build ids (`Run.worker_version`, `<factory SHA[:12]>+<config version>`), with the project versions
the runs are pinned to, so a worker on an empty disk serves them again until they end.
"""

from datetime import datetime

from fact.core.agent_docs import docs_url
from fact.core.enums import OPEN_RUN_STATUSES
from fact.core.fact_check import FACT_REF, check_line
from fact.core.factory_sha import UNKNOWN as UNKNOWN_SHA
from fact.core.generations import SHORT_SHA
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run
from fact.core.settings import Settings
from fact.core.version_models import FactoryVersion
from pydantic import BaseModel
from sqlalchemy import NotNullable, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


class PinnedOut(BaseModel):
    """
    A project version open runs are pinned to: its build id and the home SHA it was loaded at.

    `built_in`: fact's built-in workflows served for the project (`builtin-<project>`), at the factory SHA.
    """

    project: str
    build_id: str  # `<factory SHA[:12]>+<config version>`, the runs' `worker_version`
    home_sha: str | None
    config_version: str | None
    built_in: bool = False


class OpenVersionOut(BaseModel):
    """A factory version with open runs."""

    factory_sha: str  # the whole SHA when the API ran it, else the 12 characters the runs' build ids carry
    fact_version: str | None  # None when the API never ran it (a version from before it recorded them)
    superseded_at: datetime | None  # when it stopped being current; None while current or unknown
    open_runs: int
    pinned: list[PinnedOut]


class TelemetryOut(BaseModel):
    """
    Where the factory's UI and runners report their errors and analytics: public by design, each None when unset.

    A runner reports its errors to `sentry_dsn` (unless its `sentry.report_errors` is false); the UI also captures to
    PostHog.
    """

    sentry_dsn: str | None
    sentry_environment: str | None
    posthog_api_key: str | None
    posthog_host: str | None


def telemetry(settings: Settings) -> TelemetryOut:
    """Return the factory's telemetry settings, as `GET /version` answers them."""
    return TelemetryOut(
        sentry_dsn=settings.sentry.dsn,
        sentry_environment=settings.sentry.environment,
        posthog_api_key=settings.posthog.api_key,
        posthog_host=settings.posthog.host,
    )


class PublicTemporalOut(BaseModel):
    """Temporal's public frontend, which a runner connects to over TLS with a Temporal JWT: public by design."""

    address: str  # host:port
    server_name: str | None  # the name its certificate is checked against; None: the address's host
    ca_cert: str | None  # the PEM of the CA that signed it; None: the system's roots


class DemoOut(BaseModel):
    """The demo a snapshot serves (`fact.api.demo`): the UI opens its project and takes its moment as now."""

    project: str  # the one project the demo serves: `/` and `/login` open it
    now: datetime  # the snapshot's moment (`fact.core.clock`), the UI's now too (`web/src/lib/clock.ts`)


class AgentsOut(BaseModel):
    """What a prompt fact gives a person's coding agent names: fact's docs for agents and the check, at this factory."""

    docs_url: str  # the index of the docs for agents of the version the API runs, on the factory's own address
    check_command: str  # `fact-check .fact` at the API's commit with only `uv`; at `main` when the commit is unknown


def agents(factory_sha: str, settings: Settings) -> AgentsOut:
    ref = FACT_REF if factory_sha == UNKNOWN_SHA else factory_sha
    return AgentsOut(docs_url=docs_url(settings), check_command=check_line(ref))


class VersionOut(BaseModel):
    fact_version: str  # the API's `fact.core.version.VERSION`
    factory_sha: str  # the commit the API runs (`FACT_FACTORY_SHA`, else its checkout's HEAD), or `unknown`
    local_factory: bool  # run by `fact dev` on a person's machine: Connect a runner gives its command, `join --dev`
    open: list[OpenVersionOut]  # every version with open runs, oldest first, the API's own included when it has some
    telemetry: TelemetryOut  # where the UI and the runners report their errors and analytics
    temporal: PublicTemporalOut | None = None  # None: a runner connects where its own settings say
    demo: DemoOut | None = None  # set only by the demo's server: a static snapshot, read only, its clock frozen
    agents: AgentsOut  # the docs for agents and the check command a prompt for a person's coding agent names


async def record_current(sessions: async_sessionmaker[AsyncSession], factory_sha: str, fact_version: str) -> None:
    """
    Make `factory_sha` the current version; the one current until now stops being current now.

    Two instances starting on the same new SHA at once (replicas, or a deploy's old and new overlapping) both find no
    record: the second one's insert breaks the primary key, and its transaction is rolled back, as a restart.
    """
    try:
        async with sessions() as session, session.begin():
            if await session.get(FactoryVersion, factory_sha) is not None:
                return  # a restart of the same version (or a rollback to one it ran): its record stays as it was
            now = utcnow()
            await session.execute(
                update(FactoryVersion).where(FactoryVersion.superseded_at.is_(None)).values(superseded_at=now)
            )
            session.add(FactoryVersion(factory_sha=factory_sha, fact_version=fact_version, current_at=now))
    except IntegrityError:
        return  # another instance recorded it first: its record stands


async def version(
    session: AsyncSession, factory_sha: str, fact_version: str, settings: Settings, demo: DemoOut | None = None
) -> VersionOut:
    """Return the API's version and every version with open runs, with the project versions they are pinned to."""
    rows = (
        await session.execute(
            select(Project.name, NotNullable(Run.worker_version), Run.home_sha, Run.config_version, Run.built_in)
            .join(Project, Project.id == Run.project_id)
            .where(Run.status.in_(OPEN_RUN_STATUSES), Run.worker_version.is_not(None))
        )
    ).all()
    known = await _recorded(session, {row.worker_version.partition("+")[0] for row in rows})
    grouped: dict[str, tuple[int, dict[tuple[str, str], PinnedOut]]] = {}
    for project, build_id, home_sha, config_version, built_in in rows:
        short = build_id.partition("+")[0]
        count, pinned = grouped.get(short, (0, {}))
        pin = PinnedOut(
            project=project,
            build_id=build_id,
            home_sha=home_sha,
            config_version=config_version,
            built_in=built_in,
        )
        pinned.setdefault((project, build_id), pin)
        grouped[short] = (count + 1, pinned)
    found = [_open(short, known.get(short), count, list(pinned.values())) for short, (count, pinned) in grouped.items()]
    found.sort(key=_age)
    public = settings.temporal.public
    return VersionOut(
        fact_version=fact_version,
        factory_sha=factory_sha,
        local_factory=settings.is_dev_environment(),
        open=found,
        telemetry=telemetry(settings),
        temporal=None if public is None else PublicTemporalOut(**public.model_dump()),
        demo=demo,
        agents=agents(factory_sha, settings),
    )


async def _recorded(session: AsyncSession, shorts: set[str]) -> dict[str, FactoryVersion]:
    """Return the recorded versions of these short SHAs, by short SHA: only their rows, as the table only grows."""
    if not shorts:
        return {}
    short = func.substr(FactoryVersion.factory_sha, 1, SHORT_SHA)
    found = await session.scalars(select(FactoryVersion).where(short.in_(shorts)))
    return {v.factory_sha[:SHORT_SHA]: v for v in found}


def _age(found: OpenVersionOut) -> tuple[int, str, str]:
    """Oldest first: the versions the API never recorded, then those superseded, by when, then the current one."""
    rank = 0 if found.fact_version is None else 1 if found.superseded_at is not None else 2
    return rank, found.superseded_at.isoformat() if found.superseded_at else "", found.factory_sha


def _open(short: str, known: FactoryVersion | None, count: int, pinned: list[PinnedOut]) -> OpenVersionOut:
    pinned = sorted(pinned, key=lambda p: (p.project, p.build_id))
    if known is None:
        return OpenVersionOut(factory_sha=short, fact_version=None, superseded_at=None, open_runs=count, pinned=pinned)
    return OpenVersionOut(
        factory_sha=known.factory_sha,
        fact_version=known.fact_version,
        superseded_at=known.superseded_at,
        open_runs=count,
        pinned=pinned,
    )
