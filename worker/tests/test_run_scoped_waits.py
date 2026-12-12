"""
The review wait and the CI wait in Temporal on a run's own credentials (`fact.worker.run_scope`).

The control activities run behind `RunScopeInterceptor`, as the control worker runs a project's: the run they act for
comes from their input and Temporal's workflow id, its run token from the API (`FakeApi`, which checks both), and
every GitHub token from the API for that run token, never from an App key.
"""

import httpx
from fact.core.types import RunResult
from fact.worker.activities.ci import CIActivities
from fact.worker.activities.review_wait import ReviewWaitActivities
from fact.worker.reporting import StepReporter
from fact.worker.run_scope import RunScopeInterceptor
from run_scoped_github import RUN, FakeApi, run_scoped
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env
from wake_workflows import PR, WaitsForCI, WaitsForReview

TOKEN = "ghs_run_scoped_42"  # noqa: S105 - fake
PULL = f"/repos/{PR.repo}/pulls/{PR.number}"
MERGED = {"state": "closed", "merged": True, "head": {"sha": PR.head_sha}}
GREEN = [{"id": 1, "name": "ci", "status": "completed", "conclusion": "success", "app": {"slug": "github-actions"}}]


class FakeGitHub:
    """A merged PR whose checks passed; refuses any token but the one the API minted for the run."""

    def __init__(self) -> None:
        self.tokens: set[str] = set()

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.tokens.add(request.headers.get("Authorization", ""))
        path = request.url.path
        if path == PULL:
            return httpx.Response(200, json=MERGED | {"mergeable": True, "mergeable_state": "clean"})
        if path.endswith("/check-runs"):
            return httpx.Response(200, json={"total_count": len(GREEN), "check_runs": GREEN})
        if path.endswith("/status"):
            return httpx.Response(200, json={"state": "success", "statuses": []})
        if path.endswith(("/reviews", "/comments", "/rules/branches/main")):
            return httpx.Response(200, json=[])
        return httpx.Response(404, json={"message": "Not Found"})


async def _run(workflow: type, real: list) -> None:
    env = await time_skipping_env()
    async with workers(
        env.client, FakeActivities(), workflow, real=real, control_interceptors=[RunScopeInterceptor(RUN.project)]
    ):
        handle = await env.client.start_workflow(
            workflow.run, run_input(RUN.run_id), id=RUN.workflow_id, task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await handle.result()
        finally:
            await terminate_if_running(handle)


async def test_the_review_wait_reads_github_with_the_runs_own_token() -> None:
    api, github = FakeApi(TOKEN), FakeGitHub()
    activities = ReviewWaitActivities(run_scoped(api, httpx.MockTransport(github.handle)))

    await _run(WaitsForReview, [activities.wait_for_review])

    assert (api.run_tokens, set(api.accesses)) == (1, {"control"})
    assert github.tokens == {f"Bearer {TOKEN}"}


async def test_the_ci_wait_reads_github_with_the_runs_own_token() -> None:
    api, github = FakeApi(TOKEN), FakeGitHub()
    reporter = StepReporter("http://api.test", httpx.AsyncClient(transport=httpx.MockTransport(api.handle)))
    activities = CIActivities(run_scoped(api, httpx.MockTransport(github.handle)), reporter)

    await _run(WaitsForCI, [activities.wait_for_ci])

    assert set(api.accesses) == {"control"}
    assert github.tokens == {f"Bearer {TOKEN}"}
