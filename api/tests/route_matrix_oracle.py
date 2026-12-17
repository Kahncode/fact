"""
What each route allows each caller, written from the policies (`docs/spec/access.md`, Auth; `docs/spec/README.md`).

`TABLE` names every route's rule by hand, never read from the app or from `can()`: a route missing here fails the
matrix, and a route looser than its row fails it too. `expect` says what each rule lets each principal do to each
case of project (`ProjectCase`): `pass`, or the refusal it gets (401 without a credential of the route's class, 403 with one of a class
the route refuses or a role too low on a project it sees, 404 for a project the caller may not see). People: a
`viewer` reads, a `member` writes, an `admin` also does the admin actions, on the public and the private project (no
role counts on the internal one); a person with no role reads the public project only; a factory admin does anything
to any project, lists only the internal one (no role elsewhere) and alone passes the operator routes; an anonymous
visitor reads a public one.
"""

from enum import StrEnum

from route_matrix_client import PEOPLE, Outcome, Who

PASS, UNAUTHORIZED, FORBIDDEN, NOT_FOUND = Outcome.PASS, Outcome.UNAUTHORIZED, Outcome.FORBIDDEN, Outcome.NOT_FOUND


class ProjectCase(StrEnum):
    """The project a request names: the public, the private or the internal one."""

    PUBLIC = "public"
    PRIVATE = "private"
    INTERNAL = "internal"


class Rule(StrEnum):
    OPEN = "open"  # anyone: health, version, the JWKS
    WEBHOOK = "webhook"  # a signed GitHub delivery only
    PRESIGNED = "presigned"  # the URL's signature only: sent unsigned, refused to all
    SIGN_IN = "sign_in"  # a sign-in's own credential only (its one-time code, a Supabase JWT): none sent, all refused
    RUNNER = "runner"  # a runner of any pool, or the factory
    POOL_TOKEN = "pool_token"  # noqa: S105 - a rule, no secret: a runner of any pool, never the factory
    POOL_RUNNER = "pool_runner"  # a runner of the run's pool, or the factory: "only its own pool's runs"
    POOL_WRITER = "pool_writer"  # a runner of the path's pool, an admin of its project, a factory admin, the factory
    POOL_PERSON = "pool_person"  # as POOL_WRITER, people and the factory only: resuming a pool
    SERVICE = "service"  # the factory only
    RUN = "run"  # the factory, or a run token of a run of the project (none here): never a pool token
    GITHUB_JOB = "github_job"  # a GitHub runners job's OIDC token only: none sent, a credential of any other refused
    SIGNED_IN = "signed_in"  # a person or the factory: their own session
    LISTED = "listed"  # a person or the factory: a list the route narrows to the caller's own projects
    LISTED_WRITE = "listed_write"  # as LISTED, but a write to what it lists: a viewer of the item's project gets 403
    HOME_ADMIN = "home_admin"  # a person or the factory: registering, whose GitHub check is the route's
    ADMIN = "admin"  # a factory admin, and the factory
    STREAM = "stream"  # a person or the factory, a person's topic one of theirs or public; anonymous on a public one
    READ = "read"  # a project read, signed in
    WRITE = "write"  # a project write
    PROJECT_ADMIN = "project_admin"  # a project's admin action
    ANON_READ = "anon_read"  # a project read anyone makes on a public project


