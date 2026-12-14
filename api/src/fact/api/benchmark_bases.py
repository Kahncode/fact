"""
Where a benchmark task copied from a task starts (`docs/spec/21-experiments-and-benchmarks.md`, Benchmarks).

Each repository of the project starts at its first run's base: a dry run's recorded base (its `result` output), a live
run's fork point, the merge base of its PR's head with the default branch (GitHub's compare); a repository that run
left nothing in, or a task with no run yet, starts at its default branch's head.
"""

from collections.abc import Sequence

from fact.api.run_start import counts_as_run
from fact.api.score_targets import results_of
from fact.core.github import GitHubError
from fact.core.github.app import GitHubApp
from fact.core.models import Run, RunOutputRow
from fact.core.project_config import RepositoryConfig
from fact.core.scorers import TargetResult
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def first_run_results(session: AsyncSession, project_id: int, task_key: str) -> list[TargetResult]:
    """Return where the task's first run left its result in each repository; [] when it has no run."""
    query = (
        select(Run.id)
        .where(Run.project_id == project_id, Run.task_key == task_key, counts_as_run())
        .order_by(Run.created_at, Run.id)
        .limit(1)
    )
    run_id = await session.scalar(query)
    if run_id is None:
        return []
    outputs = await session.scalars(select(RunOutputRow).where(RunOutputRow.run_id == run_id))
    return results_of({row.key: row for row in outputs})


async def task_bases(
    app: GitHubApp, repositories: Sequence[RepositoryConfig], results: Sequence[TargetResult]
) -> dict[str, str]:
    """Return each repository's base SHA by full name: its first run's, else its default branch's head."""
    by_name = {result.full_name.lower(): result for result in results}
    bases: dict[str, str] = {}
    for repo in repositories:
        result = by_name.get(repo.full_name.lower())
        if result is not None and result.base:
            bases[repo.full_name] = result.base
        elif result is not None and result.head:
            bases[repo.full_name] = await merge_base(app, repo, result.head)
        else:
            bases[repo.full_name] = await default_head(app, repo)
    return bases


async def default_head(app: GitHubApp, repo: RepositoryConfig) -> str:
    """Return the SHA of the repository's default branch's head; `GitHubError` when GitHub cannot say."""
    token = await app.installation_token(repo.full_name)
    async with app.api_client(token.token) as client:
        response = await client.get(f"/repos/{repo.full_name}/commits/{repo.default_branch}")
    return _sha(response.json().get("sha"), repo.full_name)


async def merge_base(app: GitHubApp, repo: RepositoryConfig, head: str) -> str:
    """Return the commit `head` forked from the default branch at; `GitHubError` when GitHub cannot say."""
    token = await app.installation_token(repo.full_name)
    async with app.api_client(token.token) as client:
        response = await client.get(f"/repos/{repo.full_name}/compare/{repo.default_branch}...{head}")
    return _sha((response.json().get("merge_base_commit") or {}).get("sha"), repo.full_name)


def _sha(value: object, full_name: str) -> str:
    if not isinstance(value, str) or not value:
        msg = f"GitHub gave no commit for {full_name}"
        raise GitHubError(msg)
    return value
