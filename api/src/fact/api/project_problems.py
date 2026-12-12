"""
A project's problems: what stops or weakens the whole project (`docs/spec/11-ui-and-notifications.md`, Project problems).

Nine cases, each an error, a warning or info, read from state and never stored (`problems_of`); `GET
/api/v1/projects/{project}/problems` lists them ordered: errors, then warnings, then info, and within a severity in
the order of `ProblemCase`. The UI shows the first as the project's one banner. Each is also an item of the project's
Inbox, resolved by the same state:

1. `config_refused`: an open `project` refusal of the project (the worker's `error`, `version_refused:<project>:...`),
   an error while no version of the project runs (the scheduler holds its tasks incompatible, `Member.incompatible`),
   else a warning: a refused version leaves the current one running.
2. `factory_held`: a factory problem holds the project (a `fact` range only a newer fact satisfies, or an open
   `factory_refused:` refusal naming it): an error. Its Inbox item is the factory's own, in Home's Factory section.
3. `repository_to_confirm` (#750) and 6. `deprecated_config` (#844): no source yet, so never listed.
4. `no_runner`: no runner of the project's pool is connected (a `github` pool has none of its own): an error.
5. `runner_problem`: a connected runner of the pool holds its slots (Docker down) or lacks a secret, or an open
   `machine` refusal of a runner of the pool, addressed to the project (`machine_refused:<project>:<machine>:<cause>`,
   `fact.api.routers.runner_projects`); one per machine, an error while no runner of the pool can take work, else a
   warning.
7. `pool_reserve`: the pool is paused by a runner's usage reserve, until its reset: a warning.
8. `project_paused`: the project is paused: info.
9. `pool_paused`: the pool is paused by a person: info.

The refusals' Inbox items are the workers' own notifications (`error`, `runner_problem`); those of cases 4, 7, 8 and
9 are kept here (`keep_notifications`): created while the case lasts (reopened when it comes back), resolved once it
passes, keyed by project and cause (and pool): `no_runner:<project>:<pool>`, `pool_paused:<project>:<pool>:<case>`,
`project_paused:<project>`. The task sync's pass keeps every project's (`keep_all`), and the events that change them
keep their project's at once: a project paused or resumed, a pool paused or resumed, a runner connecting
(`keep_soon`).
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum

from fact.api.capacity import connected
from fact.api.pool_pauses import effective_pauses
from fact.api.pools import Member, factory_pools, read_member
from fact.api.projects import ref_of
from fact.core.capacity import RunnerSeen
from fact.core.enums import NotificationSeverity, NotificationType, ProjectStatus
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Notification, Project
from fact.core.pool_pause import PoolPause
from fact.core.pools import KEY_SEPARATOR, RunnerPoolSettings, find_pool
from fact.core.refusals import FACTORY_REFUSED, MACHINE_REFUSED, VERSION_REFUSED, Refusal, RefusalClass
from fact.core.settings import Settings
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

log = get_logger(__name__)


class ProblemCase(StrEnum):
    """The cases of Project problems, in their order within a severity."""

    CONFIG_REFUSED = "config_refused"
    FACTORY_HELD = "factory_held"
    REPOSITORY_TO_CONFIRM = "repository_to_confirm"  # #750: no source yet
    NO_RUNNER = "no_runner"
    RUNNER_PROBLEM = "runner_problem"
    DEPRECATED_CONFIG = "deprecated_config"  # #844: no source yet
    POOL_RESERVE = "pool_reserve"
    PROJECT_PAUSED = "project_paused"
    POOL_PAUSED = "pool_paused"


CASE_ORDER = list(ProblemCase)
SEVERITY_ORDER = (NotificationSeverity.ERROR, NotificationSeverity.WARNING, NotificationSeverity.INFO)

# the cases whose Inbox item is kept here, each with its notification type (the others' are the workers' refusals)
KEPT: dict[ProblemCase, NotificationType] = {
    ProblemCase.NO_RUNNER: NotificationType.NO_RUNNER,
    ProblemCase.POOL_RESERVE: NotificationType.POOL_PAUSED,
    ProblemCase.PROJECT_PAUSED: NotificationType.PROJECT_PAUSED,
    ProblemCase.POOL_PAUSED: NotificationType.POOL_PAUSED,
}
KEPT_TYPES = frozenset(KEPT.values())

# a runner's `machine` refusal in a few words, by its cause (`fact.worker.load_errors`)
MACHINE_PROBLEMS = {
    "docker": "Docker is not running",
    "secret": "a secret its harnesses need is missing from its environment",  # pragma: allowlist secret
    "git": "git cannot reach the project's home",
    "filesystem": "a disk or file-system error",
}
MACHINE_PROBLEM = "it cannot load the project"


class ProjectProblem(BaseModel):
    """One problem of a project: the banner's line and its Inbox item."""

    case: ProblemCase
    severity: NotificationSeverity
    title: str  # the banner's line
    detail: str = ""  # what it says whole: a refusal's error (what Fix with AI is prefilled with)
    dedupe_key: str | None = None  # its Inbox item's key
    notification_id: int | None = None  # its Inbox item in the project's Inbox, once there is one
    pool: str | None = None  # the pool it is about, keyed `<project>/<pool>`
    machine_id: str | None = None  # the runner it is about
    refusal: Refusal | None = None  # a refusal's: whose problem it is, its file and line
    paused_until: datetime | None = None  # a usage reserve's pause: when it ends (the UI shows it in local time)
    reason: str = ""  # a pool pause's reason, as its sender wrote it


