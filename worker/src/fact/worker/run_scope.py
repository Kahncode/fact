"""
A project run's control activities on that run's credentials (`docs/spec/project-isolation.md`, Control and runners).

The control activities of a project's version never hold the GitHub App key nor send the service token. Each attempt
runs for one run, its *acting run* (`acting_run()`): `RunScopeInterceptor`, on every activity worker of the version,
takes the run id from the activity's input and the workflow id from Temporal, with the version's project. Then:

- every call to the factory API goes through `run_http`, whose `RunAuth` sends a run token of the acting run
  (`fact.api.auth.run_tokens`), valid for that run alone: `RunTokens` asks `POST /api/v1/runner/runs/{id}/run-token`
  for it with the process's own credential (the control worker's service token today, a runner's pool token once the
  activities move there), naming the project and the workflow, so a workflow that lies about its run id in an input
  gets nothing; a token is kept, by the whole acting run, until `REFRESH_MARGIN` before it expires, and asked again
  once refused (401);
- every GitHub call goes through `RunScopedGitHub`, a `GitHubAccess` whose tokens the API mints for the acting run
  (`ApiGitHub`, with the run token), narrowed to its project's repositories: `control` permissions, `merge` for the
  merge activities (`for_merge`), `rerun` for re-running Actions jobs (`for_rerun`); `ApiGitHub` keeps them by the
  acting run too (`scoped_github`), so a warm cache never hands one to a workflow the API would refuse.

A request outside an acting run raises `NoActingRunError`: never a fallback to the process's credential. A presigned
storage request is sent without them (`auth=None`). The caches are process-local and only save calls.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any

import httpx
from fact.core.github import AppInfo, ETagCache, Installation, InstallationToken, github_client, split_full_name
from fact.core.github.run_access import Access
from fact.core.http_retry import WORKER_POLICY, AsyncRetryTransport
from fact.core.request_ids import forward_request_id
from fact.worker.run_github import GITHUB_API_URL, ApiGitHub
from temporalio import activity
from temporalio.exceptions import ApplicationError
from temporalio.worker import ActivityInboundInterceptor, ExecuteActivityInput, Interceptor

API_PREFIX = "/api/v1"
REFRESH_MARGIN = timedelta(minutes=10)  # run tokens last 6 hours
REFUSED = frozenset({HTTPStatus.FORBIDDEN, HTTPStatus.CONFLICT, HTTPStatus.NOT_FOUND})  # never granted on a retry
BOT_SUFFIX = "[bot]"


@dataclass(frozen=True)
class ActingRun:
    """The run an activity attempt runs for: its id, its workflow's id and the project of the version serving it."""

    run_id: str
    workflow_id: str
    project: str


class NoActingRunError(RuntimeError):
    """A run-scoped credential asked for outside an activity of a run."""


_acting: ContextVar[ActingRun | None] = ContextVar("fact_acting_run", default=None)


def acting_run() -> ActingRun:
    """Return the run the running activity acts for; `NoActingRunError` outside one."""
    found = _acting.get()
    if found is None:
        msg = "no acting run: a run-scoped credential is only for an activity of a run"
        raise NoActingRunError(msg)
    return found


@contextmanager
def acting(run: ActingRun | None) -> Iterator[None]:
    """Act for `run` within the block (the interceptor's, and tests')."""
    token = _acting.set(run)
    try:
        yield
    finally:
        _acting.reset(token)


class _Inbound(ActivityInboundInterceptor):
    def __init__(self, next: ActivityInboundInterceptor, project: str) -> None:  # noqa: A002 - Temporal's name
        super().__init__(next)
        self._project = project

    async def execute_activity(self, input: ExecuteActivityInput) -> Any:  # noqa: A002, ANN401 - Temporal's signature
        run_id = getattr(input.args[0], "run_id", None) if input.args else None
        run = ActingRun(run_id, activity.info().workflow_id or "", self._project) if run_id else None
        with acting(run):
            return await super().execute_activity(input)


class RunScopeInterceptor(Interceptor):
    """Make each activity's run, from its input, its acting run (`acting_run()`), with the version's project."""

    def __init__(self, project: str) -> None:
        self._project = project

    def intercept_activity(self, next: ActivityInboundInterceptor) -> ActivityInboundInterceptor:  # noqa: A002
        return _Inbound(next, self._project)


