"""
What a project's lists read once of its runs and pools, for the conditions no column of the mirror holds.

- `planning`, `gate` and `review`: the tasks whose run going is a chat's alone, or a work run, whatever chat goes beside
  it, that waits at a gate, or for a review
  (`fact.api.task_run_waits`), read from the project's runs going.
- `pauses`: what paused each paused run of the project (`fact.api.run_holds.paused_runs`), and `paused` the tasks whose
  work run going is one; a chat's alone reads Planning.
- `capped` and `chats`: the ready tasks their runs hold, at the failure cap or by an open chat, decided by the rules the
  scheduler uses (`fact.core.run_history`, `fact.api.failure_cap`, `fact.api.open_chats`) over the few tasks whose
  newest work run failed or whose last planning run did not commit.
- `hold`: what holds every task of the project: its pause, its budget, its `fact` range, or all its pools paused.

Each is a set of lower-cased task keys that `fact.api.task_groups` puts in its SQL.
"""

from collections.abc import Collection
from dataclasses import dataclass, field

from fact.api.candidates import project_hold
from fact.api.counted_runs import counts_as_run
from fact.api.failure_cap import held_runs
from fact.api.mirror.compute import labels_name
from fact.api.mirror.conditions import offered, running
from fact.api.open_chats import chat_runs, uncommitted_chat
from fact.api.pool_loads import pool_loads
from fact.api.pools import Member, project_member
from fact.api.run_counts import run_histories
from fact.api.run_holds import paused_runs
from fact.api.task_run_waits import RunWait, run_waits
from fact.core.enums import OPEN_RUN_STATUSES, RunOutcome, RunTrigger
from fact.core.holds import NEEDS_HUMAN
from fact.core.models import Project, Run
from fact.core.pool_choice import pick
from fact.core.pool_pause import RunPause
from fact.core.run_history import newest_counted, run_history_hold
from fact.core.scheduler import Hold
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask
from sqlalchemy import ColumnElement, and_, case, exists, not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

Keys = frozenset[str]


@dataclass(frozen=True)
class ProjectFacts:
    member: Member | None  # None: the scheduler does not know the project (it is being onboarded)
    hold: Hold | None = None  # what holds the whole project
    pools_detail: str = ""  # with POOL_PAUSED: each pool's pause
    planning: Keys = frozenset()
    gate: Keys = frozenset()
    review: Keys = frozenset()
    paused: Keys = frozenset()
    pauses: dict[str, RunPause] = field(default_factory=dict)  # by run id
    capped: Keys = frozenset()
    chats: Keys = frozenset()


def _last_runs_may_hold() -> ColumnElement[bool]:
    """Whether no work run after a failed one ended otherwise, or the last planning run is one that did not commit."""
    later = aliased(Run)
    after = and_(later.task_key == Run.task_key, later.created_at > Run.created_at)
    plan, later_plan = Run.trigger == RunTrigger.PLAN, later.trigger == RunTrigger.PLAN
    ended = and_(after, not_(later_plan), later.outcome.is_not(None), later.outcome != RunOutcome.FAILED)
    failed = and_(not_(plan), Run.outcome == RunOutcome.FAILED, not_(exists(select(later.id).where(ended))))
    uncommitted = or_(Run.outcome.is_(None), Run.outcome != RunOutcome.SUCCEEDED)
    chat = and_(plan, uncommitted, not_(exists(select(later.id).where(after, later_plan))))
    return exists(select(Run.id).where(Run.task_key == MirroredTask.key, counts_as_run(), or_(failed, chat)))


async def run_held(session: AsyncSession, max_failed: int, projects: Collection[str]) -> tuple[Keys, Keys]:
    """Return the ready tasks of `projects` their runs hold: those at the failure cap, those a chat is open on."""
    query = select(MirroredTask.key).where(
        MirroredTask.project.in_(sorted(projects)),
        offered(),
        not_(labels_name(NEEDS_HUMAN)),
        not_(running()),
        _last_runs_may_hold(),
    )
    histories = await run_histories(session, keys=list(await session.scalars(query)))
    own = {key: history for (project, key), history in histories.items() if project in projects}
    capped = {
        key: last.run_id
        for key, history in own.items()
        if run_history_hold(history, max_failed)[2] and (last := newest_counted(history)) is not None
    }
    released = await held_runs(session, capped.values())
    newest = {key: run_id for key, history in own.items() if (run_id := uncommitted_chat(history)) is not None}
    chats = await chat_runs(session, newest.values())
    return (
        frozenset(key.lower() for key, run_id in capped.items() if run_id not in released),
        frozenset(key.lower() for key, run_id in newest.items() if run_id in chats),
    )


@dataclass(frozen=True)
class _Going:
    """The project's tasks with a run going, by what it is or waits for: the work run's, whatever chat goes beside it."""

    planning: Keys  # a chat's alone
    gate: Keys  # it waits at a gate, or for a deployment approval
    review: Keys
    paused: Keys


async def _going(session: AsyncSession, project: str, pauses: Collection[str]) -> _Going:
    """Say where the run going of each of the project's tasks is, its work run's before its chat's; `pauses`: the ids of its paused runs."""
    query = (
        select(Run)
        .join(Project, Project.id == Run.project_id)
        .where(Project.name == project, Run.status.in_(OPEN_RUN_STATUSES))
        .order_by(case((Run.trigger == RunTrigger.PLAN, 0), else_=1), Run.created_at, Run.id)
    )
    going = {run.task_key.lower(): run for run in await session.scalars(query)}
    waits = await run_waits(session, list(going.values()))

    def waiting(wait: RunWait) -> Keys:
        return frozenset(key for key, run in going.items() if waits[run.id].waiting_for == wait)

    planning = frozenset(key for key, run in going.items() if run.trigger == RunTrigger.PLAN)
    paused = frozenset(key for key, run in going.items() if run.id in pauses) - planning
    gate = waiting(RunWait.gate) | waiting(RunWait.deployment)
    return _Going(planning=planning, gate=gate, review=waiting(RunWait.review), paused=paused)


async def project_facts(settings: Settings, session: AsyncSession, project: str) -> ProjectFacts:
    member = await project_member(settings, session, project)
    of_project = Run.project_id.in_(select(Project.id).where(Project.name == project))
    pauses = await paused_runs(settings, session, of_project)
    going = await _going(session, project, pauses)
    capped, chats = await run_held(session, settings.concurrency.max_failed_runs, [project])
    hold, detail = project_hold(member) if member else None, ""
    if member is not None and hold is None:
        picked = pick(await pool_loads(session, member.pools))
        if picked.hold == Hold.POOL_PAUSED:
            hold, detail = picked.hold, picked.detail
    return ProjectFacts(
        member,
        hold,
        detail,
        planning=going.planning,
        gate=going.gate,
        review=going.review,
        paused=going.paused,
        pauses=pauses,
        capped=capped,
        chats=chats,
    )
