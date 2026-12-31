"""
What each route allows each caller, written from the policies (`docs/spec/access.md`, Auth; `docs/spec/README.md`).

`route_matrix_table.TABLE` names every route's rule by hand, never read from the app or from `can()`: a route missing
there fails the matrix, and a route looser than its row fails it too. `expect` says what each rule lets each principal do to each
case of project (`ProjectCase`): `pass`, or the refusal it gets (401 without a credential of the route's class, 403 with one of a class
the route refuses or a role too low on a project it sees, 404 for a project the caller may not see). People: a
`viewer` reads, a `member` writes, an `admin` also does the admin actions, on the public and the private project (no
role counts on the internal one); a person with no role reads the public project only; a person's API token does what
they do, without Admin as one with no admin right, a Read token only reads, and none makes a token; a factory admin does anything
to any project, lists only the internal one (no role elsewhere) and alone passes the operator routes; an anonymous
visitor reads a public one.
"""

from enum import StrEnum

from route_matrix_client import PEOPLE, Outcome, Who
from route_matrix_seed import API_TOKENS

PASS, UNAUTHORIZED, FORBIDDEN, NOT_FOUND = Outcome.PASS, Outcome.UNAUTHORIZED, Outcome.FORBIDDEN, Outcome.NOT_FOUND


class ProjectCase(StrEnum):
    """The project a request names: the public, the private or the internal one."""

    PUBLIC = "public"
    PRIVATE = "private"
    INTERNAL = "internal"


class Rule(StrEnum):
    OPEN = "open"  # anyone: health, version, the JWKS, the docs for agents
    WEBHOOK = "webhook"  # a signed GitHub delivery only
    PRESIGNED = "presigned"  # the URL's signature only: sent unsigned, refused to all
    SIGN_IN = "sign_in"  # a sign-in's own credential only (its one-time code, a Supabase JWT): none sent, all refused
    RUNNER = "runner"  # a runner of any pool, or the factory
    POOL_TOKEN = "pool_token"  # noqa: S105 - a rule, no secret: a runner of any pool, never the factory
    PROJECT_POOL = "project_pool"  # as POOL_TOKEN, and of the path's project or its run's pool
    POOL_RUNNER = (
        "pool_runner"  # a runner of a pool of the run's project, or the factory: "every run of its own project"
    )
    POOL_WRITER = "pool_writer"  # a runner of the path's pool, an admin of its project, a factory admin, the factory
    POOL_PERSON = "pool_person"  # as POOL_WRITER, people and the factory only: resuming a pool
    SERVICE = "service"  # the factory only
    RUN = "run"  # the factory, or a run token of a run of the project (none here): never a pool token
    GITHUB_JOB = "github_job"  # a GitHub runners job's OIDC token only: none sent, a credential of any other refused
    DEPLOY_JOB = "deploy_job"  # fact's deploy job's OIDC token only: none sent, a credential of any other refused
    SIGNED_IN = "signed_in"  # a person or the factory: their own session
    LISTED = "listed"  # a person or the factory: a list the route narrows to the caller's own projects
    LISTED_WRITE = "listed_write"  # as LISTED, but a write to what it lists: a viewer of the item's project gets 403
    HOME_ADMIN = "home_admin"  # a person or the factory: registering, whose GitHub check is the route's
    ACCOUNT = "account"  # a person's own API tokens: their session only, never an API token or the factory
    ADMIN = "admin"  # a factory admin, and the factory
    STREAM = "stream"  # a person or the factory, a person's topic one of theirs or public; anonymous on a public one
    READ = "read"  # a project read, signed in
    WRITE = "write"  # a project write
    PROJECT_ADMIN = "project_admin"  # a project's admin action
    MAKES_TOKEN = "makes_token"  # noqa: S105 - a rule, no secret: as PROJECT_ADMIN, never an API token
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
    Rule.PROJECT_POOL: {**_RUNNERS, Who.SERVICE: FORBIDDEN, Who.RUNNER_OTHER: FORBIDDEN},
    Rule.POOL_RUNNER: {**_RUNNERS, Who.RUNNER_OTHER: FORBIDDEN},
    Rule.SERVICE: {**dict.fromkeys(Who, FORBIDDEN), Who.SERVICE: PASS},
    Rule.RUN: {**dict.fromkeys(Who, FORBIDDEN), Who.SERVICE: PASS},
    Rule.GITHUB_JOB: dict.fromkeys(Who, FORBIDDEN),
    Rule.DEPLOY_JOB: dict.fromkeys(Who, FORBIDDEN),
    Rule.SIGNED_IN: _SIGNED_IN,
    Rule.LISTED: _SIGNED_IN,
    Rule.LISTED_WRITE: {**_SIGNED_IN, Who.VIEWER: FORBIDDEN},  # the item is the public project's
    Rule.HOME_ADMIN: _SIGNED_IN,
    Rule.ADMIN: _OPERATOR,
    Rule.ACCOUNT: {**_SIGNED_IN, Who.SERVICE: FORBIDDEN},
}
_ANONYMOUS_READS = {Rule.STREAM, Rule.ANON_READ}  # the only rules a request without a credential may pass
_POOL_RULES = {Rule.POOL_WRITER, Rule.POOL_PERSON}  # a pool's pause: people as for their project's admin action
_PROJECT_RULES = {Rule.STREAM, Rule.READ, Rule.ANON_READ, Rule.WRITE, Rule.PROJECT_ADMIN}
_ROLED = {Who.VIEWER: 1, Who.MEMBER: 2, Who.ADMIN: 3}  # each one's rank, on the public and the private project
_NEEDS = {Rule.STREAM: 1, Rule.READ: 1, Rule.ANON_READ: 1, Rule.WRITE: 2, Rule.PROJECT_ADMIN: 3}
_READS = {"GET", "HEAD"}  # the only methods a Read token passes
# Who an API token acts as: its person, or without Admin the same person with no admin right
_ACTS_AS = {Who.ADMIN: Who.MEMBER, Who.FACTORY_ADMIN: Who.USER}
_NEVER_TOKENS = {Rule.ACCOUNT, Rule.MAKES_TOKEN}  # no token makes a token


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


