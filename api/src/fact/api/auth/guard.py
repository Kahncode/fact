"""
Deny by default: every route declares exactly one class, as a dependency.

`mount` refuses a router with a route that declares none, or two.

A route declares its class with `dependencies=[USER]` (or `RUNNER`, `SERVICE`, `WEBHOOK`, `PUBLIC`), on the route or
on its whole router. No credential, or one that is not valid (a revoked pool token), answers 401; a valid one of a class the route does not
accept (`ACCEPTS`) answers 403, and so does a write the session cookie authenticates without the API's own `Origin`.
A `webhook` route's credential is the delivery's HMAC signature (`fact.api.auth.webhook`): without a valid one, 401.
A `presigned` route's is the URL's own signature (`fact.core.presign`), which the local artifact store issued for that
method and key: without a valid, unexpired one, 401.
"""

from collections.abc import Iterable
from http import HTTPStatus

from fact.api.auth.authenticator import MACHINE_HEADER, BadCredentialError, Caller, NoMachineIdError
from fact.api.auth.classes import ACCEPTS, AuthClass
from fact.api.auth.session import SAFE_METHODS, same_origin
from fact.api.auth.webhook import signed
from fact.core.artifacts import LocalArtifactStore
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.params import Depends as DependsParam
from fastapi.routing import APIRoute

INVALID = "invalid credentials"
SIGNED_OUT = "not signed in"


def unauthorized(detail: str) -> HTTPException:
    return HTTPException(HTTPStatus.UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"})


class Requires:
    """The dependency that declares a route's class and checks the caller against it."""

    def __init__(self, auth_class: AuthClass) -> None:
        self.auth_class = auth_class

    async def __call__(self, request: Request) -> None:
        if self.auth_class is AuthClass.PUBLIC:
            return
        if self.auth_class is AuthClass.WEBHOOK:  # the body's signature is the credential, never a token or cookie
            if not await signed(request.app.state.settings, request):
                raise unauthorized(INVALID)
            return
        if self.auth_class is AuthClass.PRESIGNED:  # the URL's signature is the credential, never a token or cookie
            if not presigned(request):
                raise unauthorized(INVALID)
            return
        try:
            caller = await request.app.state.auth.identify(request)
        except BadCredentialError:
            raise unauthorized(INVALID) from None
        except NoMachineIdError:
            raise HTTPException(HTTPStatus.BAD_REQUEST, f"a runner names its machine in {MACHINE_HEADER}") from None
        if caller is None:
            raise unauthorized(SIGNED_OUT)
        check(self.auth_class, caller, request)
        request.state.caller = caller  # routes scoped to a pool read it (`scope`)


def presigned(request: Request) -> bool:
    """Whether the URL is one the local artifact store signed for this method (HEAD reads as GET) and key."""
    store = request.app.state.artifacts
    if not isinstance(store, LocalArtifactStore):
        return False
    method = "GET" if request.method == "HEAD" else request.method
    query = request.query_params
    key = str(request.path_params.get("key", ""))
    return store.signer.valid(method, key, query.get("expires"), query.get("signature"))


def check(auth_class: AuthClass, caller: Caller, request: Request) -> None:
    if caller.auth_class not in ACCEPTS[auth_class]:
        raise HTTPException(HTTPStatus.FORBIDDEN, f"a {caller.auth_class} credential cannot call a {auth_class} route")
    if caller.cookie and request.method not in SAFE_METHODS and not same_origin(request):
        raise HTTPException(HTTPStatus.FORBIDDEN, "a write from another origin")


USER = Depends(Requires(AuthClass.USER))
RUNNER = Depends(Requires(AuthClass.RUNNER))
SERVICE = Depends(Requires(AuthClass.SERVICE))
WEBHOOK = Depends(Requires(AuthClass.WEBHOOK))
PRESIGNED = Depends(Requires(AuthClass.PRESIGNED))
PUBLIC = Depends(Requires(AuthClass.PUBLIC))


class UnclassedRouteError(Exception):
    """A route that declares no class, or more than one: it is never mounted."""


def route_classes(dependencies: Iterable[DependsParam]) -> list[AuthClass]:
    return [d.dependency.auth_class for d in dependencies if isinstance(d.dependency, Requires)]


def route_class(route: APIRoute) -> AuthClass:
    """Return the one class `route` declares; raise `UnclassedRouteError` otherwise."""
    classes = route_classes(route.dependencies)
    if len(classes) != 1:
        msg = f"{sorted(route.methods)} {route.path} declares {len(classes)} auth classes, not one"
        raise UnclassedRouteError(msg)
    return classes[0]


def mount(app: FastAPI, router: APIRouter) -> None:
    """Include `router`, once each of its routes declares exactly one class."""
    for route in router.routes:
        if not isinstance(route, APIRoute):
            msg = f"{route!r} is not an API route: it cannot declare an auth class"
            raise UnclassedRouteError(msg)
        route_class(route)
    app.include_router(router)
