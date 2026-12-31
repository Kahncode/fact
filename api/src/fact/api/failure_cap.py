"""
A run ending holds its issue once the task reached `concurrency.max_failed_runs` failed runs in a row.

`hold_failure_capped` runs where a run ends (`fact.api.scheduler.run_ended`): it adds `fact:needs-human`, comments
why and how to release it (`fact.core.tasks.events.hold`), writes the label through to the mirror and records one
`task_held` notification on the last failed run, keyed `<run id>:held`. That notification is the record that the
streak was held, so the hold is written once per streak. A last run that failed with a gate open holds its task already, by
its question (`fact.api.failed_questions`): it counts as held, and nothing is written. Once the label is gone again, a person removed it: the streak
is released (`released`) and the scheduler retries the issue, until its next failure holds it again. A
failure is logged, the failure cap still keeps the task from starting (`fact.api.candidates`), and the project's next
pass writes the hold (`fact.api.missed_holds`).
"""

from collections.abc import Iterable, Sequence

import httpx
from fact.api.failed_questions import failed_asking
from fact.api.mirror import store as mirror_store
from fact.api.projects import registered_ref
from fact.api.run_counts import run_histories
from fact.api.task_ref import TaskReadError
from fact.api.task_sources import key_source
from fact.core.config_files import ConfigError
from fact.core.enums import DEFAULT_SEVERITY, NotificationType
from fact.core.github import GitHubError
from fact.core.holds import NEEDS_HUMAN, failure_cap_reason, held_text, held_title
from fact.core.logging import get_logger
from fact.core.models import Notification, Run
from fact.core.notification_titles import task_name
from fact.core.run_history import newest_counted, run_history_hold
from fact.core.scheduler import Hold, ReadyTask
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.core.tasks.events import hold
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


def held_key(run_id: str) -> str:
    return f"{run_id}:held"


async def held_runs(session: AsyncSession, run_ids: Iterable[str | None]) -> set[str]:
    """Return those of `run_ids` whose streak was already held: by a `<run id>:held` notification, or by its question."""
    ids = {r for r in run_ids if r}
    if not ids:
        return set()
    keys = [held_key(r) for r in ids]
    found = await session.scalars(select(Notification.dedupe_key).where(Notification.dedupe_key.in_(keys)))
    return {key.removesuffix(":held") for key in found} | await failed_asking(session, ids)


async def released(session: AsyncSession, tasks: Sequence[ReadyTask]) -> list[ReadyTask]:
    """
    Clear FAILURE_CAP on the issues a person released: held at the cap, and no longer carrying `fact:needs-human`.

    A labeled issue shows NEEDS_HUMAN instead, so FAILURE_CAP on an issue means the label is not there.
    """
    capped = [t for t in tasks if t.task_hold == Hold.FAILURE_CAP]
    done = await held_runs(session, (t.last_run_id for t in capped))
    return [_release(t) if t in capped and t.last_run_id in done else t for t in tasks]


def _release(task: ReadyTask) -> ReadyTask:
    hold = None if task.hold == Hold.FAILURE_CAP else task.hold  # a paused project still holds it
    return task.model_copy(update={"hold": hold, "task_hold": None})


async def _hold_one(  # noqa: PLR0913, PLR0917 - one caller
    settings: Settings, session: AsyncSession, ref: ProjectRef, task_key: str, last: str, failed: int
) -> None:
    reason = failure_cap_reason(failed)
    async with key_source(settings, session, ref, task_key) as source:
        if source is None:
            return
        await hold(source, task_key, held_text(task_key, reason))
    row = await mirror_store.find(session, task_key)
    if row is not None and NEEDS_HUMAN.lower() not in (n.lower() for n in row.labels):
        row.labels = [*row.labels, NEEDS_HUMAN]  # written through: the mirror holds it at once
    session.add(
        Notification(
            run_id=last,
            project_id=await session.scalar(select(Run.project_id).where(Run.id == last)),
            task_key=task_key,
            notification_type=NotificationType.TASK_HELD,
            severity=DEFAULT_SEVERITY[NotificationType.TASK_HELD],
            title=held_title(task_name(task_key, row.title if row else None), reason),
            body=held_text(task_key, reason),
            held_reason=reason,
            dedupe_key=held_key(last),
        )
    )
    await session.commit()
    log.info("task_held", task_key=task_key, project=ref.name, failed_runs=failed)


async def hold_failure_capped(settings: Settings, session: AsyncSession, project: str, task_key: str) -> bool:
    """Hold the issue (or internal task) if its last runs reached the failure cap and this streak is not held yet; a failure is logged."""
    ref = await registered_ref(session, project)
    if ref is None:
        return False
    history = (await run_histories(session, project, task_key)).get((project, task_key), [])
    _, failed, capped = run_history_hold(history, settings.concurrency.max_failed_runs)
    last = newest_counted(history)
    if last is None or capped != Hold.FAILURE_CAP or last.run_id in await held_runs(session, [last.run_id]):
        return False
    try:
        await _hold_one(settings, session, ref, task_key, last.run_id, failed)
    except (ConfigError, TaskReadError, GitHubError, httpx.HTTPError, IntegrityError) as exc:
        await session.rollback()
        log.warning("task_hold_failed", task_key=task_key, error=str(exc))
        return False
    return True
