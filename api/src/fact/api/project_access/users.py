"""
The `users` rows: made or updated at each sign-in, from the Supabase JWT or as the local sign-in's `local` user.

A Supabase account's GitHub identity is its `github` entry in `identities`, read from Supabase Auth
(`SupabaseVerifier.account`) when the JWT's `app_metadata` says it signed in with GitHub (or linked it): the entry's
`provider_id` (GitHub's user id) and `identity_data.user_name` (the login), which Supabase writes from GitHub at each
GitHub sign-in. Never the JWT's `user_metadata`: the person writes it (`supabase.auth.updateUser({data})`), so it could
name anyone's login. `factory_admin` is `app_metadata.factory_admin`, which only the Supabase dashboard (or its service
key) can set, never the person.
"""

from datetime import datetime, timedelta
from typing import Any

from fact.api.project_access.rows import effective_role
from fact.core.access_models import LOCAL_USER, ProjectAccess, User
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

GITHUB = "github"
LOGIN_MAX = 100


def uses_github(claims: dict[str, Any]) -> bool:
    """Whether the account has a GitHub identity, by its `app_metadata` (not which one: `github_identity` says)."""
    app = claims.get("app_metadata") or {}
    providers = app.get("providers") if isinstance(app.get("providers"), list) else []
    return app.get("provider") == GITHUB or GITHUB in providers


def _github_id(identity: dict[str, Any], data: dict[str, Any]) -> int | None:
    # `provider_id` on current Supabase; `id` was GitHub's id before identities got their own UUID
    for raw in (identity.get("provider_id"), data.get("provider_id"), data.get("sub"), identity.get("id")):
        if str(raw or "").isdigit():
            return int(str(raw))
    return None


def github_identity(account: dict[str, Any]) -> tuple[int | None, str | None]:
    """Return the GitHub user id and login of a Supabase account's `identities`, (None, None) without a GitHub one."""
    identities = account.get("identities")
    for identity in identities if isinstance(identities, list) else []:
        if not isinstance(identity, dict) or identity.get("provider") != GITHUB:
            continue
        data = identity.get("identity_data") if isinstance(identity.get("identity_data"), dict) else {}
        login = data.get("user_name") or data.get("preferred_username")
        login = login.strip()[:LOGIN_MAX] or None if isinstance(login, str) else None
        return _github_id(identity, data), login
    return None, None


async def _upsert(session: AsyncSession, supabase_id: str, now: datetime, **fields: object) -> User:
    user = await session.scalar(select(User).where(User.supabase_id == supabase_id))
    if user is None:
        try:
            async with session.begin_nested():  # two sign-ins of one account at once
                user = User(supabase_id=supabase_id, created_at=now, **fields)
                session.add(user)
        except IntegrityError:
            user = await session.scalar(select(User).where(User.supabase_id == supabase_id))
            if user is None:
                raise
        else:
            return user
    for name, value in fields.items():
        setattr(user, name, value)
    return user


async def signed_in_user(
    session: AsyncSession, claims: dict[str, Any], identity: tuple[int | None, str | None] | None, now: datetime
) -> User:
    """
    Make or update the user of a verified Supabase JWT; the caller commits.

    `identity` is the account's GitHub id and login from `github_identity`; None when Supabase could not be read, which
    keeps the stored ones (read from Supabase before, so trusted).
    """
    admin = (claims.get("app_metadata") or {}).get("factory_admin") is True
    fields: dict[str, object] = {"factory_admin": admin}
    if identity is not None:
        fields["github_id"], fields["github_login"] = identity
    return await _upsert(session, str(claims["sub"]), now, **fields)


async def local_user(session: AsyncSession, now: datetime) -> User:
    """Make or find the local sign-in's user, a factory admin with no GitHub identity; the caller commits."""
    return await _upsert(session, LOCAL_USER, now, factory_admin=True)


async def has_role(session: AsyncSession, user: User, now: datetime, max_age: timedelta) -> bool:
    """Whether any of the user's rows counts at `now`."""
    rows = await session.scalars(select(ProjectAccess).where(ProjectAccess.user_id == user.id))
    return any(effective_role(row, now, max_age) is not None for row in rows)
