"""
A project run's GitHub runners job, dispatched by the API for its runner (`fact.api.routers.runner_github_jobs`).

The project's control activities run on its runner, which holds no App key: they find, dispatch and cancel the run's
job through these routes with the run's own token, and the API records the dispatch the job's OIDC exchange trusts.

Project `fact` of the test settings names `Kahncode/fact` as its one repository; its pools are given a `github` one.
"""

import json
from datetime import UTC, datetime
from http import HTTPStatus

import httpx
import pytest
from fact.api.pools import project_config
from fact.api.routers import runner_github_jobs
from fact.core.github import Installation, InstallationToken
from fact.core.github import app as github_app
from fact.core.github.client import error_for
from fact.core.pools import RunnerPoolSettings
from fact.core.runner_models import GitHubDispatch
from fact.core.settings_sections import ProjectRef
from fastapi import FastAPI
from httpx import AsyncClient
from project_homes import home_contents
from runner_github_env import REPO
from sqlalchemy import select
from test_run_scoped_routes import _run, _run_token

ACTIONS_RUN = 9001
WORKFLOW = f"/repos/{REPO}/actions/workflows/fact-runner.yaml"
FACTORY, HOME = "f" * 40, "a" * 40


class FakeGitHub:
    """The App on the home's Actions: a dispatch creates the run named after the fact run."""

    def __init__(self) -> None:
        self.dispatches: list[dict] = []
        self.runs: list[dict] = []
        self.cancelled: list[str] = []
        self.failing: str | None = None  # the ending of the path of the call that fails
        self.failure: int | None = None  # the status it answers; None: it times out

    def handle(self, request: httpx.Request) -> httpx.Response:
        if (served := home_contents(request)) is not None:
            return served
        path = request.url.path
        if self.failing is not None and path.endswith(self.failing):
            if self.failure is None:
                msg = ""
                raise httpx.ReadTimeout(msg, request=request)
            response = httpx.Response(self.failure, request=request, json={"message": "Server says no"})
            raise error_for(response)  # as the App's client does
        if path == f"{WORKFLOW}/dispatches":
            body = json.loads(request.content)
            self.dispatches.append(body)
            self.runs.append({"id": ACTIONS_RUN, "display_title": f"fact run {body['inputs']['run_id']}"})
            return httpx.Response(204)
        if path == f"{WORKFLOW}/runs":
            return httpx.Response(200, json={"workflow_runs": self.runs})
        if path.endswith("/cancel"):
            self.cancelled.append(path.split("/")[-2])
            return httpx.Response(202, json={})
        return httpx.Response(404, json={"message": "Not Found"})


class FakeApp:
    def __init__(self, github: FakeGitHub) -> None:
        self.github = github

    async def installation_token(self, full_name: str) -> InstallationToken:
        assert full_name == REPO
        if self.github.failing == "token":
            msg = ""
            raise httpx.ReadTimeout(msg)
        return InstallationToken("ghs_fake", datetime(2099, 1, 1, tzinfo=UTC), Installation(7, "Kahncode"))

    def api_client(self, token: str) -> httpx.AsyncClient:
        del token
        return httpx.AsyncClient(base_url="https://gh.test", transport=httpx.MockTransport(self.github.handle))


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    fake = FakeGitHub()
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: FakeApp(fake))

    async def pools(*_args: object) -> list[RunnerPoolSettings]:
        return [RunnerPoolSettings(name="actions", type="github", max_concurrent_runs=1)]

    monkeypatch.setattr(runner_github_jobs, "run_pools", pools)
    return fake


def _url(run_id: str, action: str) -> str:
    return f"/api/v1/runner/runs/{run_id}/github-job/{action}"


async def test_a_projects_run_dispatches_finds_records_and_cancels_its_job_with_its_own_token(
    app: FastAPI, client: AsyncClient, github: FakeGitHub
) -> None:
    run_id = await _run(client, "wf-a")
    token = await _run_token(client, run_id, "wf-a")
    job = {"repository": REPO, "workflow": "fact-runner.yaml"}

    before = await client.post(_url(run_id, "find"), json=job, headers=token)
    dispatch = {**job, "ref": "main", "factory_sha": FACTORY, "home_sha": HOME}
    dispatched = await client.post(_url(run_id, "dispatch"), json=dispatch, headers=token)
    found = await client.post(_url(run_id, "find"), json=job, headers=token)
    cancel = await client.post(_url(run_id, "cancel"), json={"repository": REPO, "actions_run_id": 9001}, headers=token)

    assert before.json() == {"actions_run_id": None}
    assert dispatched.status_code == HTTPStatus.NO_CONTENT, dispatched.text
    assert github.dispatches == [
        {"ref": "main", "inputs": {"run_id": run_id, "factory_sha": FACTORY, "home_sha": HOME}}
    ]
    assert found.json() == {"actions_run_id": ACTIONS_RUN}
    async with app.state.sessions() as session:
        recorded = await session.scalar(select(GitHubDispatch).where(GitHubDispatch.run_id == run_id))
    assert recorded is not None
    assert (recorded.repository, recorded.actions_run_id) == (
        REPO,
        str(ACTIONS_RUN),
    )  # what the job's OIDC exchange checks
    assert cancel.json() == {"cancelled": True}
    assert github.cancelled == [str(ACTIONS_RUN)]


