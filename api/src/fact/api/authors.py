"""
Who a person is in what they say (the task's conversation, instructions for a run, a pool's pause): their GitHub login.

A person is shown by their GitHub login, never by an email (`docs/spec/access.md`, Public projects): the login is the
one `project_access` stores on their `users` row, read from their Supabase GitHub identity at sign-in, never from the
JWT's `user_metadata`, which the person writes. A Supabase account with no GitHub identity is a factory admin's email
sign-in, authored `factory admin`; the local sign-in (and `fact dev`'s token) names no one.
"""

from fact.api.auth.authenticator import Caller
from fact.core.access_models import LOCAL_USER, User
from fact.core.conversation import AUTHOR_MAX_CHARS
from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

LOCAL_AUTHOR = "you"  # a local sign-in names no one
FACTORY_ADMIN_AUTHOR = "factory admin"  # an email sign-in, a factory admin's fallback with no GitHub identity


async def author_of(request: Request, session: AsyncSession) -> str:
    """Name the signed-in person: their GitHub login, else `factory admin`; a local sign-in names no one."""
    caller: Caller | None = getattr(request.state, "caller", None)
    user_id = caller.identity.user_id if caller is not None and caller.identity is not None else None
    if user_id is None:
        return LOCAL_AUTHOR
    user = await session.get(User, user_id)
    return LOCAL_AUTHOR if user is None else author_name(user)


def author_name(user: User) -> str:
    """Name a person as what they write is signed."""
    if user.supabase_id == LOCAL_USER:
        return LOCAL_AUTHOR
    return (user.github_login or FACTORY_ADMIN_AUTHOR)[:AUTHOR_MAX_CHARS]
