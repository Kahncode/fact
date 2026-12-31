"""
A planning draft's work branch on GitHub, for Discard (`planning-sessions.md`, Drafts): refused while it has an open PR.

The work branch is the draft's own (`fact.core.tasks.planning_branch`), in each of the project's repositories where a
checkpoint pushed it: a planning session's `fact/plan/<...>`, never the task's branch. Discard first reads every repository's open PRs from it (`open_prs`: one
open refuses the whole Discard, before anything is deleted), then deletes the branch through the App in each one
where it exists (`delete_branches`). A branch already gone is no error. Both take the branch a commit that did not
finish may have left the plan's spec on too (`fact.core.tasks.pushed_branches`).
"""

from collections.abc import Sequence

import httpx
from fact.core.github import GitHubError, GitHubNotFoundError
from fact.core.github.app import GitHubApp
from fact.core.github.app_models import split_full_name
from fact.core.logging import get_logger
from fact.core.tasks import pushed_branches

log = get_logger(__name__)

UNPROCESSABLE = 422  # GitHub's answer to deleting a reference that does not exist


async def open_prs(app: GitHubApp, repos: Sequence[str], branch: str) -> list[str]:
    """Return the URL of each open PR from `branch`, or its spec's, in `repos`; `GitHubError` when GitHub cannot be read."""
    found: list[str] = []
    for repo in repos:
        owner, _ = split_full_name(repo)
        token = await app.installation_token(repo)
        async with app.api_client(token.token) as client:
            for name in pushed_branches(branch):
                params = {"state": "open", "head": f"{owner}:{name}", "per_page": "5"}
                response = await client.get(f"/repos/{repo}/pulls", params=params)
                found += [str(pr.get("html_url", "")) for pr in response.json()]
    return found


async def delete_branches(app: GitHubApp, repos: Sequence[str], branch: str) -> list[str]:
    """Delete `branch`, and its spec's, in each of `repos` where they exist; return those one was deleted from."""
    deleted: list[str] = []
    for repo in repos:
        token = await app.installation_token(repo)
        async with app.api_client(token.token) as client:
            gone = [name for name in pushed_branches(branch) if await _delete(client, repo, name)]
        if gone:
            deleted.append(repo)
            log.info("draft_branch_deleted", repo=repo, branches=gone)
    return deleted


async def _delete(client: httpx.AsyncClient, repo: str, branch: str) -> bool:
    """Delete `branch` of `repo`; whether it was there."""
    try:
        await client.delete(f"/repos/{repo}/git/refs/heads/{branch}")
    except GitHubNotFoundError:
        return False
    except GitHubError as exc:
        if exc.status_code == UNPROCESSABLE:
            return False
        raise
    return True
