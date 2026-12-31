"""
A chat's API tokens (`docs/spec/chat-access.md`): how its agent acts in fact as the person who writes to it.

A row of `api_tokens` with its run (`run_id`): it reads and writes as its person on the chat's projects alone
(`fact.api.auth.api_tokens.narrow`), and asks them before it acts (`fact.api.auth.chat_gate`). The chat's runner asks for the token of the person each turn answers
(`fact.api.routers.chat_tokens`), whom the API itself saw write there (`ChatWriter`, or who started the run).

Each person has one per run. Its value is not random but derived from the API's own secret, the run and the person, so
a later turn, a retry or a restarted runner gets the same one while only its SHA-256 is stored. Every request for it
moves its expiry `LIFETIME` ahead, and `api_tokens.use` refuses it once the run is finished, so nothing has to revoke
it. Never log one.
"""

import base64
import hashlib
import hmac
from datetime import UTC, datetime, timedelta

from fact.api.auth.api_tokens import PREFIX, token_hash
from fact.core.auth_models import ApiToken, ChatWriter
from fact.core.models import Run
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

LIFETIME = timedelta(days=1)  # past the last turn: what a run that never reports its end leaves alive
NAME = "Chat"  # its name in the audit log


def _value(secret: str, run_id: str, user_id: int) -> str:
    key = hmac.new(secret.encode(), b"fact chat token", hashlib.sha256).digest()
    digest = hmac.new(key, f"{run_id}.{user_id}".encode(), hashlib.sha256).digest()
    return PREFIX + base64.urlsafe_b64encode(digest).decode().rstrip("=")


async def note_writer(sessions: async_sessionmaker[AsyncSession], run_id: str, user_id: int) -> None:
    """Record that the person writes in the run, in a transaction of its own: the turn may ask before the route ends."""
    async with sessions() as session:
        if await session.get(ChatWriter, (run_id, user_id)) is not None:
            return
        session.add(ChatWriter(run_id=run_id, user_id=user_id))
        try:
            await session.commit()
        except IntegrityError:  # another message of theirs, at the same moment
            await session.rollback()


async def wrote(session: AsyncSession, run: Run, user_id: int) -> bool:
    """Whether the person wrote in the run: its first message, by starting it, or one since."""
    return run.started_by_user == user_id or await session.get(ChatWriter, (run.id, user_id)) is not None


async def issue(
    session: AsyncSession, secret: str, run_id: str, user_id: int, now: datetime | None = None
) -> tuple[str, datetime]:
    """Return the person's token in the run, made the first time, and when it now expires; commits."""
    now = now or datetime.now(UTC)
    value, expires = _value(secret, run_id, user_id), now + LIFETIME
    query = select(ApiToken).where(ApiToken.token_hash == token_hash(value))
    row = await session.scalar(query)
    if row is None:
        row = ApiToken(
            user_id=user_id,
            run_id=run_id,
            name=NAME,
            token_hash=token_hash(value),
            write=True,
            admin=False,
            created_at=now,
            expires_at=expires,
        )
        session.add(row)
        try:
            await session.commit()
        except IntegrityError:  # another request for the same token made it
            await session.rollback()
        return value, expires
    row.expires_at = expires
    await session.commit()
    return value, expires
