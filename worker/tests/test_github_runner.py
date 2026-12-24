"""
A `github` pool's job from the control zone: dispatched once, recorded, cancelled, against a fake GitHub API.

Through the App (the control worker, for the factory project) or through the API's `github-job` routes with the run's
own token (a project's runner, which holds no App key).
"""

import dataclasses
import json
from datetime import timedelta

import httpx
import pytest
from change_set_github import private_key
from fact.core.github import GitHubApp
from fact.core.github_runner_inputs import CancelGitHubRunnerInput, DispatchGitHubRunnerInput
from fact.worker.activities.github_runner import DISPATCHED, ApiGitHubJobs, AppGitHubJobs, GitHubRunnerActivities
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

HOME = "acme/widget"
RUN = "r1"
TOKEN = "ghs_secret"  # noqa: S105 - the fake installation token
FIRST_RUN = 9001  # the Actions run of the first dispatch
FACTORY = "f" * 40
HOME_SHA = "a" * 40
SPEC = DispatchGitHubRunnerInput(run_id=RUN, repository=HOME, ref="main", workflow="fact-runner.yaml")
WORKFLOW = f"/repos/{HOME}/actions/workflows/fact-runner.yaml"


class FakeGitHub:
    """The home's Actions: each dispatch creates a run, listed once `lag` more lists have passed."""

    def __init__(self, lag: int = 0) -> None:
        self.lag = lag
        self.dispatches: list[bytes] = []
        self.runs: list[dict] = []
        self.cancelled: list[str] = []
        self.completed = False

    def handle(self, request: httpx.Request) -> httpx.Response:  # noqa: PLR0911 - one answer per route
        path = request.url.path
        if path == f"/repos/{HOME}/installation":
            return httpx.Response(200, json={"id": 1, "account": {"login": "acme"}})
        if path == "/app/installations/1/access_tokens":
            return httpx.Response(201, json={"token": TOKEN, "expires_at": "2099-01-01T00:00:00Z"})
        if path == f"{WORKFLOW}/dispatches":
            self.dispatches.append(request.content)
            self.runs.append({"id": 9000 + len(self.dispatches), "display_title": f"fact run {RUN}"})
            return httpx.Response(204)
        if path == f"{WORKFLOW}/runs":
            if self.lag:
                self.lag -= 1
                return httpx.Response(200, json={"workflow_runs": []})
            other = {"id": 1, "display_title": "fact run r0"}
            return httpx.Response(200, json={"workflow_runs": [other, *self.runs]})
        if path.startswith(f"/repos/{HOME}/actions/runs/") and path.endswith("/cancel"):
            self.cancelled.append(path.split("/")[-2])
            return httpx.Response(409 if self.completed else 202, json={})
        return httpx.Response(404, json={"message": "Not Found"})


class FakeApi:
    def __init__(self) -> None:
        self.recorded: list[tuple[str, dict]] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.recorded.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={})


async def _factory() -> str:
    return FACTORY


@pytest.fixture
def api() -> FakeApi:
    return FakeApi()


def _activities(github: FakeGitHub, api: FakeApi, window: timedelta = timedelta(seconds=5)) -> GitHubRunnerActivities:
    app = GitHubApp(1, private_key(), api_url="https://gh.test", transport=httpx.MockTransport(github.handle))
    http = httpx.AsyncClient(transport=httpx.MockTransport(api.handle))
    jobs = AppGitHubJobs(app, "http://api", http)
    return GitHubRunnerActivities(jobs, HOME_SHA, _factory, interval=timedelta(0), window=window)


async def test_the_job_is_dispatched_once_with_three_public_inputs_and_recorded(api: FakeApi) -> None:
    github = FakeGitHub(lag=2)  # GitHub lists the new run a moment after the dispatch

    found = await ActivityEnvironment().run(_activities(github, api).dispatch_github_runner, SPEC)

    assert found == FIRST_RUN
    [body] = github.dispatches
    assert json.loads(body) == {"ref": "main", "inputs": {"run_id": RUN, "factory_sha": FACTORY, "home_sha": HOME_SHA}}
    assert TOKEN.encode() not in body  # no secret is ever an input: the inputs are public on a public repository
    assert api.recorded == [(f"/api/v1/runs/{RUN}/github-dispatch", {"repository": HOME, "actions_run_id": FIRST_RUN})]


async def test_a_retried_dispatch_finds_the_job_an_earlier_attempt_dispatched(api: FakeApi) -> None:
    github = FakeGitHub()
    activities = _activities(github, api)
    await ActivityEnvironment().run(activities.dispatch_github_runner, SPEC)
    retry = ActivityEnvironment()
    retry.info = dataclasses.replace(retry.info, attempt=2)

    found = await retry.run(activities.dispatch_github_runner, SPEC)

    assert (found, len(github.dispatches)) == (FIRST_RUN, 1)
    assert [body for _, body in api.recorded] == [{"repository": HOME, "actions_run_id": FIRST_RUN}] * 2


