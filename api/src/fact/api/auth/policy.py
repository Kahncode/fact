"""
Policies: what each route allows, declared as a reusable dependency that carries its data (`docs/spec/access.md`, Auth).

A route declares one beside its class: `public()`, `webhook()`, `presigned()`, `runner()`, `service()`,
`signed_in()` (a person's own session; `signed_in(stale=True)`, sign-out, also takes a session cookie of an
unknown account, which every other route refuses with 401, `fact.api.auth.viewer`), `stream()` (the change stream, whose topics the route scopes),
`listed()` (a list across projects, which the route narrows to what `listed` lets through: projects, search,
notifications, Home's aggregates), `home_admin()` (registering a project: the route checks the person's `admin` on
the home repository with GitHub, a factory admin skips it), `factory_admin()` (the global operator routes),
`pool_writer()` (a runner of the path's pool, `/pools/{project}/{pool}`, an admin of the pool's project, or a
factory admin: a pool's pause), `github_job()` (a GitHub runners
job's OIDC token alone: the exchange for its run's credentials) or `project(read|write|admin, resolver)`. Each is a `Policy` (policy type, action, resolver) a test reads from the
route's dependency tree (`route_policies`), and each enforces itself: it resolves the `Viewer` with the API's
credential code (a person with their factory admin flag and roles, `access.load_access`), and a project policy resolves the project and asks `can` (`fact.api.auth.access`; a `write` on a factory run's subject
asks `admin`, `fact.api.auth.resolvers`), answering 404
when the viewer may not read it, as for a project that does not exist, and 403 when they read it but their role does not
allow the action (a `viewer`'s write, a `member`'s admin action). Nothing here decides access to a project but `can`.

An anonymous visitor (no credential) passes only `project(read, resolver, anonymous=True)`, the reads a public
project's pages make, and `stream()` for one public project's topic (`docs/spec/access.md`, Public projects); on every
other route it is 401. Every response about a public project is marked `no_store` on the request's state, which
`fact.api.middleware.NoStoreMiddleware` turns into `Cache-Control: no-store`, so making it private takes effect at once.

A credential limited to one run (a run token, `Caller.run_id`: a GitHub runners job's, or a project run's control
activities') passes only `runner(run=True)`, the routes that check the run themselves (`fact.api.auth.scope`); a job's OIDC token passes only `github_job()`; both get 403 elsewhere.
`runner(pool=True)` is a route only a runner calls about the pools it serves (its projects, heartbeat, notifications,
Temporal JWT, its own token): only pool tokens pass it, the factory's own credential gets 403.
"""

from dataclasses import dataclass
from enum import StrEnum
from http import HTTPStatus

from fact.api.auth.access import ANONYMOUS, Action, Principal, Viewer, can, is_factory_admin, is_public
from fact.api.auth.authenticator import Caller
from fact.api.auth.guard import INVALID, READ_METHODS, SIGNED_OUT, presigned_url, unauthorized
from fact.api.auth.pool_writer import _pool_writer
from fact.api.auth.resolvers import Resolver, find_project, not_found
from fact.api.auth.viewer import lenient_viewer, resolve_viewer, with_access
from fact.core.models import Project
from fastapi import Depends, HTTPException, Request
from fastapi.params import Depends as DependsParam


class PolicyType(StrEnum):
    PUBLIC = "public"
    WEBHOOK = "webhook"
    PRESIGNED = "presigned"
    RUNNER = "runner"
    SERVICE = "service"
    SIGNED_IN = "signed_in"
    STREAM = "stream"
    LISTED = "listed"
    HOME_ADMIN = "home_admin"
    FACTORY_ADMIN = "factory_admin"
    POOL_WRITER = "pool_writer"
    GITHUB_JOB = "github_job"
    PROJECT = "project"


