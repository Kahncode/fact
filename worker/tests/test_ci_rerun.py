"""`rerun_ci` against a scripted GitHub: one re-run per failed Actions run, never a second; then the wait that follows."""

# ruff: noqa: F811 - the tests take the fixtures imported from wait_for_ci_env by name

from dataclasses import dataclass, field

import httpx
from fact.core.ci_reruns import RerunCIInput, RerunCIResult, RerunJob, TemporaryCause
from fact.core.enums import StepOutcome
from fact.worker.activities.ci_rerun import CIRerunActivities
from fact.worker.reporting import StepReporter
from fact.worker.run_scope import acting
from run_scoped_github import RUN, FakeApi, run_scoped
from temporalio.testing import ActivityEnvironment
from wait_for_ci_env import PR, REPO, TOKEN, FakeGitHub, _activities, _run, _wait, reporter  # noqa: F401 - fixture

RUN_URL = f"https://github.com/{REPO}/actions/runs/9"
RERUN = f"/repos/{REPO}/actions/runs/9/rerun-failed-jobs"


@dataclass
class ActionsGitHub:
    """Job 42 failed in attempt 1 of Actions run 9; a re-run starts the run's next attempt, as GitHub does."""

    run_attempt: int = 1
    status: str = "completed"
    reruns: int = 0
    methods: list[str] = field(default_factory=list)

    async def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.methods.append(request.method)
        if path == f"/repos/{REPO}/actions/jobs/42":
            return httpx.Response(200, json={"id": 42, "run_id": 9, "run_attempt": 1})
        if path == f"/repos/{REPO}/actions/runs/9":
            body = {"id": 9, "run_attempt": self.run_attempt, "status": self.status, "html_url": RUN_URL}
            return httpx.Response(200, json=body)
        if request.method == "POST" and path == RERUN:
            self.reruns += 1
            self.run_attempt, self.status = self.run_attempt + 1, "queued"
            return httpx.Response(201, json={})
        return httpx.Response(404, json={"message": "Not Found"})


def _spec(run_id: str) -> RerunCIInput:
    job = RerunJob(repo=REPO, job_id=42, name="test (windows)", url=f"{RUN_URL}/job/42")
    cause = TemporaryCause(cause="infrastructure")
    return RerunCIInput(run_id=run_id, stage_id="rerun_ci", attempt=1, prs=[PR], jobs=[job], cause=cause)


async def _rerun(api: FakeApi, github: ActionsGitHub, reporter: StepReporter, run_id: str) -> RerunCIResult:
    activities = CIRerunActivities(run_scoped(api, httpx.MockTransport(github.handle)), reporter)
    with acting(RUN):
        return await ActivityEnvironment().run(activities.rerun_ci, _spec(run_id))


async def test_a_retry_after_the_re_run_started_starts_no_second_one(
    reporter: StepReporter, client: httpx.AsyncClient, run_id: str
) -> None:
    api, github = FakeApi(TOKEN), ActionsGitHub()
    first = await _rerun(api, github, reporter, run_id)
    retried = await _rerun(api, github, reporter, run_id)  # an activity retry, or a worker restart, after the POST

    assert github.reruns == 1
    assert first.jobs == retried.jobs == [42]  # the wait that follows counts job 42's failure as pending
    assert set(api.accesses) == {"rerun"}  # `actions: write`, asked for this call alone
    (step,) = (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"]
    assert (step["stage_id"], step["outcome"]) == ("rerun_ci", "passed")
    assert step["outputs"]["cause"] == "infrastructure"
    assert step["outputs"]["runs"] == [{"run_id": 9, "url": RUN_URL}]


async def test_an_app_without_actions_write_re_runs_nothing_and_says_why(
    reporter: StepReporter, client: httpx.AsyncClient, run_id: str
) -> None:
    github = ActionsGitHub()
    result = await _rerun(FakeApi(TOKEN, refused=frozenset({"rerun"})), github, reporter, run_id)

    assert github.methods == []
    assert result.jobs == []
    assert result.refused is not None
    assert "Actions permission" in result.refused
    (step,) = (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"]
    assert step["outcome"] == StepOutcome.NEEDS_HUMAN


async def test_the_wait_after_a_re_run_never_ends_on_the_previous_attempts_failure(
    reporter: StepReporter, run_id: str
) -> None:
    old = _run("test", "completed", "failure", job_id=42)  # still listed just after the re-run request
    new = _run("test", "completed", "success", job_id=43)  # the new attempt's job, under a new id
    fake = FakeGitHub(polls=[[old], [old], [old], [new]])
    result = await _wait(_activities(fake, reporter), run_id, rerun_jobs=[42])

    assert result.outcome == StepOutcome.PASSED
