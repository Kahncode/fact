"""
The one-time codes of `fact dev`'s local sign-in URL (`/auth/local?code=...`).

Stored hashed in `sign_in_codes`, each is valid for `CODE_LIFETIME` and exchanged once for the session cookie.

In the database rather than the API's memory, so a code `fact dev` asked for still works after an API restart.
"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from fact.core.auth_models import SignInCode
from fact.core.db import changed_rows
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

CODE_LIFETIME = timedelta(minutes=10)
CODE_BYTES = 24


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


async def create_code(sessions: async_sessionmaker[AsyncSession], now: datetime | None = None) -> tuple[str, datetime]:
    """Return a new code and when it expires; codes already expired go."""
    now = now or datetime.now(UTC)
    code = secrets.token_urlsafe(CODE_BYTES)
    expires_at = now + CODE_LIFETIME
    async with sessions() as session:
        await session.execute(delete(SignInCode).where(SignInCode.expires_at < now))
        session.add(SignInCode(code_hash=_hash(code), expires_at=expires_at))
        await session.commit()
    return code, expires_at


async def redeem(sessions: async_sessionmaker[AsyncSession], code: str, now: datetime | None = None) -> bool:
    """Use `code`: True only the first time, before it expires."""
    now = now or datetime.now(UTC)
    async with sessions() as session:
        used = await changed_rows(
            session,
            update(SignInCode)
            .where(SignInCode.code_hash == _hash(code), SignInCode.used_at.is_(None), SignInCode.expires_at > now)
            .values(used_at=now),
        )
        await session.commit()
        return used == 1