# Who passes a policy that is about no project: the credential, not a project, decides it.
PASSES: dict[PolicyType, frozenset[Principal]] = {
    PolicyType.WEBHOOK: frozenset({Principal.WEBHOOK}),
    PolicyType.RUNNER: frozenset({Principal.RUNNER, Principal.SERVICE}),
    PolicyType.SERVICE: frozenset({Principal.SERVICE}),
    PolicyType.SIGNED_IN: frozenset({Principal.USER, Principal.SERVICE}),
    PolicyType.STREAM: frozenset({Principal.USER, Principal.SERVICE}),
    PolicyType.LISTED: frozenset({Principal.USER, Principal.SERVICE}),
    PolicyType.HOME_ADMIN: frozenset({Principal.USER, Principal.SERVICE}),
}
SERVES_NO_POOL = "the factory's own credential serves no pool: a runner presents the pool tokens of the pools it serves"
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

    policy_type: PolicyType
    action: Action | None = None  # a project policy's
    resolver: Resolver | None = None  # a project policy's
    anonymous: bool = False  # a project read an anonymous visitor may make, on a public project
    run: bool = False  # a runner route that checks the run itself, so a run token passes it
    pool: bool = False  # a runner route only pool tokens pass: the factory's own credential serves no pool
    stale: bool = False  # a session cookie of an unknown account passes too, with no flag or role: sign-out clears it

    def __str__(self) -> str:
        """Write the policy as the route snapshot does: `runner`, `project(read, by_run(run_id), anonymous)`."""
        if self.policy_type is PolicyType.RUNNER and self.run:
            return "runner(run)"
        if self.policy_type is PolicyType.RUNNER and self.pool:
            return "runner(pool)"
        if self.policy_type is PolicyType.SIGNED_IN and self.stale:
            return "signed_in(stale)"
        if self.policy_type is not PolicyType.PROJECT:
            return str(self.policy_type)
        suffix = ", anonymous" if self.anonymous else ""
        return f"{self.policy_type}({self.action}, {self.resolver}{suffix})"

    @property
    def admits_anonymous(self) -> bool:
        """Whether a request without a credential reaches this policy (the class guard reads it)."""
        return self.policy_type is PolicyType.STREAM or (self.policy_type is PolicyType.PROJECT and self.anonymous)

    async def __call__(self, request: Request) -> Viewer:
        self._limited(getattr(request.state, "caller", None))
        if self.policy_type is PolicyType.PRESIGNED:  # the URL's signature is the credential: it names no one
            if not presigned_url(request):
                raise unauthorized(INVALID)
            viewer = ANONYMOUS
        elif self.policy_type is PolicyType.PUBLIC:
            viewer = await lenient_viewer(request)
        else:
            viewer = await resolve_viewer(request, webhook=self.policy_type is PolicyType.WEBHOOK)
            viewer = await with_access(request, viewer, stale=self.stale)
        anonymous = viewer.principal is Principal.ANONYMOUS
        if anonymous and self.admits_anonymous and request.method not in READ_METHODS:
            raise unauthorized(SIGNED_OUT)  # `mount` refuses such a route; this keeps it so
        if self.policy_type is PolicyType.PROJECT:
            await self._project(request, viewer)
        elif self.policy_type is PolicyType.STREAM and anonymous:
            await self._stream_project(request, viewer)
        elif self.policy_type is PolicyType.POOL_WRITER:
            await _pool_writer(request, viewer)
        elif self.policy_type not in {PolicyType.PUBLIC, PolicyType.PRESIGNED, PolicyType.GITHUB_JOB}:
            _require(self.policy_type, viewer)
        if self.pool and viewer.pools is None:
            raise HTTPException(HTTPStatus.FORBIDDEN, SERVES_NO_POOL)
        request.state.viewer = viewer
        return viewer

    def _limited(self, caller: Caller | None) -> None:
        """Refuse (403) a credential limited to one run, or a job's OIDC token, outside the routes it is for."""
        job = caller is not None and caller.github_job is not None
        if self.policy_type is PolicyType.GITHUB_JOB and not job:
            raise HTTPException(
                HTTPStatus.FORBIDDEN, "only a GitHub runners job's OIDC token exchanges for credentials"
            )
        if job and self.policy_type is not PolicyType.GITHUB_JOB:
            raise HTTPException(HTTPStatus.FORBIDDEN, "a GitHub OIDC token only exchanges for its run's credentials")
        if (
            caller is not None
            and caller.run_id is not None
            and not (self.policy_type is PolicyType.RUNNER and self.run)
        ):
            raise HTTPException(HTTPStatus.FORBIDDEN, "a run token reaches only its own run's runner routes")

    async def _project(self, request: Request, viewer: Viewer) -> None:
        if self.resolver is None or self.action is None:
            msg = "a project policy needs an action and a resolver"
            raise TypeError(msg)
        if viewer.principal is Principal.ANONYMOUS and not self.anonymous:
            raise unauthorized(SIGNED_OUT)  # signed-in only: the class guard refused it already
        async with request.app.state.sessions() as session:
            resolved = await self.resolver(request, session)
        if resolved is None:  # a start naming no project: searching every project's tasks is an operator's
            if is_factory_admin(viewer):
                return
            raise not_found()
        found = resolved.project
        # a factory run's subject: only its admins act on it (its onboarding, its AI edit), its other people read
        action = Action.ADMIN if resolved.subject and self.action is Action.WRITE else self.action
        if not can(viewer, found, action):
            if action is not Action.READ and can(viewer, found, Action.READ):  # it sees the project already
                raise HTTPException(HTTPStatus.FORBIDDEN, f"Your role on {found.name} does not allow this")
            raise not_found()  # never 403 to one who may not read it: that would tell a probe the project exists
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


