"""
GitHub runners jobs (`docs/spec/09-runners-and-harnesses.md`, GitHub runners): which run a job's OIDC token is for.

fact records each Actions run it dispatches the runner workflow as (`record_dispatch`, table `github_dispatches`). A
job's verified OIDC token (`fact.core.github.oidc.GitHubJob`) is for a run only when its `run_id` is such a record,
the run is still active, its `repository` is the record's and a repository of the run's project, and its
`job_workflow_ref` is the runner workflow (`WORKFLOW`) on that repository's default branch: a workflow file pushed to
a branch, or another workflow of the repository, gets nothing.
"""

from datetime import UTC, datetime

from fact.core.enums import RunStatus
from fact.core.github.oidc import GitHubJob
from fact.core.models import Repository, Run
from fact.core.runner_models import GitHubDispatch
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

WORKFLOW = ".github/workflows/fact-runner.yaml"  # the runner workflow a project commits


class JobRefusedError(Exception):
    """The token is GitHub's, but not of a job fact dispatched for an active run from the runner workflow."""


async def record_dispatch(
    session: AsyncSession, run_id: str, repository: str, actions_run_id: int, now: datetime | None = None
) -> GitHubDispatch:
    """Record that the run's job is Actions run `actions_run_id` of `repository`."""
    row = GitHubDispatch(
        run_id=run_id, repository=repository, actions_run_id=str(actions_run_id), dispatched_at=now or datetime.now(UTC)
    )
    session.add(row)
    await session.commit()
    return row


async def job_run(session: AsyncSession, job: GitHubJob) -> Run:
    """Return the active run the job was dispatched for; raise `JobRefusedError` for any other job."""
    dispatch = await session.scalar(select(GitHubDispatch).where(GitHubDispatch.actions_run_id == str(job.run_id)))
    if dispatch is None:
        msg = f"fact dispatched no job as Actions run {job.run_id}"
        raise JobRefusedError(msg)
    run = await session.get(Run, dispatch.run_id)
    if run is None or run.status == RunStatus.FINISHED:
        msg = f"run {dispatch.run_id} has ended"
        raise JobRefusedError(msg)
    if job.repository.lower() != dispatch.repository.lower():
        msg = f"Actions run {job.run_id} was dispatched in {dispatch.repository}, not {job.repository}"
        raise JobRefusedError(msg)
    repo = await session.scalar(
        select(Repository).where(
            Repository.project_id == run.project_id, func.lower(Repository.full_name) == job.repository.lower()
        )
    )
    if repo is None:
        msg = f"{job.repository} is not a repository of run {run.id}'s project"
        raise JobRefusedError(msg)
    expected = f"{job.repository}/{WORKFLOW}@refs/heads/{repo.default_branch}"
    if job.job_workflow_ref != expected:
        msg = f"the job runs {job.job_workflow_ref}, not the runner workflow on the default branch ({expected})"
        raise JobRefusedError(msg)
    return run
