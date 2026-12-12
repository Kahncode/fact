"""
A `github` pool's job, from the control zone (`docs/spec/09-runners-and-harnesses.md`, GitHub runners: Dispatch).

- `dispatch_github_runner`: dispatch the project's runner workflow in the run's home, on its default branch, with the
  run id, the factory SHA and the home SHA as its only inputs (`fact.core.github.actions.dispatch_inputs`), find the
  Actions run it created (by its name, `run_name`) and record it through the API (`PUT /runs/{id}/github-dispatch`),
  which the job's OIDC exchange checks. It returns the Actions run id. It dispatches at most once per run: an attempt
  that dispatched heartbeats `DISPATCHED`, and a later attempt that sees it only looks for the run, failing for good
  when it still is not listed (the workflow likely lacks its `run-name`). A retry without it first looks for a run an
  earlier attempt dispatched (waiting `FIND_WINDOW` for it to show) and dispatches only when there is none.
- `cancel_github_runner`: cancel the Actions run at the run's end; one already completed is left as it is. Without an
  Actions run id (the run stopped while its dispatch was in flight) it looks the run up by its name first.

The factory SHA is this worker's build (`fact.worker.loader.factory_sha`) and the home SHA its project version's, so
the job runs the build and the `.fact/` its run is pinned to.
"""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import timedelta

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


class GitHubRunnerActivities:
    def __init__(  # noqa: PLR0913 - what the dispatch is made of; the clock keyword-only
        self,
        github: GitHubApp | None,
        api_base_url: str,
        http: httpx.AsyncClient,
        home_sha: str | None,
        factory: Callable[[], Awaitable[str]] = factory_sha,
        *,
        interval: timedelta = FIND_INTERVAL,
        window: timedelta = FIND_WINDOW,
    ) -> None:
        """`home_sha`: the project version these activities serve; `factory`: this worker's build SHA."""
        self._github = github
        self._base = api_base_url.rstrip("/") + API_PREFIX
        self._http = http
        self._home_sha = home_sha
        self._factory = factory
        self._interval = interval
        self._window = window

    def _app(self) -> GitHubApp:
        if self._github is None:
            msg = "a github runner pool needs the GitHub App: the control worker has none"
            raise ApplicationError(msg, non_retryable=True)
        return self._github

    @activity.defn(name=DISPATCH_GITHUB_RUNNER)
    async def dispatch_github_runner(self, spec: DispatchGitHubRunnerInput) -> int:
        """Dispatch the run's job unless an earlier attempt did; record its Actions run and return its id."""
        with bind_run(spec.run_id):
            app = self._app()
            if self._home_sha is None:
                msg = f"run {spec.run_id} has no home SHA to dispatch its job with"
                raise ApplicationError(msg, non_retryable=True)
            dispatched = DISPATCHED in previous_details()
            token = await app.installation_token(spec.repository)
            async with app.api_client(token.token) as client:
                retry = activity.in_activity() and activity.info().attempt > 1
                found = await self._find(client, spec, self._window if retry else timedelta(0))
                if found is None and not dispatched:
                    inputs = dispatch_inputs(spec.run_id, await self._factory(), self._home_sha)
                    await dispatch_workflow(client, spec.repository, spec.workflow, spec.ref, inputs)
                    report(DISPATCHED)  # the worker's later beats carry it too
                    activity.heartbeat(DISPATCHED)
                    log.info("github_runner_dispatched", repository=spec.repository, workflow=spec.workflow)
                    found = await self._find(client, spec, self._window)
                    if found is None:
                        msg = f"the dispatched {spec.workflow} of {spec.repository} shows no run for {spec.run_id} yet"
                        raise ApplicationError(msg)  # retried: the next attempt only looks for it
            if found is None:
                msg = (
                    f"{spec.workflow} of {spec.repository} was dispatched for run {spec.run_id} but lists no run named"
                    f" {run_name(spec.run_id)!r}: the workflow needs `run-name: fact run ${{{{ inputs.run_id }}}}`"
                )
                raise ApplicationError(msg, non_retryable=True)
            await self._record(spec, found)
            return found

    async def _find(
        self, client: httpx.AsyncClient, spec: DispatchGitHubRunnerInput | CancelGitHubRunnerInput, window: timedelta
    ) -> int | None:
        """Look for the run's Actions run, again every `interval` for `window`."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + window.total_seconds()
        while (found := await find_run(client, spec.repository, spec.workflow, spec.run_id)) is None:
            if loop.time() >= deadline:
                return None
            await asyncio.sleep(self._interval.total_seconds())
        return found

    async def _record(self, spec: DispatchGitHubRunnerInput, actions_run_id: int) -> None:
        body = {"repository": spec.repository, "actions_run_id": actions_run_id}
        answer = await self._http.put(f"{self._base}/runs/{spec.run_id}/github-dispatch", json=body)
        if answer.is_client_error:
            msg = f"recording the job of run {spec.run_id} refused: {answer.status_code} {answer.text}"
            raise ApplicationError(msg, non_retryable=True)
        answer.raise_for_status()
        log.info("github_runner_recorded", repository=spec.repository, actions_run_id=actions_run_id)

    @activity.defn(name=CANCEL_GITHUB_RUNNER)
    async def cancel_github_runner(self, spec: CancelGitHubRunnerInput) -> None:
        """Cancel the run's Actions run, unless it already completed."""
        with bind_run(spec.run_id):
            app = self._app()
            token = await app.installation_token(spec.repository)
            async with app.api_client(token.token) as client:
                actions_run_id = spec.actions_run_id
                if actions_run_id is None:  # stopped while dispatching: the dispatch may have created it
                    actions_run_id = await self._find(client, spec, self._window)
                    if actions_run_id is None:
                        log.info("github_runner_never_dispatched")
                        return
                cancelled = await cancel_run(client, spec.repository, actions_run_id)
            log.info("github_runner_cancelled" if cancelled else "github_runner_already_completed")
