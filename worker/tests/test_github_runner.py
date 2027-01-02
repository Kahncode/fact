"""
A `github` pool's job from the control zone: dispatched once, found and cancelled.

All through the API's `github-job` routes, a fake here, with the run's own token: a runner holds no App key. The API
records the job itself (`api/tests/test_runner_github_jobs.py`).
"""

import dataclasses
import json
from datetime import timedelta

import httpx
import pytest
from fact.core.github_runner_inputs import CancelGitHubRunnerInput, DispatchGitHubRunnerInput
from fact.core.http_retry import WORKER_POLICY, AsyncRetryTransport
from fact.worker.activities.github_runner import DISPATCHED, ApiGitHubJobs, GitHubRunnerActivities
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

HOME = "acme/widget"
RUN = "r1"
FIRST_RUN = 9001  # the Actions run of the first dispatch
FACTORY = "f" * 40
HOME_SHA = "a" * 40
SPEC = DispatchGitHubRunnerInput(run_id=RUN, repository=HOME, ref="main", workflow="fact-runner.yaml")
JOB = {"repository": HOME, "workflow": "fact-runner.yaml"}


class FakeGitHub:
    """The API's `github-job` routes of the run: each dispatch creates an Actions run, found once `lag` more finds pass."""

    def __init__(self, lag: int = 0) -> None:
        self.lag = lag
        self.dispatches: list[dict] = []
        self.cancelled: list[int] = []
        self.completed = False
        self.dispatch_status = 204  # what a dispatch answers; GitHub took it either way
        self.credentials: set[str | None] = set()

    def handle(self, request: httpx.Request) -> httpx.Response:
        action = request.url.path.removeprefix(f"/api/v1/runner/runs/{RUN}/github-job/")
        body = json.loads(request.content)
        self.credentials.add(request.headers.get("authorization"))
        if action == "find":
            after = body.pop("after")
            assert body == JOB
            listed = [] if self.lag else range(FIRST_RUN, FIRST_RUN + len(self.dispatches))
            self.lag = max(0, self.lag - 1)
            return httpx.Response(200, json={"actions_run_id": next((n for n in listed if n > after), None)})
        if action == "dispatch":
            self.dispatches.append(body)
            return httpx.Response(self.dispatch_status)
        assert action == "cancel"
        self.cancelled.append(body["actions_run_id"])
        return httpx.Response(200, json={"cancelled": not self.completed})


async def _factory_sha() -> str:
    return FACTORY


def _activities(github: FakeGitHub, window: timedelta = timedelta(seconds=5)) -> GitHubRunnerActivities:
    headers = {"Authorization": "Bearer run-token"}  # the run-scoped client's
    http = httpx.AsyncClient(transport=httpx.MockTransport(github.handle), headers=headers)
    return GitHubRunnerActivities(
        ApiGitHubJobs("http://api", http), HOME_SHA, _factory_sha, interval=timedelta(0), window=window
    )


async def test_the_job_is_dispatched_once_with_its_run_and_the_versions_it_is_pinned_to() -> None:
    github = FakeGitHub(lag=2)  # GitHub lists the new run a moment after the dispatch

    found = await ActivityEnvironment().run(_activities(github).dispatch_github_runner, SPEC)

    assert found == FIRST_RUN
    assert github.dispatches == [{**JOB, "ref": "main", "factory_sha": FACTORY, "home_sha": HOME_SHA}]
    assert github.credentials == {"Bearer run-token"}  # the run's own, never the runner's


async def test_a_retried_dispatch_finds_the_job_an_earlier_attempt_dispatched() -> None:
    github = FakeGitHub()
    activities = _activities(github)
    await ActivityEnvironment().run(activities.dispatch_github_runner, SPEC)
    retry = ActivityEnvironment()
    retry.info = dataclasses.replace(retry.info, attempt=2)

    found = await retry.run(activities.dispatch_github_runner, SPEC)

    assert (found, len(github.dispatches)) == (FIRST_RUN, 1)


async def test_a_run_back_on_the_pool_dispatches_a_new_job_and_never_takes_the_one_it_left() -> None:
    github = FakeGitHub()
    activities = _activities(github)
    left = await ActivityEnvironment().run(activities.dispatch_github_runner, SPEC)

    back = SPEC.model_copy(update={"after": left})  # the job it left is still listed, under the same name
    found = await ActivityEnvironment().run(activities.dispatch_github_runner, back)

    assert (found, len(github.dispatches)) == (FIRST_RUN + 1, 2)


@pytest.mark.parametrize("listed", [True, False])
async def test_a_dispatch_not_yet_listed_is_never_dispatched_again_on_retry(*, listed: bool) -> None:
    github = FakeGitHub(lag=2 if listed else 10)  # no window: attempt 1 looks before and after it dispatches
    activities = _activities(github, window=timedelta(0))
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


async def test_a_dispatch_answered_500_is_sent_once_and_the_next_attempt_looks_for_its_job() -> None:
    github = FakeGitHub()
    github.dispatch_status = 500  # its outcome is unknown: the API's answer, which the client does not send again
    http = httpx.AsyncClient(transport=AsyncRetryTransport(WORKER_POLICY, httpx.MockTransport(github.handle)))
    jobs = ApiGitHubJobs("http://api", http)
    activities = GitHubRunnerActivities(jobs, HOME_SHA, _factory_sha, interval=timedelta(0))
    with pytest.raises(httpx.HTTPStatusError):
        await ActivityEnvironment().run(activities.dispatch_github_runner, SPEC)
    assert len(github.dispatches) == 1
    github.lag = 2  # listed a moment late: the retry waits for it rather than dispatch again
    retry = ActivityEnvironment()
    retry.info = dataclasses.replace(retry.info, attempt=2)

    found = await retry.run(activities.dispatch_github_runner, SPEC)

    assert (found, len(github.dispatches)) == (FIRST_RUN, 1)


@pytest.mark.parametrize("completed", [False, True])
async def test_the_job_is_cancelled_unless_it_already_completed(*, completed: bool) -> None:
    github = FakeGitHub()
    github.completed = completed
    spec = CancelGitHubRunnerInput(run_id=RUN, repository=HOME, actions_run_id=FIRST_RUN)

    await ActivityEnvironment().run(_activities(github).cancel_github_runner, spec)

    assert github.cancelled == [FIRST_RUN]


async def test_a_job_whose_dispatch_was_cut_short_is_found_by_its_name_and_cancelled() -> None:
    github = FakeGitHub()
    activities = _activities(github)
    await ActivityEnvironment().run(activities.dispatch_github_runner, SPEC)
    spec = CancelGitHubRunnerInput(run_id=RUN, repository=HOME, actions_run_id=None, workflow="fact-runner.yaml")

    await ActivityEnvironment().run(activities.cancel_github_runner, spec)

    assert github.cancelled == [FIRST_RUN]