@dataclass
class RunTokens:
    """Run tokens per run, asked of the API with the process's credential (`http`) and kept while fresh."""

    http: httpx.AsyncClient
    api_url: str
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    _kept: dict[ActingRun, tuple[str, datetime]] = field(default_factory=dict, repr=False)

    async def token(self, run: ActingRun) -> str:
        """
        Return a run token of `run`; a refusal that never passes raises a non-retryable `ApplicationError`.

        Kept by the whole acting run, never its id alone: a workflow, of another project or not, that names another
        run's id in an input asks the API, which refuses it, instead of getting the token that run's own got.
        """
        now = self.clock()
        kept = self._kept.get(run)
        if kept is not None and kept[1] - REFRESH_MARGIN > now:
            return kept[0]
        url = f"{self.api_url.rstrip('/')}{API_PREFIX}/runner/runs/{run.run_id}/run-token"
        response = await self.http.post(url, json={"project": run.project, "workflow_id": run.workflow_id})
        if response.status_code in REFUSED:
            msg = f"the API refused a run token for run {run.run_id} ({response.status_code}): {response.text}"
            raise ApplicationError(msg, type="RunTokenRefused", non_retryable=True)
        response.raise_for_status()
        answer = response.json()
        self._kept = {k: v for k, v in self._kept.items() if v[1] > now}  # ended runs' go
        self._kept[run] = (answer["token"], datetime.fromisoformat(answer["expires_at"]))
        return answer["token"]

    def forget(self, run: ActingRun) -> None:
        self._kept.pop(run, None)


class RunAuth(httpx.Auth):
    """Send the acting run's run token; ask for a new one once the API refuses it (401)."""

    def __init__(self, tokens: RunTokens) -> None:
        self._tokens = tokens

    async def async_auth_flow(self, request: httpx.Request):  # noqa: ANN201 - httpx's generator
        run = acting_run()
        request.headers["Authorization"] = f"Bearer {await self._tokens.token(run)}"
        response = yield request
        if response.status_code == HTTPStatus.UNAUTHORIZED:
            self._tokens.forget(run)
            request.headers["Authorization"] = f"Bearer {await self._tokens.token(run)}"
            yield request

    def sync_auth_flow(self, request: httpx.Request):  # noqa: ANN201 - httpx's generator
        msg = "run-scoped credentials are async only"
        raise NotImplementedError(msg)
        yield request  # pragma: no cover - a generator


def scoped_github(http: httpx.AsyncClient, api_url: str, github_api_url: str = GITHUB_API_URL) -> ApiGitHub:
    """Return the `ApiGitHub` of a project's control activities on `run_http`: its tokens kept by the acting run."""
    return ApiGitHub(http, api_url, github_api_url=github_api_url, cache_scope=acting_run)


def run_http(
    tokens: RunTokens, timeout_s: float, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    """Return the API client of a project's control activities: the acting run's token, retried as `api_http` is."""
    transport = transport or AsyncRetryTransport(WORKER_POLICY)
    return httpx.AsyncClient(
        timeout=timeout_s,
        auth=RunAuth(tokens),
        transport=transport,
        event_hooks={"request": [forward_request_id(tokens.api_url)]},
    )


@dataclass(frozen=True)
class RunScopedGitHub:
    """`GitHubAccess` for the acting run: tokens the API mints for it, narrowed to its project's repositories."""

    github: ApiGitHub  # with `run_http`: the acting run's token asks
    access: Access = "control"
    api_url: str = GITHUB_API_URL
    transport: httpx.AsyncBaseTransport | None = None

    async def installation_token(self, full_name: str) -> InstallationToken:
        value, expires_at = await self.github.grant(acting_run().run_id, [full_name], self.access)
        return InstallationToken(value, expires_at, Installation(0, split_full_name(full_name)[0]))

    def api_client(self, token: str | None, etags: ETagCache | None = None) -> httpx.AsyncClient:
        transport = etags.wrap(self.transport) if etags else self.transport
        return github_client(token, api_url=self.api_url, transport=transport)

    async def app_info(self) -> AppInfo:
        """Return the App's slug, from its bot user's name (`<slug>[bot]`): its id is not known here (0)."""
        name, _email = await self.github.identity()
        slug = name.removesuffix(BOT_SUFFIX)
        return AppInfo(id=0, slug=slug, name=slug)


def for_merge[G](github: G) -> G:
    """Return `github` for a merge: a run's with `merge` permissions; the App's as it is."""
    return replace(github, access="merge") if isinstance(github, RunScopedGitHub) else github


def for_rerun[G](github: G) -> G:
    """Return `github` to re-run Actions jobs: a run's with `rerun` permissions (`actions: write`); the App's as it is."""
    return replace(github, access="rerun") if isinstance(github, RunScopedGitHub) else github
