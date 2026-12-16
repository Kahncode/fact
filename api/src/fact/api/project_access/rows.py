"""
The `project_access` rows: which count now (`effective_role`), and writing what GitHub answered (`record`).

Fail closed (`docs/spec/access.md`, Access comes from GitHub, one way): a `member` or `admin` row not refreshed within
`access.max_age` stops counting, so a GitHub outage locks people out of acting and never lets a revoked person in; a
`viewer` row keeps its last known role. No role deletes the row.
"""

from datetime import UTC, datetime, timedelta

from fact.core.access_models import ProjectAccess
from fact.core.enums import AccessRole, AccessSource
from fact.core.settings_sections import AccessSettings
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

MAX_AGE = AccessSettings().max_age


def aware(moment: datetime) -> datetime:
    """Read a stored moment as UTC: SQLite gives it back without its zone (fact writes only UTC)."""
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def effective_role(row: ProjectAccess, now: datetime, max_age: timedelta = MAX_AGE) -> AccessRole | None:
    """Return the role `row` grants at `now`: None for a `member` or `admin` row older than `max_age`."""
    role = AccessRole(row.role)
    if role is AccessRole.VIEWER or now - aware(row.checked_at) <= max_age:
        return role
    return None


async def record(session: AsyncSession, user_id: int, project_id: int, role: AccessRole | None, now: datetime) -> None:
    """Store `role` as the user's on the project, checked at `now`; None deletes the row. The caller commits."""
    mine = (ProjectAccess.user_id == user_id) & (ProjectAccess.project_id == project_id)
    if role is None:
        await session.execute(delete(ProjectAccess).where(mine))
        return
    row = await session.scalar(select(ProjectAccess).where(mine))
    if row is None:
        try:
            async with session.begin_nested():  # a sign-in and a webhook may both add it
                session.add(ProjectAccess(user_id=user_id, project_id=project_id, role=role, checked_at=now))
        except IntegrityError:
            row = await session.scalar(select(ProjectAccess).where(mine))
            if row is None:
                raise
        else:
            return
    row.role, row.source, row.checked_at = role, AccessSource.GITHUB, now
