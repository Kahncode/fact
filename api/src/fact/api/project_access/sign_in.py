"""
The session exchange's access step (`docs/spec/access.md`, Sign-in is GitHub; accounts stay on the dashboard).

`admit` makes or updates the account's `users` row, reads its role on every accessible project whose row is missing or
older than `access.ttl` from GitHub, and returns the user only when it has a GitHub identity or is a factory admin. A
person with no role yet gets a session, to register their first project: sign-ups are off, so a person approved the
account by creating it. Without the GitHub App configured, nothing is read and the stored rows decide the roles.
The account's GitHub identity comes from Supabase Auth (`read_identity`), never from the JWT's `user_metadata`.
"""

from datetime import UTC, datetime
from typing import Any

from fact.api.auth.supabase import SupabaseUnavailableError, SupabaseVerifier
from fact.api.project_access.refresh import due_projects, refresh_pairs
from fact.api.project_access.users import github_identity, signed_in_user, uses_github
from fact.core.access_models import User
from fact.core.github import GitHubAppConfigError
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.settings import Settings
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

log = get_logger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


async def read_identity(
    verifier: SupabaseVerifier, token: str, claims: dict[str, Any]
) -> tuple[int | None, str | None] | None:
    """
    Return the GitHub id and login of the token's account, from its Supabase `identities`.

    (None, None) without a GitHub identity (nothing is read); None when Supabase could not be read.
    """
    if not uses_github(claims):
        return None, None
    try:
        return github_identity(await verifier.account(token))
    except SupabaseUnavailableError:
        return None


async def admit(
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    claims: dict[str, Any],
    identity: tuple[int | None, str | None] | None,
) -> User | None:
    """Return the signed-in account's user once its roles are read, None when it may not have a session."""
    async with sessions() as session:
        user = await signed_in_user(session, claims, identity, _now())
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
        if user.factory_admin or user.github_login:
            return user
    log.info("sign_in_refused", user_id=user.id, github_login=user.github_login)
    return None
