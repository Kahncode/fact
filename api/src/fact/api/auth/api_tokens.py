"""
API tokens (`docs/spec/access.md`, API tokens): a key a person's program calls the API with, a `user` credential.

A token is random, shown once when it is created and stored only as its SHA-256 (`api_tokens`). It acts as its person,
whose roles and factory admin flag are read on every call as for a session cookie (`fact.api.auth.viewer.with_access`),
narrowed by its rights (`narrow`): a Read token only reads (`fact.api.auth.guard.check`), and without Admin the
person's admin rights are left out. It ends at `expires_at`; revoking one refuses it from then on, and the row stays.
Each use sets its `last_used_at` (at most every `TOUCH_EVERY`).

One with a run is a chat's (`fact.api.auth.chat_tokens`): it reaches the chat's projects alone (`fact.api.auth.chat_scope`),
is refused once the run is finished, and is neither listed nor revoked here.
"""

import hashlib
import secrets
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from types import MappingProxyType

from fact.api.auth.access import TokenGrant, Viewer
from fact.api.auth.chat_scope import scope_of
from fact.core.access_models import User
from fact.core.auth_models import ApiToken
from fact.core.enums import AccessRole, RunStatus
from fact.core.models import Run
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

PREFIX = "fact_api_"  # tells an API token apart from other Bearer tokens, and in a leaked secret scan
TOKEN_BYTES = 32
TOUCH_EVERY = timedelta(seconds=30)


@dataclass(frozen=True)
class Used:
    """A valid token's record, as a call found it: its person and its rights."""

    user_id: int
    supabase_id: str
    grant: TokenGrant


@dataclass(frozen=True)
class Created:
    row: ApiToken
    token: str  # the only time it is known


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def expired(row: ApiToken, now: datetime) -> bool:
    return row.expires_at <= now


async def create(  # noqa: PLR0913 - the token's fields
    session: AsyncSession, user_id: int, name: str, *, write: bool, admin: bool, days: int, now: datetime | None = None
) -> Created:
    now = now or datetime.now(UTC)
    token = PREFIX + secrets.token_urlsafe(TOKEN_BYTES)
    row = ApiToken(
        user_id=user_id,
        name=name,
        token_hash=token_hash(token),
        write=write,
        admin=admin,
        created_at=now,
        expires_at=now + timedelta(days=days),
    )
    session.add(row)
    await session.flush()
    return Created(row, token)


async def listed(session: AsyncSession, user_id: int) -> list[ApiToken]:
    """Return the tokens the person made, not revoked, expired ones included, newest first; never a chat's."""
    query = (
        select(ApiToken)
        .where(ApiToken.user_id == user_id, ApiToken.revoked_at.is_(None), ApiToken.run_id.is_(None))
        .order_by(ApiToken.created_at.desc(), ApiToken.id.desc())
    )
    return list(await session.scalars(query))


async def revoke(session: AsyncSession, user_id: int, token_id: int, now: datetime | None = None) -> ApiToken | None:
    """Revoke the person's token; None when they made no such token not revoked yet (another person's, a chat's)."""
    row = await session.scalar(
        select(ApiToken).where(
            ApiToken.id == token_id,
            ApiToken.user_id == user_id,
            ApiToken.revoked_at.is_(None),
            ApiToken.run_id.is_(None),
        )
    )
    if row is not None:
        row.revoked_at = now or datetime.now(UTC)
    return row


async def use(sessions: async_sessionmaker[AsyncSession], token: str, now: datetime | None = None) -> Used | None:
    """
    Return a valid token's person and rights, marking it used; None for one unknown, revoked, expired or of a run finished.

    `last_used_at` moves at most once per `TOUCH_EVERY`, as a pool token's: a script may call many times a second.
    """
    now = now or datetime.now(UTC)
    async with sessions() as session:
        found = (
            await session.execute(
                select(ApiToken, User.supabase_id, Run)
                .join(User, User.id == ApiToken.user_id)
                .outerjoin(Run, Run.id == ApiToken.run_id)
                .where(ApiToken.token_hash == token_hash(token))
            )
        ).first()
        if found is None:
            return None
        row, supabase_id, run = found
        if row.revoked_at is not None or expired(row, now):
            return None
        if run is not None and run.status == RunStatus.FINISHED:
            return None
        chat = await scope_of(session, run, row.user_id) if run is not None else None
        used = row.last_used_at
        if used is None or now - used >= TOUCH_EVERY:
            row.last_used_at = now
            await session.commit()
        grant = TokenGrant(row.id, row.name, write=row.write, admin=row.admin, chat=chat)
        return Used(row.user_id, supabase_id, grant)


def narrow(viewer: Viewer) -> Viewer:
    """
    Return the person as their token may act (`docs/spec/access.md`, API tokens).

    With Admin, unchanged; without it, with no factory admin flag and each `admin` role counted as `member`.
    A chat's token keeps the role on the chat's projects alone, `admin` included, and a factory admin is `admin` there:
    what it needs its person for is asked at each call (`fact.api.auth.chat_gate`).
    """
    if viewer.token is None or viewer.token.admin:
        return viewer
    if (chat := viewer.token.chat) is not None:
        mine = {project: role for project, role in viewer.roles.items() if project in chat.projects}
        roles = dict.fromkeys(chat.projects, AccessRole.ADMIN) if viewer.factory_admin else mine
        return replace(viewer, factory_admin=False, roles=MappingProxyType(roles), internal=frozenset(), whole=viewer)
    roles = {project: AccessRole.MEMBER if role == AccessRole.ADMIN else role for project, role in viewer.roles.items()}
    return replace(viewer, factory_admin=False, roles=MappingProxyType(roles), internal=frozenset())


def offers_admin(viewer: Viewer) -> bool:
    """Whether a token of this person may carry Admin: they are a factory admin, or `admin` on a project."""
    return viewer.factory_admin or any(role == AccessRole.ADMIN for role in viewer.roles.values())


def refusal(viewer: Viewer, *, session: bool, registers: bool) -> str | None:
    """
    Return why a policy refuses (403) the viewer's API token, None when it does not or there is none.

    `session`: a route that makes a token, which no token does; `registers`: registering a project, which takes Admin.
    """
    if viewer.token is None:
        return None
    if session:
        return "an API token never makes a token: sign in to make one"
    if registers and not viewer.token.admin:
        return "registering a project takes an API token with Admin"
    return None
