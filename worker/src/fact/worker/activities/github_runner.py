"""
A `github` pool's job, from the control zone (`docs/spec/github-runners.md`, GitHub runners: Dispatch).

- `dispatch_github_runner`: dispatch the project's runner workflow in the run's home, on its default branch, with the
  run id, the factory SHA and the home SHA as its only inputs (`fact.core.github.actions.dispatch_inputs`), find the
  Actions run it created (by its name, `run_name`) and record it through the API (`PUT /runs/{id}/github-dispatch`),
  which the job's OIDC exchange checks. It returns the Actions run id. It dispatches at most once per call: an attempt
  that dispatched heartbeats `DISPATCHED`, and a later attempt that sees it only looks for the run, failing for good
  when it still is not listed (the workflow likely lacks its `run-name`). A retry without it first looks for a run an
  earlier attempt dispatched (waiting `FIND_WINDOW` for it to show) and dispatches only when there is none.
- `cancel_github_runner`: cancel the Actions run at the run's end; one already completed is left as it is. Without an
  Actions run id (the run stopped while its dispatch was in flight) it looks the run up by its name first.

The factory SHA is this worker's build (`fact.worker.loader.factory_sha`) and the home SHA its project version's, so
the job runs the build and the `.fact/` its run is pinned to.

What reaches GitHub is a `GitHubJobs`: `AppGitHubJobs`, the GitHub App and the process's own credential (the control
worker, for the factory project's version), or `ApiGitHubJobs`, the API's `github-job` routes called with the run's
own token (a project's version on its runners, which hold no App key: `fact.api.routers.runner_github_jobs`, which
dispatches with the API's App and records the dispatch itself, so a run's credential never writes the record).
"""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Protocol

import httpx
from fact.core.activity_contract import CANCEL_GITHUB_RUNNER, DISPATCH_GITHUB_RUNNER
from fact.core.github import GitHubApp
from fact.core.github.actions import cancel_run, dispatch_inputs, dispatch_workflow, find_run, run_name
from fact.core.github_runner_inputs import CancelGitHubRunnerInput, DispatchGitHubRunnerInput
from fact.core.logging import bind_run, get_logger
from fact.worker.heartbeats import previous_details, report
from fact.worker.loader import factory_sha
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)

API_PREFIX = "/api/v1"
FIND_WINDOW = timedelta(seconds=60)  # how long GitHub may take to list a dispatched run
FIND_INTERVAL = timedelta(seconds=3)
DISPATCHED = "dispatched"  # the heartbeat of an attempt that dispatched: no later attempt dispatches again


class GitHubJobs(Protocol):
    """What the dispatch does on GitHub, for the run the call names."""

    async def find(self, run_id: str, repository: str, workflow: str, after: int = 0) -> int | None:
        """Return the Actions run `workflow` was dispatched as for the run, None while GitHub lists none past `after`."""
        ...

    async def dispatch(self, run_id: str, repository: str, workflow: str, ref: str, inputs: dict[str, str]) -> None:
        """Dispatch `workflow` for the run on `ref` with `inputs`."""
        ...

    async def record(self, run_id: str, repository: str, actions_run_id: int) -> None:
        """Record that the run's job is `actions_run_id` (what the job's OIDC exchange checks)."""
        ...

    async def cancel(self, run_id: str, repository: str, actions_run_id: int) -> bool:
        """Cancel the Actions run; False when it had already completed."""
        ...


def _refused(what: str, answer: httpx.Response) -> None:
    """Fail for good on a refusal (4xx), retry on anything else that is not a success."""
    if answer.is_client_error:
        msg = f"{what} refused: {answer.status_code} {answer.text}"
        raise ApplicationError(msg, non_retryable=True)
    answer.raise_for_status()


class AppGitHubJobs:
    """The GitHub App and the process's own credential: the control worker's, for the factory project's version."""

    def __init__(self, github: GitHubApp | None, api_base_url: str, http: httpx.AsyncClient) -> None:
        self._github = github
        self._base = api_base_url.rstrip("/") + API_PREFIX
        self._http = http

    def _app(self) -> GitHubApp:
        if self._github is None:
            msg = "a github runner pool needs the GitHub App: the control worker has none"
            raise ApplicationError(msg, non_retryable=True)
        return self._github

    async def find(self, run_id: str, repository: str, workflow: str, after: int = 0) -> int | None:
        app = self._app()
        token = await app.installation_token(repository)
        async with app.api_client(token.token) as client:
            return await find_run(client, repository, workflow, run_id, after)

    async def dispatch(self, run_id: str, repository: str, workflow: str, ref: str, inputs: dict[str, str]) -> None:
        del run_id  # in `inputs`
        app = self._app()
        token = await app.installation_token(repository)
        async with app.api_client(token.token) as client:
            await dispatch_workflow(client, repository, workflow, ref, inputs)

    async def record(self, run_id: str, repository: str, actions_run_id: int) -> None:
        body = {"repository": repository, "actions_run_id": actions_run_id}
        answer = await self._http.put(f"{self._base}/runs/{run_id}/github-dispatch", json=body)
        _refused(f"recording the job of run {run_id}", answer)

    async def cancel(self, run_id: str, repository: str, actions_run_id: int) -> bool:
        del run_id
        app = self._app()
        token = await app.installation_token(repository)
        async with app.api_client(token.token) as client:
            return await cancel_run(client, repository, actions_run_id)