async def test_a_run_back_on_the_pool_dispatches_a_new_job_and_never_takes_the_one_it_left(api: FakeApi) -> None:
    github = FakeGitHub()
    activities = _activities(github, api)
    left = await ActivityEnvironment().run(activities.dispatch_github_runner, SPEC)

    back = SPEC.model_copy(update={"after": left})  # the job it left is still listed, under the same name
    found = await ActivityEnvironment().run(activities.dispatch_github_runner, back)

    assert (found, len(github.dispatches)) == (FIRST_RUN + 1, 2)


@pytest.mark.parametrize("listed", [True, False])
async def test_a_dispatch_not_yet_listed_is_never_dispatched_again_on_retry(api: FakeApi, *, listed: bool) -> None:
    github = FakeGitHub(lag=2 if listed else 10)  # no window: attempt 1 looks before and after it dispatches
    activities = _activities(github, api, window=timedelta(0))
    first = ActivityEnvironment()
    beats: list[tuple] = []
    first.on_heartbeat = lambda *details: beats.append(details)
    with pytest.raises(ApplicationError) as failed:
        await first.run(activities.dispatch_github_runner, SPEC)
    assert not failed.value.non_retryable
    retry = ActivityEnvironment()
    retry.info = dataclasses.replace(retry.info, attempt=2, heartbeat_details=list(beats[-1]))

    if listed:
        assert await retry.run(activities.dispatch_github_runner, SPEC) == FIRST_RUN
    else:
        with pytest.raises(ApplicationError, match="run-name") as gave_up:
            await retry.run(activities.dispatch_github_runner, SPEC)
        assert gave_up.value.non_retryable
    assert len(github.dispatches) == 1
    assert DISPATCHED in beats[-1]


@pytest.mark.parametrize("completed", [False, True])
async def test_the_job_is_cancelled_unless_it_already_completed(api: FakeApi, *, completed: bool) -> None:
    github = FakeGitHub()
    github.completed = completed
    spec = CancelGitHubRunnerInput(run_id=RUN, repository=HOME, actions_run_id=FIRST_RUN)

    await ActivityEnvironment().run(_activities(github, api).cancel_github_runner, spec)

    assert github.cancelled == [str(FIRST_RUN)]


async def test_a_job_whose_dispatch_was_cut_short_is_found_by_its_name_and_cancelled(api: FakeApi) -> None:
    github = FakeGitHub()
    activities = _activities(github, api)
    await ActivityEnvironment().run(activities.dispatch_github_runner, SPEC)
    spec = CancelGitHubRunnerInput(run_id=RUN, repository=HOME, actions_run_id=None, workflow="fact-runner.yaml")

    await ActivityEnvironment().run(activities.cancel_github_runner, spec)

    assert github.cancelled == [str(FIRST_RUN)]


class FakeJobRoutes:
    """The API's `github-job` routes over a `FakeGitHub`: what a project's runner reaches with its run's token."""

    def __init__(self, github: FakeGitHub) -> None:
        self.github = github
        self.calls: list[tuple[str, dict, str]] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        action = request.url.path.removeprefix(f"/api/v1/runner/runs/{RUN}/github-job/")
        body = json.loads(request.content)
        self.calls.append((action, body, request.headers.get("authorization", "")))
        if action == "find":
            found = [r["id"] for r in self.github.runs if r["display_title"] == f"fact run {RUN}"]
            return httpx.Response(200, json={"actions_run_id": min(found) if found else None})
        if action == "dispatch":
            self.github.runs.append({"id": FIRST_RUN, "display_title": f"fact run {RUN}"})
            return httpx.Response(204)
        if action == "cancel":
            return httpx.Response(200, json={"cancelled": True})
        return httpx.Response(404)


async def test_a_projects_runner_dispatches_and_cancels_through_the_api_with_the_runs_token() -> None:
    routes = FakeJobRoutes(FakeGitHub())
    headers = {"Authorization": "Bearer run-token"}  # the run-scoped client's
    http = httpx.AsyncClient(transport=httpx.MockTransport(routes.handle), headers=headers)
    activities = GitHubRunnerActivities(ApiGitHubJobs("http://api", http), HOME_SHA, _factory, interval=timedelta(0))

    found = await ActivityEnvironment().run(activities.dispatch_github_runner, SPEC)
    cancel = CancelGitHubRunnerInput(run_id=RUN, repository=HOME, actions_run_id=found, workflow="fact-runner.yaml")
    await ActivityEnvironment().run(activities.cancel_github_runner, cancel)

    assert found == FIRST_RUN
    job = {"repository": HOME, "workflow": "fact-runner.yaml"}
    assert [(action, body) for action, body, _ in routes.calls] == [
        ("find", {**job, "after": 0}),
        ("dispatch", {**job, "ref": "main", "factory_sha": FACTORY, "home_sha": HOME_SHA}),
        ("find", {**job, "after": 0}),
        ("cancel", {"repository": HOME, "actions_run_id": FIRST_RUN}),
    ]
    assert {auth for _, _, auth in routes.calls} == {"Bearer run-token"}
