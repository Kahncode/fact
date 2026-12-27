"""
What a project's lists read once of its runs and pools, for the conditions no column of the mirror holds.

- `planning`, `gate` and `review`: the tasks whose newest run going is a chat's, waits at a gate, or waits for a review
  (`fact.api.task_run_waits`), read from the project's runs going.
- `capped` and `chats`: the ready tasks their runs hold, at the failure cap or by an open chat, decided by the rules the
  scheduler uses (`fact.core.run_history`, `fact.api.failure_cap`, `fact.api.open_chats`) over the few tasks whose
  newest run failed or is an uncommitted chat's.
- `hold`: what holds every task of the project: its pause, its budget, its `fact` range, or all its pools paused.

Each is a set of lower-cased task keys that `fact.api.task_groups` puts in its SQL.
"""

from collections.abc import Collection
from dataclasses import dataclass

from fact.api.candidates import project_hold
from fact.api.counted_runs import counts_as_run
from fact.api.failure_cap import held_runs
from fact.api.mirror.compute import labels_name
from fact.api.mirror.conditions import offered, running
from fact.api.open_chats import chat_runs, may_hold_chat
from fact.api.pool_loads import pool_loads
from fact.api.pools import Member, project_member
from fact.api.run_counts import run_histories
from fact.api.task_run_waits import RunWait, run_waits
from fact.core.enums import OPEN_RUN_STATUSES, RunOutcome, RunTrigger
from fact.core.holds import NEEDS_HUMAN
from fact.core.models import Project, Run
from fact.core.pool_choice import pick
from fact.core.run_history import newest_counted, run_history_hold
from fact.core.scheduler import Hold
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask
from sqlalchemy import ColumnElement, and_, exists, not_, or_, select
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
    capped: Keys = frozenset()
    chats: Keys = frozenset()


def _newest_run_may_hold() -> ColumnElement[bool]:
    """Whether no run after a failed one ended otherwise, or the newest run is a chat's that did not commit."""
    later = aliased(Run)
    after = and_(later.task_key == Run.task_key, later.created_at > Run.created_at)
    ended = and_(after, later.outcome.is_not(None), later.outcome != RunOutcome.FAILED)
    failed = and_(Run.outcome == RunOutcome.FAILED, not_(exists(select(later.id).where(ended))))
    committed = Run.outcome == RunOutcome.SUCCEEDED
    chat = and_(Run.trigger == RunTrigger.PLAN, not_(committed), not_(exists(select(later.id).where(after))))
    return exists(select(Run.id).where(Run.task_key == MirroredTask.key, counts_as_run(), or_(failed, chat)))


async def run_held(session: AsyncSession, max_failed: int, projects: Collection[str]) -> tuple[Keys, Keys]:
    """Return the ready tasks of `projects` their runs hold: those at the failure cap, those a chat is open on."""
    query = select(MirroredTask.key).where(
        MirroredTask.project.in_(sorted(projects)),
        offered(),
        not_(labels_name(NEEDS_HUMAN)),
        not_(running()),
        _newest_run_may_hold(),
    )
    histories = await run_histories(session, keys=list(await session.scalars(query)))
    own = {key: history for (project, key), history in histories.items() if project in projects}
    capped = {
        key: last.run_id
        for key, history in own.items()
        if run_history_hold(history, max_failed)[2] and (last := newest_counted(history)) is not None
    }
    released = await held_runs(session, capped.values())
    newest = {key: history[0].run_id for key, history in own.items() if may_hold_chat(history[0])}
    chats = await chat_runs(session, newest.values())
    return (
        frozenset(key.lower() for key, run_id in capped.items() if run_id not in released),
        frozenset(key.lower() for key, run_id in newest.items() if run_id in chats),
    )


async def _going(session: AsyncSession, project: str) -> tuple[Keys, Keys, Keys]:
    """Return the project's tasks whose newest run going is a chat's, waits at a gate or a deployment approval, waits for a review."""
    query = (
        select(Run)
        .join(Project, Project.id == Run.project_id)
        .where(Project.name == project, Run.status.in_(OPEN_RUN_STATUSES))
        .order_by(Run.created_at, Run.id)
    )
    newest = {run.task_key.lower(): run for run in await session.scalars(query)}
    waits = await run_waits(session, list(newest.values()))

    def waiting(wait: RunWait) -> Keys:
        return frozenset(key for key, run in newest.items() if waits[run.id].waiting_for == wait)

    planning = frozenset(key for key, run in newest.items() if run.trigger == RunTrigger.PLAN)
    return planning, waiting(RunWait.gate) | waiting(RunWait.deployment), waiting(RunWait.review)


async def project_facts(settings: Settings, session: AsyncSession, project: str) -> ProjectFacts:
    member = await project_member(settings, session, project)
    planning, gate, review = await _going(session, project)
    capped, chats = await run_held(session, settings.concurrency.max_failed_runs, [project])
    hold, detail = project_hold(member) if member else None, ""
    if member is not None and hold is None:
        picked = pick(await pool_loads(session, member.pools))
        if picked.hold == Hold.POOL_PAUSED:
            hold, detail = picked.hold, picked.detail
    return ProjectFacts(member, hold, detail, planning, gate, review, capped, chats)
