"""
Policies: what each route allows, declared as a reusable dependency that carries its data (`19-cloud.md`, Auth).

A route declares one beside its class: `public()`, `webhook()`, `presigned()`, `runner()`, `service()`,
`signed_in()` (a person's own session), `stream()` (the change stream, whose topics the route scopes),
`factory_admin()` (the global operator routes), `pool_writer()` (a runner of the path's `{pool}`, or a factory admin:
a pool's pause) or `project(action, resolver)`. Each is a `Policy` (kind, action, resolver) a test reads from the
route's dependency tree (`route_policies`), and each enforces itself: it resolves the `Viewer` with the API's
credential code, and a project policy resolves the project and asks `can` (`fact.api.auth.access`), answering 404
when the viewer may not, as for a project that does not exist. Nothing here decides access to a project but `can`.

An anonymous visitor (no credential) passes only `project(read, resolver, anonymous=True)`, the reads a public
project's pages make, and `stream()` for one public project's topic (`16-decisions.md`, Public projects); on every
other route it is 401. Every response about a public project is marked `no_store` on the request's state, which
`fact.api.middleware.NoStoreMiddleware` turns into `Cache-Control: no-store`, so making it private takes effect at once.

`mount` refuses a router with a route that declares no policy, or two, as it refuses one with no class, and a `read`
policy on a method other than GET or HEAD.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from http import HTTPStatus

from fact.api.auth.access import ANONYMOUS, Action, Principal, Viewer, can, is_factory_admin, is_public
from fact.api.auth.authenticator import MACHINE_HEADER, BadCredentialError, Caller, NoMachineIdError
from fact.api.auth.guard import (
    INVALID,
    READ_METHODS,
    SIGNED_OUT,
    UnclassedRouteError,
    presigned_url,
    route_class,
    unauthorized,
)
from fact.api.auth.resolvers import Resolver, find_project, not_found
from fact.api.auth.webhook import signed
from fact.core.models import Project
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.dependencies.models import Dependant
from fastapi.params import Depends as DependsParam
from fastapi.routing import APIRoute


class Kind(StrEnum):
    PUBLIC = "public"
    WEBHOOK = "webhook"
    PRESIGNED = "presigned"
    RUNNER = "runner"
    SERVICE = "service"
    SIGNED_IN = "signed_in"
    STREAM = "stream"
    FACTORY_ADMIN = "factory_admin"
    POOL_WRITER = "pool_writer"
    PROJECT = "project"


# Who passes a policy that is about no project: the credential, not a project, decides it.
PASSES: dict[Kind, frozenset[Principal]] = {
    Kind.WEBHOOK: frozenset({Principal.WEBHOOK}),
    Kind.RUNNER: frozenset({Principal.RUNNER, Principal.SERVICE}),
    Kind.SERVICE: frozenset({Principal.SERVICE}),
    Kind.SIGNED_IN: frozenset({Principal.USER, Principal.SERVICE}),
    Kind.STREAM: frozenset({Principal.USER, Principal.SERVICE}),
}
NO_STORE = "no_store"  # `request.state` flag: the response is about a public project (`NoStoreMiddleware`)
STREAM_TOPIC = "topic"  # the change stream's query parameter, `project:<name>` for an anonymous visitor
PROJECT_TOPIC = "project:"


def mark_no_store(request: Request, project: Project) -> None:
    """Mark the response `Cache-Control: no-store` when it is about a public project."""
    if is_public(project):
        setattr(request.state, NO_STORE, True)


@dataclass(frozen=True)
class Policy:
    """A route's policy as data, and the dependency that enforces it; it returns the request's viewer."""

    kind: Kind
    action: Action | None = None  # a project policy's
    resolver: Resolver | None = None  # a project policy's
    anonymous: bool = False  # a project read an anonymous visitor may make, on a public project

    def __str__(self) -> str:
        """Write the policy as the route snapshot does: `runner`, `project(read, by_run(run_id), anonymous)`."""
        if self.kind is not Kind.PROJECT:
            return str(self.kind)
        suffix = ", anonymous" if self.anonymous else ""
        return f"{self.kind}({self.action}, {self.resolver}{suffix})"

    @property
    def admits_anonymous(self) -> bool:
        """Whether a request without a credential reaches this policy (the class guard reads it)."""
        return self.kind is Kind.STREAM or (self.kind is Kind.PROJECT and self.anonymous)

    async def __call__(self, request: Request) -> Viewer:
        if self.kind is Kind.PRESIGNED:  # the URL's signature is the credential: it names no one
            if not presigned_url(request):
                raise unauthorized(INVALID)
            viewer = ANONYMOUS
        elif self.kind is Kind.PUBLIC:
            viewer = await _lenient_viewer(request)
        else:
            viewer = await resolve_viewer(request, webhook=self.kind is Kind.WEBHOOK)
        anonymous = viewer.principal is Principal.ANONYMOUS
        if anonymous and self.admits_anonymous and request.method not in READ_METHODS:
            raise unauthorized(SIGNED_OUT)  # `mount` refuses such a route; this keeps it so
        if self.kind is Kind.PROJECT:
            await self._project(request, viewer)
        elif self.kind is Kind.STREAM and anonymous:
            await self._stream_project(request, viewer)
        elif self.kind is Kind.POOL_WRITER:
            _pool_writer(viewer, str(request.path_params.get("pool", "")))
        elif self.kind not in {Kind.PUBLIC, Kind.PRESIGNED}:
            _require(self.kind, viewer)
        request.state.viewer = viewer
        return viewer

    async def _project(self, request: Request, viewer: Viewer) -> None:
        if self.resolver is None or self.action is None:
            msg = "a project policy needs an action and a resolver"
            raise TypeError(msg)
        if viewer.principal is Principal.ANONYMOUS and not self.anonymous:
            raise unauthorized(SIGNED_OUT)  # signed-in only: the class guard refused it already
        async with request.app.state.sessions() as session:
            found = await self.resolver(request, session)
        if not can(viewer, found, self.action):
            raise not_found()  # never 403: that would tell a probe the project exists
        request.state.project = found
        mark_no_store(request, found)

    async def _stream_project(self, request: Request, viewer: Viewer) -> None:
        """
        Let an anonymous visitor follow one public project: exactly one topic, `project:<name>`, of a project it reads.

        Any other topic is 401 (not signed in); a private, internal or unknown project 404.
        """
        topics = request.query_params.getlist(STREAM_TOPIC)
        if len(topics) != 1 or not topics[0].startswith(PROJECT_TOPIC) or not topics[0].removeprefix(PROJECT_TOPIC):
            raise unauthorized(SIGNED_OUT)
        async with request.app.state.sessions() as session:
            found = await find_project(session, topics[0].removeprefix(PROJECT_TOPIC))
        if found is None or not can(viewer, found, Action.READ):
            raise not_found()
        request.state.project = found
        mark_no_store(request, found)


def _require(kind: Kind, viewer: Viewer) -> None:
    allowed = is_factory_admin(viewer) if kind is Kind.FACTORY_ADMIN else viewer.principal in PASSES[kind]
    if allowed:
        return
    if viewer.principal is Principal.ANONYMOUS:
        raise unauthorized(SIGNED_OUT)
    raise HTTPException(HTTPStatus.FORBIDDEN, f"a {viewer.principal} cannot call a {kind} route")


def _pool_writer(viewer: Viewer, pool: str) -> None:
    """Let a factory admin pass, and a runner only with a token of `pool` (the factory's own credential reaches any)."""
    if is_factory_admin(viewer):
        return
    if viewer.principal is Principal.RUNNER and viewer.pool in {None, pool}:
        return
    if viewer.principal is Principal.ANONYMOUS:
        raise unauthorized(SIGNED_OUT)
    raise HTTPException(HTTPStatus.FORBIDDEN, f"a {viewer.principal} of pool {viewer.pool} cannot write pool {pool}")


def viewer_of(caller: Caller | None) -> Viewer:
    if caller is None:
        return ANONYMOUS
    user_id = caller.identity.user_id if caller.identity is not None else None
    return Viewer(Principal(caller.auth_class.value), pool=caller.pool, user_id=user_id)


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


async def _lenient_viewer(request: Request) -> Viewer:
    """Return the viewer of a public route, which answers anyone: a credential that is not valid reads as anonymous."""
    try:
        return await resolve_viewer(request)
    except HTTPException:
        return ANONYMOUS


def public() -> DependsParam:
    return Depends(Policy(Kind.PUBLIC))


def webhook() -> DependsParam:
    return Depends(Policy(Kind.WEBHOOK))


def presigned() -> DependsParam:
    return Depends(Policy(Kind.PRESIGNED))


def runner() -> DependsParam:
    return Depends(Policy(Kind.RUNNER))


def service() -> DependsParam:
    return Depends(Policy(Kind.SERVICE))


def signed_in() -> DependsParam:
    return Depends(Policy(Kind.SIGNED_IN))


def stream() -> DependsParam:
    """Declare the change stream's: a person or the service, or an anonymous visitor following one public project."""
    return Depends(Policy(Kind.STREAM))


def factory_admin() -> DependsParam:
    return Depends(Policy(Kind.FACTORY_ADMIN))


def pool_writer() -> DependsParam:
    return Depends(Policy(Kind.POOL_WRITER))


def project(action: Action | str, resolver: Resolver, *, anonymous: bool = False) -> DependsParam:
    """
    Declare a project policy; `anonymous=True` marks a read of a public project's pages, which anyone may make.

    Only a `read` admits an anonymous visitor: every write is signed in.
    """
    if anonymous and Action(action) is not Action.READ:
        msg = "only a read admits an anonymous visitor"
        raise TypeError(msg)
    return Depends(Policy(Kind.PROJECT, Action(action), resolver, anonymous=anonymous))


def route_policies(dependant: Dependant) -> list[Policy]:
    """Every policy in a route's dependency tree (`APIRoute.dependant`), outermost first."""
    return list(_walk(dependant))


def _walk(dependant: Dependant) -> Iterator[Policy]:
    for sub in dependant.dependencies:
        if isinstance(sub.call, Policy):
            yield sub.call
        yield from _walk(sub)


def route_policy(route: APIRoute) -> Policy:
    """Return the one policy `route` declares; raise `UnclassedRouteError` otherwise."""
    policies = route_policies(route.dependant)
    if len(policies) != 1:
        msg = f"{sorted(route.methods)} {route.path} declares {len(policies)} policies, not one"
        raise UnclassedRouteError(msg)
    return policies[0]


def mount(app: FastAPI, router: APIRouter) -> None:
    """
    Include `router`, once each of its routes declares exactly one class and exactly one policy.

    A `read` policy (and the stream's, which an anonymous visitor passes) only on a GET or HEAD: a read never writes,
    and an anonymous visitor never passes anything else.
    """
    for route in router.routes:
        if not isinstance(route, APIRoute):
            msg = f"{route!r} is not an API route: it cannot declare an auth class"
            raise UnclassedRouteError(msg)
        route_class(route)
        policy = route_policy(route)
        if (policy.action is Action.READ or policy.admits_anonymous) and not route.methods <= READ_METHODS:
            msg = f"{sorted(route.methods)} {route.path} declares {policy}, a read, on a method that is not GET or HEAD"
            raise UnclassedRouteError(msg)
    app.include_router(router)