_PEOPLE = dict.fromkeys(PEOPLE, PASS)
_SIGNED_IN = {**_PEOPLE, Who.SERVICE: PASS, Who.RUNNER: FORBIDDEN, Who.RUNNER_OTHER: FORBIDDEN}
_RUNNERS = {**dict.fromkeys(PEOPLE, FORBIDDEN), Who.SERVICE: PASS, Who.RUNNER: PASS, Who.RUNNER_OTHER: PASS}
_OPERATOR = {**_SIGNED_IN, **dict.fromkeys(PEOPLE, FORBIDDEN), Who.FACTORY_ADMIN: PASS}
_FIXED: dict[Rule, dict[Who, Outcome]] = {
    Rule.OPEN: dict.fromkeys(Who, PASS),
    Rule.WEBHOOK: {**dict.fromkeys(Who, UNAUTHORIZED), Who.WEBHOOK: PASS},
    Rule.PRESIGNED: dict.fromkeys(Who, UNAUTHORIZED),
    Rule.SIGN_IN: dict.fromkeys(Who, UNAUTHORIZED),
    Rule.RUNNER: _RUNNERS,
    Rule.POOL_TOKEN: {**_RUNNERS, Who.SERVICE: FORBIDDEN},
    Rule.POOL_RUNNER: {**_RUNNERS, Who.RUNNER_OTHER: FORBIDDEN},
    Rule.SERVICE: {**dict.fromkeys(Who, FORBIDDEN), Who.SERVICE: PASS},
    Rule.RUN: {**dict.fromkeys(Who, FORBIDDEN), Who.SERVICE: PASS},
    Rule.GITHUB_JOB: dict.fromkeys(Who, FORBIDDEN),
    Rule.SIGNED_IN: _SIGNED_IN,
    Rule.LISTED: _SIGNED_IN,
    Rule.LISTED_WRITE: {**_SIGNED_IN, Who.VIEWER: FORBIDDEN},  # the item is the public project's
    Rule.HOME_ADMIN: _SIGNED_IN,
    Rule.ADMIN: _OPERATOR,
}
_ANONYMOUS_READS = {Rule.STREAM, Rule.ANON_READ}  # the only rules a request without a credential may pass
_POOL_RULES = {Rule.POOL_WRITER, Rule.POOL_PERSON}  # a pool's pause: people as for their project's admin action
_PROJECT_RULES = {Rule.STREAM, Rule.READ, Rule.ANON_READ, Rule.WRITE, Rule.PROJECT_ADMIN}
_ROLED = {Who.VIEWER: 1, Who.MEMBER: 2, Who.ADMIN: 3}  # each one's rank, on the public and the private project
_NEEDS = {Rule.STREAM: 1, Rule.READ: 1, Rule.ANON_READ: 1, Rule.WRITE: 2, Rule.PROJECT_ADMIN: 3}


def _project(rule: Rule, who: Who, case: ProjectCase) -> Outcome:
    """Return what a person, a runner or the factory gets from a project rule about a project of `case`."""
    if who in {Who.RUNNER, Who.RUNNER_OTHER}:
        return FORBIDDEN  # a pool token is not of a person's class
    if who in {Who.SERVICE, Who.FACTORY_ADMIN}:
        return FORBIDDEN if rule is Rule.STREAM and who is Who.FACTORY_ADMIN and case is ProjectCase.PRIVATE else PASS
    rank = _ROLED.get(who, 0) if case is not ProjectCase.INTERNAL else 0
    if rank == 0 and case is not ProjectCase.PUBLIC:
        return NOT_FOUND
    reads = max(rank, 1)  # a public project reads as a viewer's
    return PASS if reads >= _NEEDS[rule] else FORBIDDEN


def expect(rule: Rule, who: Who, case: ProjectCase) -> Outcome:
    """Return what `who` gets from a route of `rule` about a project of `case`."""
    if who in {Who.ANONYMOUS, Who.WEBHOOK} and rule not in {Rule.OPEN, Rule.WEBHOOK, Rule.PRESIGNED, Rule.SIGN_IN}:
        if rule not in _ANONYMOUS_READS:
            return UNAUTHORIZED  # a delivery's signature is no credential outside its route
        return PASS if case is ProjectCase.PUBLIC else NOT_FOUND
    if rule in _PROJECT_RULES:
        return _project(rule, who, case)
    if rule in _POOL_RULES:
        if who in {Who.RUNNER, Who.RUNNER_OTHER}:  # a pool token: of the path's pool, or of another
            return PASS if rule is Rule.POOL_WRITER and who is Who.RUNNER else FORBIDDEN
        return _project(Rule.PROJECT_ADMIN, who, case)
    return _FIXED[rule][who]