@dataclass(frozen=True)
class ProblemState:
    """What a project's problems are read from."""

    project: str
    paused: bool = False
    incompatible: str = ""  # why the scheduler holds its tasks: no version of it runs ("" while one does)
    factory_problem: bool = False  # `incompatible` is a factory problem (a range only a newer fact satisfies)
    pool: RunnerPoolSettings | None = None  # the pool its runs use, keyed
    runners: list[RunnerSeen] = field(default_factory=list)  # the pool's connected runners
    pause: PoolPause | None = None  # the pause that holds the pool now
    notifications: list[Notification] = field(default_factory=list)  # its open refusals, and the factory's naming it


def pool_name(key: str) -> str:
    """Return the pool's own name, from its key `<project>/<pool>`."""
    return key.rsplit(KEY_SEPARATOR, 1)[-1]


def _refusal(notification: Notification) -> Refusal | None:
    try:
        return Refusal.model_validate(notification.refusal) if notification.refusal else None
    except ValidationError:
        return None


def _config_refused(state: ProblemState) -> list[ProjectProblem]:
    found = []
    severity = NotificationSeverity.ERROR if state.incompatible else NotificationSeverity.WARNING
    for item in state.notifications:
        refusal = _refusal(item)
        if not item.dedupe_key.startswith(VERSION_REFUSED) or item.notification_type != NotificationType.ERROR:
            continue
        if refusal is None or refusal.refusal_class != RefusalClass.PROJECT:
            continue  # an `access` refusal is case 3's (#750)
        if severity == NotificationSeverity.ERROR:
            title = f"The worker refused `.fact/` of {state.project}: no version of it runs until it is fixed."
        else:
            title = f"The worker refused the newest `.fact/` of {state.project}: runs use the previous version."
        found.append(_of(ProblemCase.CONFIG_REFUSED, severity, title, item, refusal=refusal))
    return found


def _factory_held(state: ProblemState) -> list[ProjectProblem]:
    error = NotificationSeverity.ERROR
    found = [
        _of(ProblemCase.FACTORY_HELD, error, f"Held by a factory problem: {item.title}.", item, linked=False)
        for item in state.notifications
        if item.dedupe_key.startswith(FACTORY_REFUSED)
    ]
    if not found and state.factory_problem and state.incompatible:
        found.append(ProjectProblem(case=ProblemCase.FACTORY_HELD, severity=error, title=_held(state.incompatible)))
    return found


def _held(why: str) -> str:
    return f"Held by a factory problem: {why.rstrip('.')}. Whoever runs the factory fixes it."


def _of(  # noqa: PLR0913 - what a problem from a notification is made of
    case: ProblemCase,
    severity: NotificationSeverity,
    title: str,
    item: Notification,
    *,
    refusal: Refusal | None = None,
    linked: bool = True,
    machine_id: str | None = None,
) -> ProjectProblem:
    return ProjectProblem(
        case=case,
        severity=severity,
        title=title,
        detail=item.body,
        dedupe_key=item.dedupe_key,
        notification_id=item.id if linked else None,
        refusal=refusal,
        machine_id=machine_id,
    )


