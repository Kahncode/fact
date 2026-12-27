"""
`rerun_ci`: re-run the failed jobs of a PR's head commit's failed GitHub Actions runs, once (`fact.sdk.ci_reruns`).

Reported as its own step (stage `rerun_ci`), its inputs the cause and each job with its link, its outputs the cause, the
jobs and their Actions runs (`fact.core.ci_reruns.rerun_outputs`). Each failed job (`RerunJob`, its id the check run's)
is read for its Actions run and that run's attempt; each run is then re-run with GitHub's
`POST /repos/{owner}/{repo}/actions/runs/{run_id}/rerun-failed-jobs`, which starts a new attempt of the run.

Idempotent across retries and worker restarts: a run whose attempt is past the failed job's, or that is not completed,
was re-run already (by an earlier attempt of this activity, or by a person), and is not re-run again. Nothing is kept
in the process.

It needs `actions: write`, asked for this call alone (`rerun` access, `fact.worker.run_scope.for_rerun`). A token the
API refuses, or a re-run GitHub refuses for good (403 that is not a rate limit, 404, 422), ends the step `needs_human`
with `refused` saying what is missing, for the run to ask a person; any other error is raised for the retry policy.
"""

from collections.abc import Mapping

import httpx
from fact.core.activity_contract import RERUN_CI
from fact.core.ci_reruns import RerunCIInput, RerunCIResult, RerunJob, rerun_outputs
from fact.core.enums import StepExecutor, StepOutcome
from fact.core.github import GitHubAccess, GitHubError
from fact.core.logging import bind_run
from fact.worker.github_errors import raise_for_github
from fact.worker.reporting import StepContext, StepReporter
from fact.worker.run_github import GRANT_REFUSED
from fact.worker.run_scope import for_rerun
from temporalio import activity
from temporalio.exceptions import ApplicationError

REFUSED_STATUSES = frozenset({403, 404, 422})  # never better on a retry (a 403 rate limit aside)
NEEDS = "the GitHub App needs the Actions permission, Read and write, to re-run jobs"
COMPLETED = "completed"


class RerunRefusedError(Exception):
    """GitHub, or the API minting its token, refused the re-run for good: a person must act."""


def _refusal(repo: str, exc: Exception) -> RerunRefusedError:
    return RerunRefusedError(f"fact could not re-run the failed jobs on {repo}: {NEEDS} ({exc})")


class CIRerunActivities:
    """Control zone: re-runs failed Actions jobs with the GitHub App, reported as a step."""

    def __init__(self, github: GitHubAccess | None, reporter: StepReporter) -> None:
        self._github = for_rerun(github) if github is not None else None
        self._reporter = reporter

    @activity.defn(name=RERUN_CI)
    async def rerun_ci(self, spec: RerunCIInput) -> RerunCIResult:
        """Re-run the failed jobs' Actions runs that were not re-run yet; say why not when GitHub refuses."""
        inputs = {"cause": spec.cause.cause, "jobs": [{"name": j.name, "url": j.url} for j in spec.jobs]}
        reporting = self._reporter.step(spec.run_id, spec.stage_id, StepExecutor.GITHUB, spec.attempt, inputs=inputs)
        with bind_run(spec.run_id):
            async with reporting as step:
                try:
                    runs = await self._rerun_all(step, spec)
                except RerunRefusedError as exc:
                    step.log(str(exc))
                    outputs = {**rerun_outputs(spec, {}), "refused": str(exc)}
                    step.finish(StepOutcome.NEEDS_HUMAN, str(exc), outputs)
                    return RerunCIResult(refused=str(exc), step_id=step.step_id, outputs=outputs)
                outputs = rerun_outputs(spec, runs)
                names = ", ".join(j.name for j in spec.jobs)
                summary = f"Re-ran the failed jobs ({spec.cause.cause}): {names}"
                step.finish(StepOutcome.PASSED, summary, outputs)
            jobs = [j.job_id for j in spec.jobs]
            return RerunCIResult(jobs=jobs, step_id=step.step_id, outputs=outputs)

    async def _rerun_all(self, step: StepContext, spec: RerunCIInput) -> dict[int, str]:
        """Re-run each repository's runs; return every Actions run's link by its id."""
        if self._github is None:
            msg = "GitHub App not configured: set FACT_GITHUB_APP_ID and FACT_GITHUB_APP_PRIVATE_KEY_PATH"
            raise ApplicationError(msg, non_retryable=True)
        by_repo: dict[str, list[RerunJob]] = {}
        for job in spec.jobs:
            by_repo.setdefault(job.repo, []).append(job)
        runs: dict[int, str] = {}
        for repo, jobs in by_repo.items():
            try:
                token = await self._github.installation_token(repo)
            except ApplicationError as exc:
                if exc.type == GRANT_REFUSED:
                    raise _refusal(repo, exc) from exc
                raise
            async with self._github.api_client(token.token) as client:
                try:
                    runs |= await _rerun_repo(client, step, repo, jobs)
                except GitHubError as exc:
                    if exc.status_code in REFUSED_STATUSES and not exc.rate_limited:
                        raise _refusal(repo, exc) from exc
                    raise_for_github(exc)
                    raise
        return runs


async def _rerun_repo(
    client: httpx.AsyncClient, step: StepContext, repo: str, jobs: list[RerunJob]
) -> Mapping[int, str]:
    """Re-run the Actions run of each failed job once; a run past the job's attempt, or still going, was re-run."""
    attempts: dict[int, int] = {}  # Actions run id -> the attempt its failed jobs ran in
    for job in jobs:
        body = (await client.get(f"/repos/{repo}/actions/jobs/{job.job_id}")).json()
        run_id, attempt = int(body.get("run_id") or 0), int(body.get("run_attempt") or 1)
        if run_id:
            attempts[run_id] = max(attempts.get(run_id, 0), attempt)
    runs: dict[int, str] = {}
    for run_id, attempt in sorted(attempts.items()):
        run = (await client.get(f"/repos/{repo}/actions/runs/{run_id}")).json()
        runs[run_id] = str(run.get("html_url") or "")
        current = int(run.get("run_attempt") or 1)
        if current > attempt or run.get("status") != COMPLETED:
            step.log(f"{runs[run_id]}: re-run already (attempt {current}, {run.get('status')}): not re-run again")
            continue
        await client.post(f"/repos/{repo}/actions/runs/{run_id}/rerun-failed-jobs")
        step.log(f"{runs[run_id]}: re-running its failed jobs (attempt {attempt + 1})")
    return runs
