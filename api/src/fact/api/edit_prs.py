"""
The PRs a task's runs left open: read from their change set outputs, never from GitHub, and closed there unmerged.

A runner records those outputs, and the App reaches every project's repositories, so only the project's own runs count
and a PR they name in a repository that is none of the project's is set apart, never acted on.

An AI edit reads its own (`fact.api.ai_edit`); a plan that replaces its task closes them
(`fact.api.routers.plan_endings`).
"""

from dataclasses import dataclass

import httpx
from fact.api.repository_confirmations import outside_project
from fact.core.enums import ChangeSetState, OutputType
from fact.core.github import GitHubAppConfigError, GitHubError, split_full_name
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.models import Project, Run, RunOutputRow
from fact.core.run_output_keys import CHANGE_SET_KEY
from fact.core.settings import Settings
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


@dataclass(frozen=True)
class OpenPR:
    repo: str
    number: int
    url: str


async def open_prs(session: AsyncSession, project: Project, key: str) -> tuple[list[OpenPR], list[OpenPR]]:
    """
    Return the PRs of the change sets the project's runs of the task left open, and those refused.

    A refused one names a repository that is none of the project's (`project_repositories`): never act on it.
    """
    query = (
        select(RunOutputRow.data)
        .join(Run, Run.id == RunOutputRow.run_id)
        .where(Run.project_id == project.id, func.lower(Run.task_key) == key.lower())
        .where(RunOutputRow.key == CHANGE_SET_KEY, RunOutputRow.output_type == OutputType.CHANGE_SET)
        .where(RunOutputRow.state == ChangeSetState.OPEN)
    )
    found: dict[tuple[str, int], OpenPR] = {}
    for data in await session.scalars(query):
        for pr in (data or {}).get("prs", []):
            if isinstance(pr, dict) and "repo" in pr and "number" in pr:
                each = OpenPR(str(pr["repo"]), int(pr["number"]), str(pr.get("url", "")))
                found[(each.repo, each.number)] = each
    outside = await outside_project(session, project, [pr.repo for pr in found.values()])
    refused = [pr for pr in found.values() if pr.repo in outside]
    for pr in refused:
        log.warning("task_pr_outside_project", project=project.name, task_key=key, repo=pr.repo, number=pr.number)
    return [pr for pr in found.values() if pr.repo not in outside], refused


async def close_prs(settings: Settings, prs: list[OpenPR]) -> tuple[list[OpenPR], list[str]]:
    """Close each PR on GitHub through the App; return those closed and what could not be, for the person."""
    closed: list[OpenPR] = []
    errors: list[str] = []
    for pr in prs:
        owner, name = split_full_name(pr.repo)
        try:
            app = github_app.shared_app(settings)
            token = await app.installation_token(pr.repo)
            async with app.api_client(token.token) as client:
                await client.patch(f"/repos/{owner}/{name}/pulls/{pr.number}", json={"state": "closed"})
        except (GitHubAppConfigError, GitHubError, httpx.HTTPError) as exc:
            errors.append(f"cannot close {pr.repo}#{pr.number}: {exc}")
            continue
        closed.append(pr)
        log.info("task_pr_closed", repo=pr.repo, number=pr.number)
    return closed, errors