def _runner_problems(state: ProblemState) -> list[ProjectProblem]:
    """One problem per runner of the pool that has one: its refusals first, else what its heartbeat says."""
    if state.pool is None:
        return []
    refused: dict[str, Notification] = {}
    for item in state.notifications:
        if item.notification_type == NotificationType.RUNNER_PROBLEM and (machine := _machine_of(item)):
            refused.setdefault(machine, item)
    held = {r.machine_id: r for r in state.runners if r.hold or r.missing_secrets}
    working = [r for r in state.runners if r.machine_id not in held and r.machine_id not in refused]
    severity = NotificationSeverity.WARNING if working else NotificationSeverity.ERROR
    after = (
        " Other runners of the pool carry on." if working else " Nothing in this project runs on it until it is fixed."
    )
    found = []
    for machine in sorted(set(refused) | set(held)):
        if (item := refused.get(machine)) is not None:
            cause = item.dedupe_key.rsplit(":", 1)[-1]
            problem = MACHINE_PROBLEMS.get(cause, MACHINE_PROBLEM)
            title = f"Runner `{machine}`: {problem}.{after}"
            found.append(
                _of(ProblemCase.RUNNER_PROBLEM, severity, title, item, refusal=_refusal(item), machine_id=machine)
            )
            continue
        runner = held[machine]
        problem = runner.hold.rstrip(".") if runner.hold else f"secrets {', '.join(runner.missing_secrets)} missing"
        found.append(
            ProjectProblem(
                case=ProblemCase.RUNNER_PROBLEM,
                severity=severity,
                title=f"Runner `{machine}`: {problem}.{after}",
                pool=state.pool.name,
                machine_id=machine,
            )
        )
    return [p.model_copy(update={"pool": state.pool.name}) for p in found]


def _machine_of(item: Notification) -> str | None:
    """Return the machine of a project's runner refusal, `machine_refused:<project>:<machine id>:<cause>`."""
    parts = item.dedupe_key.removeprefix(MACHINE_REFUSED).split(":")
    return parts[1] if len(parts) == 3 else None  # noqa: PLR2004 - <project>:<machine id>:<cause>


def _pool_problems(state: ProblemState) -> list[ProjectProblem]:
    pool, found = state.pool, []
    if pool is None:
        return found
    if pool.runner_workflow is None and not state.runners:
        found.append(
            ProjectProblem(
                case=ProblemCase.NO_RUNNER,
                severity=NotificationSeverity.ERROR,
                title="No runner connected: nothing in this project runs until a machine joins its pool.",
                dedupe_key=f"{NotificationType.NO_RUNNER}:{state.project}:{pool.name}",
                pool=pool.name,
            )
        )
    if (pause := state.pause) is not None:
        name = pool_name(pause.pool)
        if pause.paused_until is not None:
            until = f"{pause.paused_until.astimezone(UTC):%Y-%m-%d %H:%M} UTC"
            case, severity = ProblemCase.POOL_RESERVE, NotificationSeverity.WARNING
            title = f"Runner pool `{name}` paused by its usage reserve until {until}: {pause.reason}"
        else:
            case, severity = ProblemCase.POOL_PAUSED, NotificationSeverity.INFO
            who = pause.set_by.removeprefix("person ")
            title = f'Runner pool `{name}` paused by {who}: "{pause.reason}"'
        key = f"{NotificationType.POOL_PAUSED}:{state.project}:{pause.pool}:{case}"
        found.append(
            ProjectProblem(
                case=case,
                severity=severity,
                title=title,
                dedupe_key=key,
                pool=pause.pool,
                paused_until=pause.paused_until,
                reason=pause.reason,
            )
        )
    return found


def ordered(problems: Iterable[ProjectProblem]) -> list[ProjectProblem]:
    """Errors, then warnings, then info; within a severity, in the cases' order (a stable sort keeps the rest)."""
    return sorted(problems, key=lambda p: (SEVERITY_ORDER.index(p.severity), CASE_ORDER.index(p.case)))


def problems_of(state: ProblemState) -> list[ProjectProblem]:
    """Every problem of the project, ordered (`ordered`)."""
    found = [*_config_refused(state), *_factory_held(state), *_pool_problems(state), *_runner_problems(state)]
    if state.paused:
        found.append(
            ProjectProblem(
                case=ProblemCase.PROJECT_PAUSED,
                severity=NotificationSeverity.INFO,
                title=f"Paused. No new tasks start in {state.project}; runs in progress continue.",
                dedupe_key=f"{NotificationType.PROJECT_PAUSED}:{state.project}",
            )
        )
    return ordered(found)


def _pool_of(settings: Settings, member: Member) -> RunnerPoolSettings | None:
    pools = factory_pools(settings) if member.project == FACTORY_PROJECT else list(member.pools)
    return find_pool(pools, member.pool) if member.pool else None


async def _notifications(session: AsyncSession, project: Project) -> list[Notification]:
    """Return the project's open refusals, and the open factory refusals naming it (`Refusal.project`)."""
    query = select(Notification).where(
        Notification.resolved_at.is_(None),
        Notification.notification_type.in_([NotificationType.ERROR, NotificationType.RUNNER_PROBLEM]),
    )
    own = await session.scalars(query.where(Notification.project_id == project.id).order_by(Notification.id.desc()))
    factory = await session.scalars(
        query.where(Notification.project_id.is_(None), Notification.dedupe_key.startswith(FACTORY_REFUSED))
    )
    naming = [n for n in factory if (n.refusal or {}).get("project") == project.name]
    return [*own, *naming]


