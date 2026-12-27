"""
Where a benchmark task copied from a task starts (`docs/spec/benchmarks.md`, Benchmarks).

Each repository of the project starts at the base of the first work run (`work_runs`: no planning chat) that left
something in it: a dry run's recorded base (its `result` output), a live run's fork point, the merge base of its PR's
head with the default branch (GitHub's compare). A repository none of the task's runs left anything in starts at its
default branch's head: fact changed nothing there for the task.
"""

from collections.abc import Sequence

from fact.api.benchmark_eligibility import work_runs
from fact.api.score_targets import results_of
from fact.core.dry_run import RESULT_KEY
from fact.core.github import GitHubError
from fact.core.github.app import GitHubApp
from fact.core.models import Run, RunOutputRow
from fact.core.project_config import RepositoryConfig
from fact.core.run_output_keys import CHANGE_SET_KEY
from fact.core.scorers import TargetResult
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def first_results(session: AsyncSession, project_id: int, task_key: str) -> list[TargetResult]:
    """Return, for each repository, where the task's first work run to leave a result there left it."""
    query = (
        select(RunOutputRow)
        .join(Run, Run.id == RunOutputRow.run_id)
        .where(Run.project_id == project_id, Run.task_key == task_key, work_runs())
        .where(RunOutputRow.key.in_((CHANGE_SET_KEY, RESULT_KEY)))
        .order_by(Run.created_at, Run.id)
    )
    outputs: dict[str, dict[str, RunOutputRow]] = {}  # by run, oldest first
    for row in await session.scalars(query):
        outputs.setdefault(row.run_id, {})[row.key] = row
    first: dict[str, TargetResult] = {}
    for found in outputs.values():
        for result in results_of(found):
            first.setdefault(result.full_name.lower(), result)
    return list(first.values())


async def task_bases(
    app: GitHubApp, repositories: Sequence[RepositoryConfig], results: Sequence[TargetResult]
) -> dict[str, str]:
    """Return each repository's base SHA by full name: its first result's, else its default branch's head."""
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