def _token(rule: Rule, who: Who, case: ProjectCase, method: str) -> Outcome:
    """
    Return what a person's API token gets: what its person gets, without Admin as if they had no admin right.

    A Read token is refused every method but GET and HEAD on a route that reads a credential; no token makes a token,
    and registering a project takes Admin. A chat's is `_chat`'s.
    """
    name, write, admin = API_TOKENS[who]
    person = Who(name)
    acts_as = person if admin else _ACTS_AS.get(person, person)
    found = expect(rule, acts_as, case, method)
    if found is not UNAUTHORIZED and not write and method not in _READS:
        return FORBIDDEN
    if rule in _NEVER_TOKENS or (rule is Rule.HOME_ADMIN and not admin):
        return FORBIDDEN
    return found


_ASKABLE = {*_PROJECT_RULES, *_POOL_RULES}  # what a chat's token may write through


def chat_expects(rule: Rule, case: ProjectCase, method: str, *, never: bool, itself: bool) -> Outcome:
    """
    Return what a chat's token gets, its person an admin of the public and the private project, the chat's own.

    Reads and writes pass auth as theirs do, or ask first (428, which is no refusal of auth's), another project too;
    `never`: a write no chat makes, `itself`: none on the chat itself. The factory's controls are never a chat's.
    """
    found = expect(rule, Who.ADMIN, case, method)
    if rule in _NEVER_TOKENS or rule is Rule.HOME_ADMIN:
        return FORBIDDEN
    writes = method not in _READS and found is PASS and rule is not Rule.OPEN
    mine = case is ProjectCase.PRIVATE
    refused = rule not in _ASKABLE or (mine and (never or itself))
    return FORBIDDEN if writes and refused else found


def expect(rule: Rule, who: Who, case: ProjectCase, method: str) -> Outcome:
    """Return what `who` gets from a route of `rule` about a project of `case`, sent with `method`."""
    if who.value in API_TOKENS:
        return _token(rule, who, case, method)
    return _credential(Rule.PROJECT_ADMIN if rule is Rule.MAKES_TOKEN else rule, who, case)


def _credential(rule: Rule, who: Who, case: ProjectCase) -> Outcome:
    """Return what `who`, no API token, gets from a route of `rule` about a project of `case`."""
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
