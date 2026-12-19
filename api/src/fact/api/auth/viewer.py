"""
Who a request is (`docs/spec/access.md`, Auth): its `Viewer`, from the credential the route guard read.

A person's viewer carries their factory admin flag and the roles that count now, read from the access table
(`fact.api.auth.access.load_access`) once per request, so `can` and `listed` decide without another read.

An API token is its person, read the same way, with only the rights it carries (`fact.api.auth.api_tokens`).

The session cookie is a person only while a `users` row has both its ids, the `users` id and the account's
(`users.supabase_id`); that same read decides it. A cookie without either, or whose row is gone or is now another
account's, answers 401 like any credential that is not valid (the UI then opens `/login`), on every route but sign-out,
which clears it (`signed_in(stale=True)`), and the public ones, which read it as anonymous. The sign-ins' own
credentials (the Supabase JWT, the local one-time code) are people with no `users` row yet, never read here.
"""

from fact.api.auth import api_tokens
from fact.api.auth.access import ANONYMOUS, Principal, Viewer, load_access
from fact.api.auth.authenticator import Caller
from fact.api.auth.guard import INVALID, identify, unauthorized
from fact.api.auth.webhook import signed
from fastapi import HTTPException, Request

UNKNOWN_SESSION = "this session's account is not known here: sign in again"


async def with_access(request: Request, viewer: Viewer, *, stale: bool = False) -> Viewer:
    """
    Return a person, by the session cookie or an API token, with their factory admin flag and roles; anyone else as is.

    The flag and roles come from the access table, narrowed to an API token's rights (`api_tokens.narrow`).

    401 when no `users` row has the cookie's ids; with `stale`, such a cookie passes as a person with no flag and no
    role instead (sign-out, which clears it).
    """
    if viewer.principal is not Principal.USER or not (viewer.cookie or viewer.token is not None):
        return viewer
    async with request.app.state.sessions() as session:
        loaded = await load_access(session, viewer, request.app.state.settings.access.max_age)
    if loaded is not None:
        return api_tokens.narrow(loaded)
    if stale:
        return viewer
    raise unauthorized(UNKNOWN_SESSION)


def viewer_of(caller: Caller | None) -> Viewer:
    if caller is None:
        return ANONYMOUS
    identity = caller.identity
    return Viewer(
        Principal(caller.auth_class.value),
        pools=caller.pools,
        user_id=identity.user_id if identity is not None else None,
        supabase_id=identity.supabase_id if identity is not None else None,
        cookie=caller.cookie,
        token=caller.api_token,
    )


async def resolve_viewer(request: Request, *, webhook: bool = False) -> Viewer:
    """
    Return who the request is, from the credential the route guard read, else read here.

    A webhook delivery is its signature (401 without a valid one); a credential that is not valid answers 401 and is
    never taken as anonymous; no credential is anonymous.
    """
    if webhook:
        if not await signed(request.app.state.settings, request):
            raise unauthorized(INVALID)
        return Viewer(Principal.WEBHOOK)
    caller: Caller | None = getattr(request.state, "caller", None)
    if caller is not None:
        return viewer_of(caller)
    return viewer_of(await identify(request))


async def lenient_viewer(request: Request) -> Viewer:
    """
    Return the viewer of a public route, with their access, which answers anyone.

    A credential that is not valid, a session cookie of an unknown account included, reads as anonymous.
    """
    try:
        return await with_access(request, await resolve_viewer(request))
    except HTTPException:
        return ANONYMOUS
