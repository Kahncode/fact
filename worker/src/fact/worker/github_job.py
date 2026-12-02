"""
A GitHub runners job's credentials and its run's end (`docs/spec/09-runners-and-harnesses.md`, GitHub runners).

The job (`github_job_role.py`) asks GitHub for its OIDC token with fact's audience (`github_runners.audience`),
through the variables a job with `id-token: write` gets (`ACTIONS_ID_TOKEN_REQUEST_URL` and `..._TOKEN`), and
exchanges it at `POST /api/v1/runner/github-job/credentials` for its run's credentials (`JobCredentials`): a Temporal
JWT, the harness credentials, a run token (the Bearer of every other call it makes) and the run's project. Nothing
comes from Actions secrets. `JobJwts` exchanges a fresh OIDC token each time the Temporal JWT is due
(`temporal_jwt.keep_fresh`). `RunWatch` reads the run's status (`GET /api/v1/runner/runs/{id}/status`) every
`WATCH_S` until it has ended: `finished`, or the run token refused (401, 403) or the run gone (404), which only an
ended run's token gets. Never log a token: the job's log is public.
"""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from http import HTTPStatus

import httpx
from fact.core.enums import RunStatus
from fact.core.logging import get_logger
from fact.worker.temporal_jwt import IssuedJwt

log = get_logger(__name__)

API_PREFIX = "/api/v1"
CREDENTIALS_PATH = "/runner/github-job/credentials"
OIDC_URL_VAR = "ACTIONS_ID_TOKEN_REQUEST_URL"
OIDC_TOKEN_VAR = "ACTIONS_ID_TOKEN_REQUEST_TOKEN"  # noqa: S105 - the variable's name
WATCH_S = 30.0
# what only an ended run's token gets: refused (its run finished, or its 6 h life over), or the run gone
ENDED = frozenset({HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND})


class JobError(RuntimeError):
    """The job cannot get its credentials: no OIDC variables, or the API refused the job. Never holds a token."""


@dataclass(frozen=True)
class JobCredentials:
    """What the job runs its run with; repr names the run alone."""

    run_id: str
    project: str
    temporal: IssuedJwt
    harness: Mapping[str, str] = field(repr=False)
    session: str = field(repr=False)  # the run token
    session_expires_at: datetime | None = None


async def oidc_token(http: httpx.AsyncClient, audience: str, env: Mapping[str, str]) -> str:
    """Return the job's GitHub OIDC token for `audience`; `JobError` without `id-token: write`."""
    url, bearer = env.get(OIDC_URL_VAR), env.get(OIDC_TOKEN_VAR)
    if not url or not bearer:
        msg = f"no {OIDC_URL_VAR}: the job needs `permissions: id-token: write`"
        raise JobError(msg)
    request_url = httpx.URL(url).copy_merge_params({"audience": audience})
    response = await http.get(request_url, headers={"Authorization": f"Bearer {bearer}"})
    response.raise_for_status()
    return str(response.json()["value"])


def _credentials(answer: Mapping[str, object]) -> JobCredentials:
    temporal, session = answer["temporal"], answer["session"]
    assert isinstance(temporal, dict)  # noqa: S101 - the API's schema
    assert isinstance(session, dict)  # noqa: S101
    harness = answer.get("harness") or {}
    assert isinstance(harness, dict)  # noqa: S101
    return JobCredentials(
        run_id=str(answer["run_id"]),
        project=str(answer["project"]),
        temporal=IssuedJwt(str(temporal["token"]), datetime.fromisoformat(str(temporal["expires_at"]))),
        harness={str(k): str(v) for k, v in harness.items()},
        session=str(session["token"]),
        session_expires_at=datetime.fromisoformat(str(session["expires_at"])),
    )


@dataclass
class JobJwts:
    """Exchanges the job's OIDC token for its run's credentials; `issue` is a fresh Temporal JWT (`JwtSource`)."""

    http: httpx.AsyncClient  # no credential of its own: each call carries the token it sends
    api_url: str
    audience: str
    env: Mapping[str, str]

    async def exchange(self) -> JobCredentials:
        """Return the run's credentials; `JobError` when the API refuses the job, `httpx.HTTPError` on a failure."""
        token = await oidc_token(self.http, self.audience, self.env)
        url = self.api_url.rstrip("/") + API_PREFIX + CREDENTIALS_PATH
        response = await self.http.post(url, headers={"Authorization": f"Bearer {token}"})
        if response.status_code in {HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN}:
            msg = f"the API refused the job's credentials ({response.status_code}): {_detail(response)}"
            raise JobError(msg)
        response.raise_for_status()
        return _credentials(response.json())

    async def issue(self) -> IssuedJwt:
        try:
            return (await self.exchange()).temporal
        except JobError as exc:  # the run ended meanwhile: `RunWatch` ends the job
            raise httpx.HTTPError(str(exc)) from exc


def _detail(response: httpx.Response) -> str:
    try:
        return str(response.json().get("detail", ""))
    except ValueError:
        return ""


@dataclass
class RunWatch:
    """Waits for the run's end, with the run token (`http`'s)."""

    http: httpx.AsyncClient
    api_url: str
    run_id: str
    interval_s: float = WATCH_S
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep

    async def ended(self) -> str:
        """Return once the run has ended, saying how: `finished`, or the status code its token got."""
        url = f"{self.api_url.rstrip('/')}{API_PREFIX}/runner/runs/{self.run_id}/status"
        while True:
            try:
                response = await self.http.get(url)
            except httpx.HTTPError as exc:  # the API restarting: the run goes on
                log.warning("run_watch_failed", run_id=self.run_id, error=str(exc) or type(exc).__name__)
            else:
                if response.status_code in ENDED:
                    return str(response.status_code)
                if response.is_success and response.json().get("status") == RunStatus.FINISHED:
                    return RunStatus.FINISHED.value
            await self.sleep(self.interval_s)