async def test_another_runs_job_another_workflow_or_repository_and_an_ended_runs_dispatch_are_refused(
    client: AsyncClient, github: FakeGitHub
) -> None:
    run_id, other = await _run(client, "wf-a"), await _run(client, "wf-b")
    token = await _run_token(client, run_id, "wf-a")
    job = {"repository": REPO, "workflow": "fact-runner.yaml"}
    dispatch = {**job, "ref": "main", "factory_sha": FACTORY, "home_sha": HOME}

    another_run = await client.post(_url(other, "dispatch"), json=dispatch, headers=token)
    another_workflow = await client.post(
        _url(run_id, "dispatch"), json={**dispatch, "workflow": "ci.yaml"}, headers=token
    )
    elsewhere = await client.post(_url(run_id, "find"), json={**job, "repository": "Kahncode/elsewhere"}, headers=token)
    unrecorded = await client.post(
        _url(run_id, "cancel"), json={"repository": REPO, "actions_run_id": 1}, headers=token
    )
    ended = {"status": "finished", "outcome": "succeeded", "ended_at": datetime.now(UTC).isoformat()}
    await client.patch(f"/api/v1/runs/{run_id}", json=ended)
    after_end = await client.post(_url(run_id, "dispatch"), json=dispatch, headers=token)

    assert (another_run.status_code, elsewhere.status_code) == (HTTPStatus.FORBIDDEN,) * 2
    assert another_workflow.status_code == HTTPStatus.UNPROCESSABLE_ENTITY  # only its project's runner workflow
    assert (unrecorded.status_code, after_end.status_code) == (HTTPStatus.CONFLICT,) * 2
    assert github.dispatches == github.cancelled == []


@pytest.mark.parametrize(
    ("failing", "failure", "status", "reason"),
    [
        ("/dispatches", None, HTTPStatus.INTERNAL_SERVER_ERROR, "ReadTimeout"),  # GitHub may have taken it
        ("/dispatches", 502, HTTPStatus.INTERNAL_SERVER_ERROR, "Server says no"),
        ("/dispatches", 422, HTTPStatus.BAD_GATEWAY, "Server says no"),  # refused: nothing was dispatched
        ("token", None, HTTPStatus.BAD_GATEWAY, "ReadTimeout"),  # before the dispatch
    ],
)
async def test_only_a_dispatch_of_unknown_outcome_is_a_500(  # noqa: PLR0913, PLR0917 - its fixtures and parameters
    app: FastAPI,
    client: AsyncClient,
    github: FakeGitHub,
    failing: str,
    failure: int | None,
    status: HTTPStatus,
    reason: str,
) -> None:
    run_id = await _run(client, "wf-a")
    token = await _run_token(client, run_id, "wf-a")
    await project_config(app.state.settings, ProjectRef(name="fact", home=REPO))  # kept: the job's call alone fails
    github.failing, github.failure = failing, failure
    body = {"repository": REPO, "workflow": "fact-runner.yaml", "ref": "main", "factory_sha": FACTORY, "home_sha": HOME}

    answer = await client.post(_url(run_id, "dispatch"), json=body, headers=token)

    assert answer.status_code == status, answer.text
    assert reason in answer.json()["detail"]


@pytest.mark.parametrize(("action", "failing"), [("find", "/runs"), ("cancel", "/cancel")])
async def test_finding_or_cancelling_a_job_when_github_times_out_is_a_502_that_says_why(
    client: AsyncClient, github: FakeGitHub, action: str, failing: str
) -> None:
    run_id = await _run(client, "wf-a")
    token = await _run_token(client, run_id, "wf-a")
    job = {"repository": REPO, "workflow": "fact-runner.yaml"}
    dispatch = {**job, "ref": "main", "factory_sha": FACTORY, "home_sha": HOME}
    await client.post(_url(run_id, "dispatch"), json=dispatch, headers=token)
    await client.post(_url(run_id, "find"), json=job, headers=token)  # records the job that cancel takes
    github.failing = failing
    body = job if action == "find" else {"repository": REPO, "actions_run_id": ACTIONS_RUN}

    answer = await client.post(_url(run_id, action), json=body, headers=token)

    assert answer.status_code == HTTPStatus.BAD_GATEWAY, answer.text
    assert answer.json()["detail"].endswith("job on GitHub: ReadTimeout")