class ApiGitHubJobs:
    """
    The API's `github-job` routes with the run's own token (`http`, a run-scoped client).

    A project version's on its runners, which hold no App key. The API records the dispatch itself when it finds the
    job, so `record` does nothing.
    """

    def __init__(self, api_base_url: str, http: httpx.AsyncClient) -> None:
        self._base = api_base_url.rstrip("/") + API_PREFIX
        self._http = http

    def _url(self, run_id: str, action: str) -> str:
        return f"{self._base}/runner/runs/{run_id}/github-job/{action}"

    async def find(self, run_id: str, repository: str, workflow: str, after: int = 0) -> int | None:
        body = {"repository": repository, "workflow": workflow, "after": after}
        answer = await self._http.post(self._url(run_id, "find"), json=body)
        _refused(f"finding the job of run {run_id}", answer)
        found = answer.json()["actions_run_id"]
        return None if found is None else int(found)

    async def dispatch(self, run_id: str, repository: str, workflow: str, ref: str, inputs: dict[str, str]) -> None:
        body = {
            "repository": repository,
            "workflow": workflow,
            "ref": ref,
            "factory_sha": inputs["factory_sha"],
            "home_sha": inputs["home_sha"],
        }
        _refused(
            f"dispatching the job of run {run_id}", await self._http.post(self._url(run_id, "dispatch"), json=body)
        )

    async def record(self, run_id: str, repository: str, actions_run_id: int) -> None:
        del run_id, repository, actions_run_id  # the API recorded it when it found it

    async def cancel(self, run_id: str, repository: str, actions_run_id: int) -> bool:
        body = {"repository": repository, "actions_run_id": actions_run_id}
        answer = await self._http.post(self._url(run_id, "cancel"), json=body)
        _refused(f"cancelling the job of run {run_id}", answer)
        return bool(answer.json()["cancelled"])


class GitHubRunnerActivities:
    def __init__(
        self,
        jobs: GitHubJobs,
        home_sha: str | None,
        factory: Callable[[], Awaitable[str]] = factory_sha,
        *,
        interval: timedelta = FIND_INTERVAL,
        window: timedelta = FIND_WINDOW,
    ) -> None:
        """`jobs`: GitHub, through the App or the API; `home_sha`: the project version these activities serve."""
        self._jobs = jobs
        self._home_sha = home_sha
        self._factory = factory
        self._interval = interval
        self._window = window

    @activity.defn(name=DISPATCH_GITHUB_RUNNER)
    async def dispatch_github_runner(self, spec: DispatchGitHubRunnerInput) -> int:
        """Dispatch the run's job unless an earlier attempt did; record its Actions run and return its id."""
        with bind_run(spec.run_id):
            if self._home_sha is None:
                msg = f"run {spec.run_id} has no home SHA to dispatch its job with"
                raise ApplicationError(msg, non_retryable=True)
            dispatched = DISPATCHED in previous_details()
            retry = activity.in_activity() and activity.info().attempt > 1
            found = await self._find(spec, self._window if retry else timedelta(0))
            if found is None and not dispatched:
                inputs = dispatch_inputs(spec.run_id, await self._factory(), self._home_sha)
                await self._jobs.dispatch(spec.run_id, spec.repository, spec.workflow, spec.ref, inputs)
                report(DISPATCHED)  # the worker's later beats carry it too
                activity.heartbeat(DISPATCHED)
                log.info("github_runner_dispatched", repository=spec.repository, workflow=spec.workflow)
                found = await self._find(spec, self._window)
                if found is None:
                    msg = f"the dispatched {spec.workflow} of {spec.repository} shows no run for {spec.run_id} yet"
                    raise ApplicationError(msg)  # retried: the next attempt only looks for it
            if found is None:
                msg = (
                    f"{spec.workflow} of {spec.repository} was dispatched for run {spec.run_id} but lists no run named"
                    f" {run_name(spec.run_id)!r}: the workflow needs `run-name: fact run ${{{{ inputs.run_id }}}}`"
                )
                raise ApplicationError(msg, non_retryable=True)
            await self._jobs.record(spec.run_id, spec.repository, found)
            log.info("github_runner_recorded", repository=spec.repository, actions_run_id=found)
            return found

    async def _find(self, spec: DispatchGitHubRunnerInput | CancelGitHubRunnerInput, window: timedelta) -> int | None:
        """Look for the run's Actions run, again every `interval` for `window`."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + window.total_seconds()
        while (found := await self._jobs.find(spec.run_id, spec.repository, spec.workflow, spec.after)) is None:
            if loop.time() >= deadline:
                return None
            await asyncio.sleep(self._interval.total_seconds())
        return found

    @activity.defn(name=CANCEL_GITHUB_RUNNER)
    async def cancel_github_runner(self, spec: CancelGitHubRunnerInput) -> None:
        """Cancel the run's Actions run, unless it already completed."""
        with bind_run(spec.run_id):
            actions_run_id = spec.actions_run_id
            if actions_run_id is None:  # stopped while dispatching: the dispatch may have created it
                actions_run_id = await self._find(spec, self._window)
                if actions_run_id is None:
                    log.info("github_runner_never_dispatched")
                    return
            cancelled = await self._jobs.cancel(spec.run_id, spec.repository, actions_run_id)
            log.info("github_runner_cancelled" if cancelled else "github_runner_already_completed")
