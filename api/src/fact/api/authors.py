"""Who a person is in what they say (the task's conversation, instructions for a run): named by their sign-in."""

from fact.api.auth.authenticator import Caller
from fact.core.conversation import AUTHOR_MAX_CHARS
from fastapi import Request

LOCAL_AUTHOR = "you"  # a local sign-in names no one


def author_of(request: Request) -> str:
    """Name the signed-in person: their name, else their email; a local sign-in names no one."""
    caller: Caller | None = getattr(request.state, "caller", None)
    identity = caller.identity if caller is not None else None
    name = (identity.name or identity.email) if identity is not None else None
    return (name or LOCAL_AUTHOR)[:AUTHOR_MAX_CHARS]