async def state_of(settings: Settings, session: AsyncSession, project: Project) -> ProblemState:
    """Read what the project's problems come from: its config, its pool's runners and pause, its open refusals."""
    member = await read_member(settings, ref_of(project), paused=project.paused)
    pool = _pool_of(settings, member)
    runners, pause = [], None
    if pool is not None:
        runners = (await connected(session, datetime.now(UTC))).get(pool.name, [])
        pause = (await effective_pauses([pool], session)).get(pool.name)
    return ProblemState(
        project=project.name,
        paused=project.paused,
        incompatible=member.incompatible,
        factory_problem=member.factory_problem,
        pool=pool,
        runners=runners,
        pause=pause,
        notifications=await _notifications(session, project),
    )


async def project_problems(settings: Settings, session: AsyncSession, project: Project) -> list[ProjectProblem]:
    """Return the project's problems, each with its Inbox item once there is one; none for a project still onboarding."""
    if project.status == ProjectStatus.ONBOARDING:
        return []
    problems = problems_of(await state_of(settings, session, project))
    kept = [p.dedupe_key for p in problems if p.case in KEPT and p.dedupe_key]
    if kept:
        rows = await session.execute(
            select(Notification.dedupe_key, Notification.id).where(
                Notification.dedupe_key.in_(kept), Notification.resolved_at.is_(None)
            )
        )
        ids: dict[str, int] = {str(key): int(found) for key, found in rows.all()}
        problems = [p.model_copy(update={"notification_id": ids.get(p.dedupe_key or "")}) for p in problems]
    return problems


async def keep_notifications(session: AsyncSession, project: Project, problems: list[ProjectProblem]) -> None:
    """
    Keep the Inbox items of cases 4, 7, 8 and 9 in step with `problems`; the caller commits.

    Each problem has its item, reopened when it was resolved and comes back; each item of those types whose problem
    passed is resolved.
    """
    wanted = {p.dedupe_key: p for p in problems if p.case in KEPT and p.dedupe_key}
    open_items = await session.scalars(
        select(Notification).where(
            Notification.project_id == project.id,
            Notification.notification_type.in_(KEPT_TYPES),
            Notification.resolved_at.is_(None),
        )
    )
    now = utcnow()
    for item in open_items:
        if item.dedupe_key not in wanted:
            item.resolved_at = now
    for key, problem in wanted.items():
        item = await session.scalar(select(Notification).where(Notification.dedupe_key == key))
        if item is None:
            session.add(
                Notification(
                    project_id=project.id,
                    notification_type=KEPT[problem.case],
                    severity=problem.severity,
                    title=problem.title[:300],
                    body="",
                    dedupe_key=key,
                )
            )
            continue
        if item.resolved_at is not None:  # it came back: in the inbox again, as now
            item.resolved_at, item.read_at, item.created_at = None, None, now
        item.title, item.severity = problem.title[:300], problem.severity


async def keep_project(settings: Settings, session: AsyncSession, project: Project) -> None:
    """Keep one project's Inbox items of its problems, and commit."""
    problems = (
        [] if project.status == ProjectStatus.ONBOARDING else problems_of(await state_of(settings, session, project))
    )
    await keep_notifications(session, project, problems)
    await session.commit()


async def keep_all(settings: Settings, session: AsyncSession) -> None:
    """Keep every project's Inbox items of its problems (the task sync's pass): one failing never stops the others."""
    for project in list(await session.scalars(select(Project).order_by(Project.id))):
        try:
            await keep_project(settings, session, project)
        except Exception as exc:  # noqa: BLE001 - its config unreadable, a race: the next pass
            await session.rollback()
            log.warning("project_problems_not_kept", project=project.name, error=str(exc))


async def keep_soon(settings: Settings, sessions: async_sessionmaker[AsyncSession], names: Iterable[str]) -> None:
    """Keep the named projects' Inbox items now, after an event that changes them (a background task): best effort."""
    async with sessions() as session:
        for name in sorted(set(names)):
            project = await session.scalar(select(Project).where(Project.name == name))
            if project is None:
                continue
            try:
                await keep_project(settings, session, project)
            except Exception as exc:  # noqa: BLE001 - the next sync pass keeps them
                await session.rollback()
                log.warning("project_problems_not_kept", project=name, error=str(exc))