def _require(policy_type: PolicyType, viewer: Viewer) -> None:
    allowed = (
        is_factory_admin(viewer) if policy_type is PolicyType.FACTORY_ADMIN else viewer.principal in PASSES[policy_type]
    )
    if allowed:
        return
    if viewer.principal is Principal.ANONYMOUS:
        raise unauthorized(SIGNED_OUT)
    raise HTTPException(HTTPStatus.FORBIDDEN, f"a {viewer.principal} cannot call a {policy_type} route")


def public() -> DependsParam:
    return Depends(Policy(PolicyType.PUBLIC))


def webhook() -> DependsParam:
    return Depends(Policy(PolicyType.WEBHOOK))


def presigned() -> DependsParam:
    return Depends(Policy(PolicyType.PRESIGNED))


def runner(*, run: bool = False, pool: bool = False) -> DependsParam:
    """
    Declare a runner route; `run=True`: it checks the run itself, so a run token of that run passes it too.

    `pool=True`: a route only a runner calls, about the pools it serves, which only pool tokens pass (403 for the
    factory's own credential, which is never a runner credential and serves no pool).
    """
    return Depends(Policy(PolicyType.RUNNER, run=run, pool=pool))


def github_job() -> DependsParam:
    """Declare the exchange of a GitHub runners job's OIDC token for its run's credentials: that token alone."""
    return Depends(Policy(PolicyType.GITHUB_JOB))


def service() -> DependsParam:
    return Depends(Policy(PolicyType.SERVICE))


def signed_in(*, stale: bool = False) -> DependsParam:
    """
    Declare a person's or the service's own session.

    `stale=True`: a session cookie whose account no `users` row has (`fact.api.auth.viewer`) passes too, as a person with
    no flag and no role, rather than 401: sign-out, which must clear such a cookie.
    """
    return Depends(Policy(PolicyType.SIGNED_IN, stale=stale))


def stream() -> DependsParam:
    """Declare the change stream's: a person or the service, or an anonymous visitor following one public project."""
    return Depends(Policy(PolicyType.STREAM))


def listed() -> DependsParam:
    """Declare a list across projects: a person or the service; the route keeps only what `access.listed` lets through."""
    return Depends(Policy(PolicyType.LISTED))


def home_admin() -> DependsParam:
    """Declare registering a project: a person or the service; the route checks `admin` on the home repository."""
    return Depends(Policy(PolicyType.HOME_ADMIN))


def factory_admin() -> DependsParam:
    return Depends(Policy(PolicyType.FACTORY_ADMIN))


def pool_writer() -> DependsParam:
    return Depends(Policy(PolicyType.POOL_WRITER))


def project(action: Action | str, resolver: Resolver, *, anonymous: bool = False) -> DependsParam:
    """
    Declare a project policy; `anonymous=True` marks a read of a public project's pages, which anyone may make.

    Only a `read` admits an anonymous visitor: every write and admin action is signed in.
    """
    if anonymous and Action(action) is not Action.READ:
        msg = "only a read admits an anonymous visitor"
        raise TypeError(msg)
    return Depends(Policy(PolicyType.PROJECT, Action(action), resolver, anonymous=anonymous))