TABLE: dict[tuple[str, str], Rule] = {
    ("DELETE", "/api/v1/admin/halt"): Rule.ADMIN,
    ("GET", "/api/v1/admin/halt"): Rule.ADMIN,
    ("PUT", "/api/v1/admin/halt"): Rule.ADMIN,
    ("POST", "/api/v1/admin/runs/stop"): Rule.ADMIN,
    ("POST", "/api/v1/artifact-urls"): Rule.RUNNER,
    ("POST", "/api/v1/artifact-writes"): Rule.RUNNER,
    ("GET", "/api/v1/artifacts/{key:path}"): Rule.READ,
    ("HEAD", "/api/v1/artifacts/{key:path}"): Rule.POOL_RUNNER,
    ("PATCH", "/api/v1/artifacts/{key:path}"): Rule.POOL_RUNNER,
    ("PUT", "/api/v1/artifacts/{key:path}"): Rule.POOL_RUNNER,
    ("POST", "/api/v1/auth/local/codes"): Rule.SERVICE,
    ("POST", "/api/v1/auth/logout"): Rule.SIGNED_IN,
    ("GET", "/api/v1/auth/session"): Rule.SIGNED_IN,
    ("POST", "/api/v1/auth/session"): Rule.SIGN_IN,
    ("GET", "/api/v1/github/repositories"): Rule.HOME_ADMIN,
    ("GET", "/api/v1/github/repositories/{owner}/{name}/config"): Rule.HOME_ADMIN,
    ("POST", "/api/v1/github/webhook"): Rule.WEBHOOK,
    ("GET", "/api/v1/insights"): Rule.ADMIN,
    ("POST", "/api/v1/invitations"): Rule.ADMIN,
    ("GET", "/api/v1/chats"): Rule.LISTED,
    ("GET", "/api/v1/notifications"): Rule.LISTED,
    ("POST", "/api/v1/notifications"): Rule.RUN,
    ("GET", "/api/v1/notifications/{notification_id}"): Rule.LISTED,
    ("POST", "/api/v1/notifications/{notification_id}/read"): Rule.LISTED_WRITE,
    ("GET", "/api/v1/pools"): Rule.ADMIN,
    ("GET", "/api/v1/pools/{project}"): Rule.PROJECT_ADMIN,
    ("DELETE", "/api/v1/pools/{project}/{pool}/pause"): Rule.POOL_PERSON,
    ("PUT", "/api/v1/pools/{project}/{pool}/pause"): Rule.POOL_WRITER,
    ("POST", "/api/v1/pools/{project}/{pool}/tokens"): Rule.PROJECT_ADMIN,
    ("PATCH", "/api/v1/pools/{project}/{pool}/tokens/{token_id}"): Rule.PROJECT_ADMIN,
    ("DELETE", "/api/v1/pools/{project}/{pool}/tokens/{token_id}"): Rule.PROJECT_ADMIN,
    ("GET", "/api/v1/presigned/{key:path}"): Rule.PRESIGNED,
    ("PUT", "/api/v1/presigned/{key:path}"): Rule.PRESIGNED,
    ("GET", "/api/v1/project-activity"): Rule.LISTED,
    ("GET", "/api/v1/projects"): Rule.LISTED,
    ("POST", "/api/v1/projects"): Rule.HOME_ADMIN,
    ("DELETE", "/api/v1/projects/{project}"): Rule.PROJECT_ADMIN,
    ("GET", "/api/v1/projects/{project}"): Rule.ANON_READ,
    ("POST", "/api/v1/projects/{project}/abandon"): Rule.PROJECT_ADMIN,
    ("POST", "/api/v1/projects/{project}/activate"): Rule.SERVICE,
    ("POST", "/api/v1/projects/{project}/route-holds/release"): Rule.SERVICE,
    ("GET", "/api/v1/projects/{project}/open-tasks"): Rule.POOL_RUNNER,
    ("GET", "/api/v1/projects/{project}/started-tasks"): Rule.POOL_RUNNER,
    ("PUT", "/api/v1/projects/{project}/repositories"): Rule.SERVICE,
    ("POST", "/api/v1/projects/{project}/planning-sessions"): Rule.WRITE,
    ("GET", "/api/v1/projects/{project}/chats"): Rule.ANON_READ,
    ("GET", "/api/v1/projects/{project}/commands"): Rule.READ,
    ("GET", "/api/v1/projects/{project}/chat-choices"): Rule.READ,
    ("GET", "/api/v1/projects/{project}/edit"): Rule.ANON_READ,
    ("POST", "/api/v1/projects/{project}/edit"): Rule.PROJECT_ADMIN,
    ("POST", "/api/v1/projects/{project}/edit/discard"): Rule.PROJECT_ADMIN,
    ("POST", "/api/v1/projects/{project}/github/check"): Rule.PROJECT_ADMIN,
    ("GET", "/api/v1/projects/{project}/insights"): Rule.ANON_READ,
    ("POST", "/api/v1/projects/{project}/labels/sync"): Rule.PROJECT_ADMIN,
    ("GET", "/api/v1/projects/{project}/notifications"): Rule.ANON_READ,
    ("GET", "/api/v1/projects/{project}/notifications/{notification_id}"): Rule.ANON_READ,
    ("GET", "/api/v1/projects/{project}/onboarding"): Rule.READ,
    ("POST", "/api/v1/projects/{project}/onboarding/restart"): Rule.PROJECT_ADMIN,
    ("POST", "/api/v1/projects/{project}/budget/lift"): Rule.PROJECT_ADMIN,
    ("POST", "/api/v1/projects/{project}/pause"): Rule.PROJECT_ADMIN,
    ("GET", "/api/v1/projects/{project}/problems"): Rule.ANON_READ,
    ("GET", "/api/v1/projects/{project}/repository-setup"): Rule.PROJECT_ADMIN,
    ("GET", "/api/v1/projects/{project}/repository-confirmations"): Rule.PROJECT_ADMIN,
    ("POST", "/api/v1/projects/{project}/repositories/{owner}/{name}/confirm"): Rule.PROJECT_ADMIN,
    ("POST", "/api/v1/projects/{project}/resume"): Rule.PROJECT_ADMIN,
    ("GET", "/api/v1/projects/{project}/runs"): Rule.ANON_READ,
    ("GET", "/api/v1/projects/{project}/tasks"): Rule.ANON_READ,
    ("GET", "/api/v1/projects/{project}/tasks/{key:path}"): Rule.ANON_READ,
    ("PATCH", "/api/v1/projects/{project}/tasks/{key:path}/labels"): Rule.WRITE,
    ("POST", "/api/v1/projects/{project}/tasks/{key:path}/plan"): Rule.WRITE,
    ("POST", "/api/v1/projects/{project}/tasks/{key:path}/draft/discard"): Rule.WRITE,
    ("POST", "/api/v1/projects/{project}/tasks/{key:path}/ready"): Rule.WRITE,
    ("POST", "/api/v1/projects/{project}/tasks/{key:path}/planned"): Rule.WRITE,
    ("POST", "/api/v1/projects/{project}/tasks/{key:path}/release"): Rule.WRITE,
    ("POST", "/api/v1/projects/{project}/tasks/{key:path}/drop"): Rule.WRITE,
    ("POST", "/api/v1/projects/{project}/tasks/{key:path}/sync"): Rule.WRITE,
    ("POST", "/api/v1/projects/{project}/task-crawl"): Rule.PROJECT_ADMIN,
    ("GET", "/api/v1/projects/{project}/tracker"): Rule.READ,
    ("PUT", "/api/v1/projects/{project}/visibility"): Rule.PROJECT_ADMIN,
    ("GET", "/api/v1/projects/{project}/workflows"): Rule.ANON_READ,
    ("GET", "/api/v1/projects/{project}/workflows/{workflow_type}/insights"): Rule.ANON_READ,
    ("POST", "/api/v1/refusals/resolve"): Rule.SERVICE,
    ("POST", "/api/v1/run-records"): Rule.SERVICE,
    ("GET", "/api/v1/runner/active-runs"): Rule.POOL_TOKEN,
    ("POST", "/api/v1/runner/github-job/credentials"): Rule.GITHUB_JOB,
    ("GET", "/api/v1/runner/github-identity"): Rule.RUNNER,
    ("PUT", "/api/v1/runner/heartbeat"): Rule.POOL_TOKEN,
    ("POST", "/api/v1/runner/notifications"): Rule.POOL_TOKEN,
    ("POST", "/api/v1/runner/notifications/resolve"): Rule.POOL_TOKEN,
    ("DELETE", "/api/v1/runner/token"): Rule.POOL_TOKEN,
    ("DELETE", "/api/v1/runner/heartbeat"): Rule.POOL_TOKEN,
    ("GET", "/api/v1/runner/projects/{project}/secrets"): Rule.POOL_TOKEN,
    ("GET", "/api/v1/runner/projects"): Rule.POOL_TOKEN,
    ("PUT", "/api/v1/runner/projects/{project}/repositories"): Rule.POOL_TOKEN,
    ("POST", "/api/v1/runner/projects/{project}/base-token"): Rule.POOL_TOKEN,
    ("POST", "/api/v1/runner/projects/{project}/route-holds/release"): Rule.POOL_TOKEN,
    ("POST", "/api/v1/runner/refusals/resolve"): Rule.POOL_TOKEN,
    ("POST", "/api/v1/runner/runs/{run_id}/github-token"): Rule.POOL_RUNNER,
    ("POST", "/api/v1/runner/runs/{run_id}/github-job/cancel"): Rule.POOL_RUNNER,
    ("POST", "/api/v1/runner/runs/{run_id}/github-job/dispatch"): Rule.POOL_RUNNER,
    ("POST", "/api/v1/runner/runs/{run_id}/github-job/find"): Rule.POOL_RUNNER,
    ("GET", "/api/v1/runner/runs/{run_id}/status"): Rule.POOL_RUNNER,
    ("POST", "/api/v1/runner/runs/{run_id}/run-token"): Rule.POOL_RUNNER,
    ("POST", "/api/v1/runner/temporal-token"): Rule.POOL_TOKEN,
    ("GET", "/api/v1/runs"): Rule.LISTED,
    ("POST", "/api/v1/runs"): Rule.WRITE,
    ("GET", "/api/v1/runs/{run_id}"): Rule.ANON_READ,
    ("PATCH", "/api/v1/runs/{run_id}"): Rule.POOL_RUNNER,
    ("GET", "/api/v1/runs/{run_id}/conversation"): Rule.ANON_READ,
    ("POST", "/api/v1/runs/{run_id}/gates/{gate_id}"): Rule.WRITE,
    ("GET", "/api/v1/runs/{run_id}/gates/{gate_id}/chat"): Rule.ANON_READ,
    ("POST", "/api/v1/runs/{run_id}/gates/{gate_id}/chat"): Rule.WRITE,
    ("PUT", "/api/v1/runs/{run_id}/github-dispatch"): Rule.SERVICE,
    ("POST", "/api/v1/runs/{run_id}/instructions"): Rule.WRITE,
    ("PUT", "/api/v1/runs/{run_id}/messages/{key}"): Rule.POOL_RUNNER,
    ("GET", "/api/v1/runs/{run_id}/outputs"): Rule.ANON_READ,
    ("PUT", "/api/v1/runs/{run_id}/outputs/{key}"): Rule.POOL_RUNNER,
    ("GET", "/api/v1/runs/{run_id}/outputs/{key}"): Rule.ANON_READ,
    ("PUT", "/api/v1/runs/{run_id}/scores"): Rule.RUN,
    ("GET", "/api/v1/runs/{run_id}/scores"): Rule.ANON_READ,
    ("GET", "/api/v1/runner/runs/{run_id}/score-targets"): Rule.POOL_RUNNER,
    ("GET", "/api/v1/projects/{project}/scorers"): Rule.ANON_READ,
    ("POST", "/api/v1/projects/{project}/scorers/{name}/score"): Rule.WRITE,
    ("PUT", "/api/v1/runs/{run_id}/exposures/{experiment}"): Rule.POOL_RUNNER,
    ("GET", "/api/v1/runner/runs/{run_id}/experiment"): Rule.POOL_RUNNER,
    ("GET", "/api/v1/projects/{project}/experiments"): Rule.ANON_READ,
    ("GET", "/api/v1/projects/{project}/experiments/{name}"): Rule.ANON_READ,
    ("POST", "/api/v1/projects/{project}/experiments/{name}/analyze"): Rule.WRITE,
    ("POST", "/api/v1/projects/{project}/experiments/{name}/ship"): Rule.PROJECT_ADMIN,
    ("POST", "/api/v1/projects/{project}/experiments/{name}/stop"): Rule.PROJECT_ADMIN,
    ("GET", "/api/v1/projects/{project}/benchmarks"): Rule.ANON_READ,
    ("POST", "/api/v1/projects/{project}/benchmarks"): Rule.WRITE,
    ("GET", "/api/v1/projects/{project}/benchmarks/points"): Rule.ANON_READ,
    ("POST", "/api/v1/projects/{project}/benchmarks/run"): Rule.WRITE,
    ("POST", "/api/v1/projects/{project}/benchmarks/compare"): Rule.WRITE,
    ("GET", "/api/v1/projects/{project}/benchmarks/tasks/{key:path}"): Rule.ANON_READ,
    ("DELETE", "/api/v1/projects/{project}/benchmarks/tasks/{key:path}"): Rule.WRITE,
    ("GET", "/api/v1/projects/{project}/benchmarks/tasks/{key:path}/points"): Rule.ANON_READ,
    ("POST", "/api/v1/runs/{run_id}/chat/read"): Rule.WRITE,
    ("GET", "/api/v1/runs/{run_id}/chat/choices"): Rule.READ,
    ("GET", "/api/v1/runs/{run_id}/session"): Rule.ANON_READ,
    ("POST", "/api/v1/runs/{run_id}/session/apply"): Rule.WRITE,
    ("POST", "/api/v1/runs/{run_id}/session/commit"): Rule.WRITE,
    ("POST", "/api/v1/runs/{run_id}/session/finish"): Rule.WRITE,
    ("POST", "/api/v1/runs/{run_id}/session/pause"): Rule.WRITE,
    ("POST", "/api/v1/runs/{run_id}/session/messages"): Rule.WRITE,
    ("PUT", "/api/v1/runs/{run_id}/session/output"): Rule.WRITE,
    ("POST", "/api/v1/runs/{run_id}/session/cancel"): Rule.WRITE,
    ("POST", "/api/v1/runs/{run_id}/slot"): Rule.POOL_RUNNER,
    ("GET", "/api/v1/runs/{run_id}/pool-hold"): Rule.POOL_RUNNER,
    ("GET", "/api/v1/runs/{run_id}/stages/{stage_id}/attempts/{attempt}/output/{name}/stream"): Rule.ANON_READ,
    ("GET", "/api/v1/runs/{run_id}/status"): Rule.ANON_READ,
    ("POST", "/api/v1/runs/{run_id}/steps"): Rule.POOL_RUNNER,
    ("PUT", "/api/v1/runs/{run_id}/reported-commands"): Rule.POOL_RUNNER,
    ("POST", "/api/v1/runs/{run_id}/stop"): Rule.WRITE,
    ("GET", "/api/v1/scheduler"): Rule.ADMIN,
    ("GET", "/api/v1/scheduler/active"): Rule.SERVICE,
    ("POST", "/api/v1/scheduler/off"): Rule.ADMIN,
    ("POST", "/api/v1/scheduler/on"): Rule.ADMIN,
    ("GET", "/api/v1/scheduler/preview"): Rule.ADMIN,
    ("POST", "/api/v1/scheduler/run-next"): Rule.ADMIN,
    ("GET", "/api/v1/search"): Rule.LISTED,
    ("PATCH", "/api/v1/steps/{step_id}"): Rule.POOL_RUNNER,
    ("GET", "/api/v1/steps/{step_id}/output/{name}/stream"): Rule.READ,
    ("GET", "/api/v1/stream"): Rule.STREAM,
    ("POST", "/api/v1/stream/events"): Rule.SERVICE,
    ("POST", "/api/v1/tasks/{key:path}/close"): Rule.RUN,
    ("POST", "/api/v1/tasks/{key:path}/fire"): Rule.SERVICE,
    ("POST", "/api/v1/tasks/{key:path}/hydrate"): Rule.RUN,
    ("POST", "/api/v1/tasks/{key:path}/labels"): Rule.RUN,
    ("GET", "/api/v1/temporal/jwks"): Rule.OPEN,
    ("GET", "/api/v1/upgrade/runs"): Rule.SERVICE,
    ("PATCH", "/api/v1/upgrade/runs/{run_id}/restart"): Rule.SERVICE,
    ("POST", "/api/v1/upgrade/runs/{run_id}/restart"): Rule.SERVICE,
    ("GET", "/api/v1/version"): Rule.OPEN,
    ("GET", "/api/v1/versions"): Rule.ADMIN,
    ("GET", "/auth/local"): Rule.SIGN_IN,
    ("GET", "/health"): Rule.OPEN,
}
