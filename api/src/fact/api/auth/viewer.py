"""
Who a request is (`docs/spec/19-cloud.md`, Auth): its `Viewer`, from the credential the route guard read.

A person's viewer carries their factory admin flag and the roles that count now, read from the access table
(`fact.api.auth.access.load_access`) once per request, so `can` and `listed` decide without another read.
"""

from http import HTTPStatus

from fact.api.auth.access import ANONYMOUS, Principal, Viewer, load_access
from fact.api.auth.authenticator import MACHINE_HEADER, BadCredentialError, Caller, NoMachineIdError
from fact.api.auth.guard import INVALID, unauthorized
from fact.api.auth.webhook import signed
from fastapi import HTTPException, Request


async def with_access(request: Request, viewer: Viewer) -> Viewer:
    """Return a person with their factory admin flag and their roles from the access table; anyone else as is."""
    if viewer.principal is not Principal.USER or viewer.user_id is None:
        return viewer
    async with request.app.state.sessions() as session:
        return await load_access(session, viewer, request.app.state.settings.access.max_age)


def viewer_of(caller: Caller | None) -> Viewer:
    if caller is None:
        return ANONYMOUS
    user_id = caller.identity.user_id if caller.identity is not None else None
    return Viewer(Principal(caller.auth_class.value), pools=caller.pools, user_id=user_id)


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
    try:
        return viewer_of(await request.app.state.auth.identify(request))
    except BadCredentialError:
        raise unauthorized(INVALID) from None
    except NoMachineIdError:
        raise HTTPException(HTTPStatus.BAD_REQUEST, f"a runner names its machine in {MACHINE_HEADER}") from None


async def lenient_viewer(request: Request) -> Viewer:
    """Return the viewer of a public route, which answers anyone: a credential that is not valid reads as anonymous."""
    try:
        return await resolve_viewer(request)
    except HTTPException:
        return ANONYMOUS
