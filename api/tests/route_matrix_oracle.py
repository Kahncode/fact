"""
What each route allows each caller, written from the policies (`docs/spec/19-cloud.md`, Auth; `16-decisions.md`).

`TABLE` names every route's rule by hand, never read from the app or from `can()`: a route missing here fails the
matrix, and a route looser than its row fails it too. `expect` says what each rule lets each principal do to each
kind of project: `pass`, or the refusal it gets (401 without a credential of the route's class, 403 with one of a class
the route refuses, 404 for a project the caller may not see). Until roles (M8) every signed-in account is a factory
admin: it reads and writes every project, internal ones included; an anonymous visitor reads a public one only.
"""

from enum import StrEnum

from route_matrix_client import Outcome, Who

PASS, UNAUTHORIZED, FORBIDDEN, NOT_FOUND = Outcome.PASS, Outcome.UNAUTHORIZED, Outcome.FORBIDDEN, Outcome.NOT_FOUND


class Kind(StrEnum):
    """The kind of project a request names: the public, the private or the internal one."""

    PUBLIC = "public"
    PRIVATE = "private"
    INTERNAL = "internal"


class Rule(StrEnum):
    OPEN = "open"  # anyone: health, version, the JWKS
    WEBHOOK = "webhook"  # a signed GitHub delivery only
    PRESIGNED = "presigned"  # the URL's signature only: sent unsigned, refused to all
    SIGN_IN = "sign_in"  # a sign-in's own credential only (its one-time code, a Supabase JWT): none sent, all refused
    RUNNER = "runner"  # a runner of any pool, or the factory
    POOL_RUNNER = "pool_runner"  # a runner of the run's pool, or the factory: "only its own pool's runs"
    POOL_WRITER = "pool_writer"  # a runner of the path's pool, or a person or the factory: a pool's pause
    SERVICE = "service"  # the factory only
    SIGNED_IN = "signed_in"  # a person or the factory: their own session
    ADMIN = "admin"  # a factory admin: any person until roles, and the factory
    STREAM = "stream"  # a person or the factory; anonymous on one public project's topic
    READ = "read"  # a project read, signed in
    WRITE = "write"  # a project write, signed in
    ANON_READ = "anon_read"  # a project read anyone makes on a public project


_SIGNED_IN = {Who.USER: PASS, Who.SERVICE: PASS, Who.RUNNER: FORBIDDEN, Who.RUNNER_OTHER: FORBIDDEN}
_RUNNERS = {Who.USER: FORBIDDEN, Who.SERVICE: PASS, Who.RUNNER: PASS, Who.RUNNER_OTHER: PASS}
_FIXED: dict[Rule, dict[Who, Outcome]] = {
    Rule.OPEN: dict.fromkeys(Who, PASS),
    Rule.WEBHOOK: {**dict.fromkeys(Who, UNAUTHORIZED), Who.WEBHOOK: PASS},
    Rule.PRESIGNED: dict.fromkeys(Who, UNAUTHORIZED),
    Rule.SIGN_IN: dict.fromkeys(Who, UNAUTHORIZED),
    Rule.RUNNER: _RUNNERS,
    Rule.POOL_RUNNER: {**_RUNNERS, Who.RUNNER_OTHER: FORBIDDEN},
    Rule.POOL_WRITER: {**_RUNNERS, Who.USER: PASS, Who.RUNNER_OTHER: FORBIDDEN},
    Rule.SERVICE: {**dict.fromkeys(Who, FORBIDDEN), Who.SERVICE: PASS},
    Rule.SIGNED_IN: _SIGNED_IN,
    Rule.ADMIN: _SIGNED_IN,
    Rule.STREAM: _SIGNED_IN,
    Rule.READ: _SIGNED_IN,
    Rule.WRITE: _SIGNED_IN,
    Rule.ANON_READ: _SIGNED_IN,
}
_ANONYMOUS_READS = {Rule.STREAM, Rule.ANON_READ}  # the only rules a request without a credential may pass


def expect(rule: Rule, who: Who, kind: Kind) -> Outcome:
    """Return what `who` gets from a route of `rule` about a project of `kind`."""
    if who in {Who.ANONYMOUS, Who.WEBHOOK} and rule not in {Rule.OPEN, Rule.WEBHOOK, Rule.PRESIGNED, Rule.SIGN_IN}:
        if rule not in _ANONYMOUS_READS:
            return UNAUTHORIZED  # a delivery's signature is no credential outside its route
        return PASS if kind is Kind.PUBLIC else NOT_FOUND
    return _FIXED[rule][who]


