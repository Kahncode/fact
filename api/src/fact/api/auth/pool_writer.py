"""The `pool_writer()` policy's check: who may write a pool's pause (`fact.api.auth.policy`)."""

from http import HTTPStatus

from fact.api.auth.access import Action, Principal, Viewer, can, is_factory_admin
from fact.api.auth.chat_gate import require_project
from fact.api.auth.guard import SIGNED_OUT, unauthorized
from fact.api.auth.resolvers import find_project, not_found
from fact.core.pools import pool_key
from fastapi import HTTPException, Request


def path_pool(request: Request) -> str:
    """Return the key of the pool a route's path names, `/pools/{project}/{pool}/...`: `<project>/<pool>`."""
    return pool_key(str(request.path_params.get("project", "")), str(request.path_params.get("pool", "")))


async def _pool_writer(request: Request, viewer: Viewer) -> None:
    """
    Let a factory admin, a runner of the path's pool, or an admin of the pool's project pass.

    A runner passes only with a token of the pool (the factory's own credential reaches any); a person who is an admin
    of the pool's project (`<project>` of `/pools/{project}/{pool}`) passes too.

    A person who may not read that project gets 404, one who reads it with a lower role 403, as on a project route.
    """
    pool, found = path_pool(request), None
    if viewer.principal is Principal.USER:
        async with request.app.state.sessions() as session:
            found = await find_project(session, str(request.path_params.get("project", "")))
        if found is not None:
            request.state.project = found  # the audit log records the project acted on
    if is_factory_admin(viewer):
        return
    if viewer.principal is Principal.RUNNER and (viewer.pools is None or pool in viewer.pools):
        return
    if viewer.principal is Principal.ANONYMOUS:
        raise unauthorized(SIGNED_OUT)
    if viewer.principal is Principal.USER:
        if found is not None:
            await require_project(request, viewer, found)
        if found is None or not can(viewer, found, Action.READ):
            raise not_found()
        if can(viewer, found, Action.ADMIN):
            return
        raise HTTPException(HTTPStatus.FORBIDDEN, f"Your role on {found.name} does not allow this")
    held = ", ".join(sorted(viewer.pools or ())) or "none"
    raise HTTPException(HTTPStatus.FORBIDDEN, f"a {viewer.principal} of pools {held} cannot write pool {pool}")
