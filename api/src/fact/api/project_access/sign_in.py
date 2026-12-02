"""
The session exchange's access step (`16-decisions.md`, Sign-in is GitHub; accounts stay on the dashboard).

`admit` makes or updates the account's `users` row, reads its role on every accessible project whose row is missing or
older than `access.ttl` from GitHub, and returns the user only when it has a role somewhere or is a factory admin: an
account with no access gets no session. Without the GitHub App configured, nothing is read and the stored rows decide.
"""

from datetime import UTC, datetime
from typing import Any

from fact.api.project_access.refresh import due_projects, refresh_pairs
from fact.api.project_access.users import has_role, signed_in_user
from fact.core.access_models import User
from fact.core.github import GitHubAppConfigError
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.settings import Settings
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

log = get_logger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


async def admit(settings: Settings, sessions: async_sessionmaker[AsyncSession], claims: dict[str, Any]) -> User | None:
    """Return the signed-in account's user once its roles are read, None when it may not have a session."""
    async with sessions() as session:
        user = await signed_in_user(session, claims, _now())
        await session.commit()
        if user.github_login:
            due = await due_projects(session, user, settings.access.ttl, _now())
            if due:
                try:
                    app = github_app.shared_app(settings)
                except GitHubAppConfigError as exc:
                    log.warning("access_without_github", error=str(exc))
                else:
                    await refresh_pairs(session, app, [(user, project) for project in due], _now)
        if user.factory_admin or await has_role(session, user, _now(), settings.access.max_age):
            return user
    log.info("sign_in_refused", user_id=user.id, github_login=user.github_login)
    return None
