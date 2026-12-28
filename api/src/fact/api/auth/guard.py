"""
Deny by default: every route declares exactly one class, as a dependency.

`mount` (`fact.api.auth.mounting`) refuses a router with a route that declares none, or two; or no policy, or two.

A route declares its class with `dependencies=[USER]` (or `RUNNER`, `SERVICE`, `WEBHOOK`, `PUBLIC`, `POOL`), on the route or
on its whole router. No credential, or one that is not valid, answers 401 (naming the pools of
the pool tokens it sent when all are revoked); a valid one of a class the route does not
accept (`ACCEPTS`) answers 403, and so does a write the session cookie authenticates without the API's own `Origin`.
A Read API token (`fact.api.auth.api_tokens`) is refused (403) on every method but GET and HEAD, whatever the route.
A `webhook` route's credential is the delivery's HMAC signature (`fact.api.auth.webhook`): without a valid one, 401.
A `presigned` route's is the URL's own signature (`fact.core.presign`), which the local artifact store issued for that
method and key: without a valid, unexpired one, 401.

A `user` route lets a request with no credential through to its policy only when that policy admits an anonymous
visitor (`admits_anonymous`: a public project's reads and the change stream) and only on a GET or HEAD; the policy then
decides (`fact.api.auth.policy`). Any other request without a credential is 401 here.
"""

from collections.abc import Iterable
from http import HTTPStatus

from fact.api.auth.authenticator import (
    MACHINE_HEADER,
    BadCredentialError,
    Caller,
    NoMachineIdError,
    RevokedTokensError,
)
from fact.api.auth.classes import ACCEPTS, AuthClass
from fact.api.auth.pool_tokens import OtherMachineError
from fact.api.auth.session import SAFE_METHODS, same_origin
from fact.api.auth.webhook import signed
from fact.core.artifacts import LocalArtifactStore
from fastapi import Depends, HTTPException, Request
from fastapi.params import Depends as DependsParam
from fastapi.routing import APIRoute

INVALID = "invalid credentials"
REVOKED_POOLS = "revoked_pools"  # on the request's state: the pools `RevokedPoolsMiddleware` names in the answer
READ_METHODS = frozenset({"GET", "HEAD"})  # the only methods an anonymous visitor ever passes
SIGNED_OUT = "not signed in"
READ_TOKEN = "a Read API token only reads"  # noqa: S105 - a message, no secret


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
            if not presigned_url(request):
                raise unauthorized(INVALID)
            return
        caller = await identify(request)
        if caller is None:
            if self.auth_class is AuthClass.USER and admits_anonymous(request):
                return  # the route's policy decides what an anonymous visitor reads
            raise unauthorized(SIGNED_OUT)
        check(self.auth_class, caller, request)
        request.state.caller = caller  # routes scoped to a pool read it (`scope`)


async def identify(request: Request) -> Caller | None:
    """
    Return the request's caller (`Authenticator.identify`), None without a credential.

    401 for a credential that is not valid, 400 for a pool token without its machine id, 403 for a pool token bound
    to another machine. The pools of the revoked pool tokens it carried go on its state, for the answer to name.
    """
    try:
        caller: Caller | None = await request.app.state.auth.identify(request)
    except RevokedTokensError as exc:
        setattr(request.state, REVOKED_POOLS, exc.pools)
        raise unauthorized(str(exc)) from None
    except BadCredentialError:
        raise unauthorized(INVALID) from None
    except NoMachineIdError:
        raise HTTPException(HTTPStatus.BAD_REQUEST, f"a runner names its machine in {MACHINE_HEADER}") from None
    except OtherMachineError as exc:
        raise HTTPException(HTTPStatus.FORBIDDEN, str(exc)) from None
    if caller is not None and caller.revoked_pools:
        setattr(request.state, REVOKED_POOLS, caller.revoked_pools)
    return caller


def admits_anonymous(request: Request) -> bool:
    """Whether the request is a read of a route whose policy admits an anonymous visitor (it decides the rest)."""
    route = request.scope.get("route")
    if request.method not in READ_METHODS or not isinstance(route, APIRoute):
        return False
    return any(getattr(d.call, "admits_anonymous", False) is True for d in route.dependant.dependencies)


def presigned_url(request: Request) -> bool:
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
    if caller.api_token is not None and not caller.api_token.write and request.method not in READ_METHODS:
        raise HTTPException(HTTPStatus.FORBIDDEN, READ_TOKEN)


USER = Depends(Requires(AuthClass.USER))
RUNNER = Depends(Requires(AuthClass.RUNNER))
SERVICE = Depends(Requires(AuthClass.SERVICE))
WEBHOOK = Depends(Requires(AuthClass.WEBHOOK))
PRESIGNED = Depends(Requires(AuthClass.PRESIGNED))
PUBLIC = Depends(Requires(AuthClass.PUBLIC))
POOL = Depends(Requires(AuthClass.POOL))


class UnclassedRouteError(Exception):
    """A route that declares no class or no policy, or more than one: it is never mounted."""


def route_classes(dependencies: Iterable[DependsParam]) -> list[AuthClass]:
    return [d.dependency.auth_class for d in dependencies if isinstance(d.dependency, Requires)]


def route_class(route: APIRoute) -> AuthClass:
    """Return the one class `route` declares; raise `UnclassedRouteError` otherwise."""
    classes = route_classes(route.dependencies)
    if len(classes) != 1:
        msg = f"{sorted(route.methods or ())} {route.path} declares {len(classes)} auth classes, not one"
        raise UnclassedRouteError(msg)
    return classes[0]