TABLE: dict[tuple[str, str], Rule] = {
    ("POST", "/api/v1/artifact-urls"): Rule.RUNNER,
    ("GET", "/api/v1/artifacts/{key:path}"): Rule.READ,
    ("HEAD", "/api/v1/artifacts/{key:path}"): Rule.POOL_RUNNER,
    ("PATCH", "/api/v1/artifacts/{key:path}"): Rule.POOL_RUNNER,
    ("PUT", "/api/v1/artifacts/{key:path}"): Rule.POOL_RUNNER,
    ("POST", "/api/v1/auth/local/codes"): Rule.SERVICE,
    ("POST", "/api/v1/auth/logout"): Rule.SIGNED_IN,
    ("GET", "/api/v1/auth/session"): Rule.SIGNED_IN,
    ("POST", "/api/v1/auth/session"): Rule.SIGN_IN,
    ("GET", "/api/v1/github/repositories"): Rule.ADMIN,
    ("POST", "/api/v1/github/webhook"): Rule.WEBHOOK,
    ("GET", "/api/v1/insights"): Rule.ADMIN,
    ("GET", "/api/v1/notifications"): Rule.ADMIN,
    ("POST", "/api/v1/notifications"): Rule.SERVICE,
    ("GET", "/api/v1/notifications/{notification_id}"): Rule.ADMIN,
    ("POST", "/api/v1/notifications/{notification_id}/read"): Rule.ADMIN,
    ("POST", "/api/v1/notifications/{notification_id}/resolve"): Rule.ADMIN,
    ("POST", "/api/v1/notifications/{notification_id}/unresolve"): Rule.ADMIN,
    ("GET", "/api/v1/pools"): Rule.ADMIN,
    ("DELETE", "/api/v1/pools/{pool}/pause"): Rule.ADMIN,
    ("PUT", "/api/v1/pools/{pool}/pause"): Rule.POOL_WRITER,
    ("POST", "/api/v1/pools/{pool}/tokens"): Rule.ADMIN,
    ("DELETE", "/api/v1/pools/{pool}/tokens/{token_id}"): Rule.ADMIN,
    ("GET", "/api/v1/presigned/{key:path}"): Rule.PRESIGNED,
    ("PUT", "/api/v1/presigned/{key:path}"): Rule.PRESIGNED,
    ("GET", "/api/v1/project-activity"): Rule.ADMIN,
    ("GET", "/api/v1/projects"): Rule.ADMIN,
    ("POST", "/api/v1/projects"): Rule.ADMIN,
    ("DELETE", "/api/v1/projects/{project}"): Rule.WRITE,
    ("GET", "/api/v1/projects/{project}"): Rule.ANON_READ,
    ("POST", "/api/v1/projects/{project}/abandon"): Rule.WRITE,
    ("POST", "/api/v1/projects/{project}/activate"): Rule.SERVICE,
    ("POST", "/api/v1/projects/{project}/drafts"): Rule.WRITE,
    ("POST", "/api/v1/projects/{project}/github/check"): Rule.WRITE,
    ("GET", "/api/v1/projects/{project}/insights"): Rule.ANON_READ,
    ("POST", "/api/v1/projects/{project}/labels/sync"): Rule.WRITE,
    ("GET", "/api/v1/projects/{project}/onboarding"): Rule.READ,
    ("POST", "/api/v1/projects/{project}/pause"): Rule.WRITE,
    ("POST", "/api/v1/projects/{project}/resume"): Rule.WRITE,
    ("GET", "/api/v1/projects/{project}/runs"): Rule.ANON_READ,
    ("GET", "/api/v1/projects/{project}/tasks"): Rule.ANON_READ,
    ("GET", "/api/v1/projects/{project}/tasks/{key:path}"): Rule.ANON_READ,
    ("PATCH", "/api/v1/projects/{project}/tasks/{key:path}/labels"): Rule.WRITE,
    ("POST", "/api/v1/projects/{project}/tasks/{key:path}/plan"): Rule.WRITE,
    ("POST", "/api/v1/projects/{project}/tasks/{key:path}/ready"): Rule.WRITE,
    ("POST", "/api/v1/projects/{project}/tasks/{key:path}/release"): Rule.WRITE,
    ("POST", "/api/v1/projects/{project}/tasks/{key:path}/sync"): Rule.WRITE,
    ("GET", "/api/v1/projects/{project}/tracker"): Rule.READ,
    ("PUT", "/api/v1/projects/{project}/visibility"): Rule.WRITE,
    ("GET", "/api/v1/projects/{project}/workflows"): Rule.ANON_READ,
    ("GET", "/api/v1/projects/{project}/workflows/{workflow_type}/insights"): Rule.ANON_READ,
    ("POST", "/api/v1/run-records"): Rule.SERVICE,
    ("GET", "/api/v1/runner/active-runs"): Rule.RUNNER,
    ("GET", "/api/v1/runner/github-identity"): Rule.RUNNER,
    ("PUT", "/api/v1/runner/heartbeat"): Rule.RUNNER,
    ("POST", "/api/v1/runner/notifications"): Rule.RUNNER,
    ("POST", "/api/v1/runner/notifications/resolve"): Rule.RUNNER,
    ("GET", "/api/v1/runner/projects"): Rule.RUNNER,
    ("POST", "/api/v1/runner/runs/{run_id}/github-token"): Rule.POOL_RUNNER,
    ("POST", "/api/v1/runner/temporal-token"): Rule.RUNNER,
    ("GET", "/api/v1/runs"): Rule.ADMIN,
    ("POST", "/api/v1/runs"): Rule.ADMIN,
    ("GET", "/api/v1/runs/{run_id}"): Rule.ANON_READ,
    ("PATCH", "/api/v1/runs/{run_id}"): Rule.SERVICE,
    ("GET", "/api/v1/runs/{run_id}/conversation"): Rule.ANON_READ,
    ("POST", "/api/v1/runs/{run_id}/gates/{gate_id}"): Rule.WRITE,
    ("POST", "/api/v1/runs/{run_id}/instructions"): Rule.WRITE,
    ("PUT", "/api/v1/runs/{run_id}/messages/{key}"): Rule.SERVICE,
    ("GET", "/api/v1/runs/{run_id}/outputs"): Rule.ANON_READ,
    ("PUT", "/api/v1/runs/{run_id}/outputs/{key}"): Rule.SERVICE,
    ("GET", "/api/v1/runs/{run_id}/session"): Rule.READ,
    ("POST", "/api/v1/runs/{run_id}/session/apply"): Rule.WRITE,
    ("POST", "/api/v1/runs/{run_id}/session/finish"): Rule.WRITE,
    ("POST", "/api/v1/runs/{run_id}/session/messages"): Rule.WRITE,
    ("PUT", "/api/v1/runs/{run_id}/session/output"): Rule.WRITE,
    ("POST", "/api/v1/runs/{run_id}/slot"): Rule.SERVICE,
    ("GET", "/api/v1/runs/{run_id}/stages/{stage_id}/attempts/{attempt}/output/{name}/stream"): Rule.ANON_READ,
    ("GET", "/api/v1/runs/{run_id}/status"): Rule.ANON_READ,
    ("POST", "/api/v1/runs/{run_id}/steps"): Rule.POOL_RUNNER,
    ("POST", "/api/v1/runs/{run_id}/stop"): Rule.WRITE,
    ("GET", "/api/v1/scheduler"): Rule.ADMIN,
    ("GET", "/api/v1/scheduler/active"): Rule.SERVICE,
    ("POST", "/api/v1/scheduler/off"): Rule.ADMIN,
    ("POST", "/api/v1/scheduler/on"): Rule.ADMIN,
    ("GET", "/api/v1/scheduler/preview"): Rule.ADMIN,
    ("POST", "/api/v1/scheduler/run-next"): Rule.ADMIN,
    ("GET", "/api/v1/search"): Rule.ADMIN,
    ("PATCH", "/api/v1/steps/{step_id}"): Rule.POOL_RUNNER,
    ("GET", "/api/v1/steps/{step_id}/output/{name}/stream"): Rule.READ,
    ("GET", "/api/v1/stream"): Rule.STREAM,
    ("POST", "/api/v1/stream/events"): Rule.SERVICE,
    ("POST", "/api/v1/tasks/{key:path}/close"): Rule.SERVICE,
    ("POST", "/api/v1/tasks/{key:path}/fire"): Rule.SERVICE,
    ("POST", "/api/v1/tasks/{key:path}/hydrate"): Rule.SERVICE,
    ("POST", "/api/v1/tasks/{key:path}/labels"): Rule.SERVICE,
    ("GET", "/api/v1/temporal/jwks"): Rule.OPEN,
    ("GET", "/api/v1/upgrade/runs"): Rule.SERVICE,
    ("PATCH", "/api/v1/upgrade/runs/{run_id}/restart"): Rule.SERVICE,
    ("POST", "/api/v1/upgrade/runs/{run_id}/restart"): Rule.SERVICE,
    ("GET", "/api/v1/version"): Rule.OPEN,
    ("GET", "/api/v1/versions"): Rule.ADMIN,
    ("GET", "/auth/local"): Rule.SIGN_IN,
    ("GET", "/health"): Rule.OPEN,
}
