"""
GitHub runners jobs (`docs/spec/09-runners-and-harnesses.md`, GitHub runners): which run a job's OIDC token is for.

fact records each Actions run it dispatches the runner workflow as (`record_dispatch`, table `github_dispatches`). A
job's verified OIDC token (`fact.core.github.oidc.GitHubJob`) is for a run only when its `run_id` is such a record,
the run is still active, its `repository` is the record's and a confirmed repository of the run's project
(`fact.api.repository_confirmations`), and its
`job_workflow_ref` is a runner workflow (`WORKFLOW`, or the one a `github` pool names) on that repository's default
branch: a workflow file pushed to a branch, or another workflow of the repository, gets nothing.
"""

from collections.abc import Awaitable, Callable, Iterable
from datetime import UTC, datetime

from fact.api.repository_confirmations import is_confirmed
from fact.core.enums import RunStatus
from fact.core.github.oidc import GitHubJob
from fact.core.models import Project, Repository, Run
from fact.core.pools import RUNNER_WORKFLOW, RunnerPoolSettings
from fact.core.runner_models import GitHubDispatch
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

WORKFLOWS_DIR = ".github/workflows"
WORKFLOW = f"{WORKFLOWS_DIR}/{RUNNER_WORKFLOW}"  # the runner workflow a project commits, unless its pool names another


class JobRefusedError(Exception):
    """The token is GitHub's, but not of a job fact dispatched for an active run from the runner workflow."""


class DispatchConflictError(Exception):
    """The Actions run is recorded already, as another run's job."""


async def record_dispatch(
    session: AsyncSession, run_id: str, repository: str, actions_run_id: int, now: datetime | None = None
) -> GitHubDispatch:
    """
    Record that the run's job is Actions run `actions_run_id` of `repository`; recording it again changes nothing.

    `DispatchConflictError` when that Actions run is recorded as another run's job.
    """
    found = await session.scalar(select(GitHubDispatch).where(GitHubDispatch.actions_run_id == str(actions_run_id)))
    if found is not None:
        if found.run_id != run_id or found.repository.lower() != repository.lower():
            msg = f"Actions run {actions_run_id} is recorded as run {found.run_id}'s job in {found.repository}"
            raise DispatchConflictError(msg)
        return found
    row = GitHubDispatch(
        run_id=run_id, repository=repository, actions_run_id=str(actions_run_id), dispatched_at=now or datetime.now(UTC)
    )
    session.add(row)
    await session.commit()
    return row


def runner_workflows(pools: Iterable[RunnerPoolSettings]) -> frozenset[str]:
    """Return the runner workflows of the `github` pools among `pools` (`.github/workflows/<file>`), always the default."""
    return frozenset({WORKFLOW, *(f"{WORKFLOWS_DIR}/{p.workflow}" for p in pools if p.runner_workflow)})


async def _default(_run: Run) -> frozenset[str]:
    return frozenset({WORKFLOW})


async def job_run(
    session: AsyncSession, job: GitHubJob, workflows: Callable[[Run], Awaitable[frozenset[str]]] = _default
) -> Run:
    """
    Return the active run the job was dispatched for; raise `JobRefusedError` for any other job.

    `workflows`: the runner workflows a job of the run may run (`runner_workflows` of its project's pools).
    """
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
    project = await session.get(Project, run.project_id)
    if project is None or not is_confirmed(repo, project.home_repo):
        msg = f"{job.repository} waits for an admin of it to confirm it for run {run.id}'s project"
        raise JobRefusedError(msg)
    allowed = sorted(f"{job.repository}/{w}@refs/heads/{repo.default_branch}" for w in await workflows(run))
    if job.job_workflow_ref not in allowed:
        expected = ", ".join(allowed)
        msg = f"the job runs {job.job_workflow_ref}, not the runner workflow on the default branch ({expected})"
        raise JobRefusedError(msg)
    return run
