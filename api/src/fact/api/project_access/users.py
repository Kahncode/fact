"""
The `users` rows: made or updated at each sign-in, from the Supabase JWT or as the local sign-in's `local` user.

A Supabase account's GitHub identity is read from its provider metadata when it signed in with GitHub (or linked it):
`user_metadata.provider_id` (GitHub's user id) and `user_metadata.user_name` (the login). `factory_admin` is
`app_metadata.factory_admin`, which only the Supabase dashboard (or its service key) can set, never the person.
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


def github_identity(claims: dict[str, Any]) -> tuple[int | None, str | None]:
    """Return the account's GitHub user id and login, (None, None) when it has no GitHub identity."""
    app = claims.get("app_metadata") or {}
    providers = app.get("providers") if isinstance(app.get("providers"), list) else []
    if app.get("provider") != GITHUB and GITHUB not in providers:
        return None, None
    meta = claims.get("user_metadata") or {}
    login = meta.get("user_name") or meta.get("preferred_username")
    login = login.strip()[:LOGIN_MAX] or None if isinstance(login, str) else None
    raw_id = str(meta.get("provider_id") or "")
    return (int(raw_id) if raw_id.isdigit() else None), login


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


async def signed_in_user(session: AsyncSession, claims: dict[str, Any], now: datetime) -> User:
    """Make or update the user of a verified Supabase JWT; the caller commits."""
    github_id, login = github_identity(claims)
    admin = (claims.get("app_metadata") or {}).get("factory_admin") is True
    return await _upsert(session, str(claims["sub"]), now, github_id=github_id, github_login=login, factory_admin=admin)


async def local_user(session: AsyncSession, now: datetime) -> User:
    """Make or find the local sign-in's user, a factory admin with no GitHub identity; the caller commits."""
    return await _upsert(session, LOCAL_USER, now, factory_admin=True)


async def has_role(session: AsyncSession, user: User, now: datetime, max_age: timedelta) -> bool:
    """Whether any of the user's rows counts at `now`."""
    rows = await session.scalars(select(ProjectAccess).where(ProjectAccess.user_id == user.id))
    return any(effective_role(row, now, max_age) is not None for row in rows)
