"""
A PR's head as GitHub reads it, for the workflow's check that it is one of the run's own commits (`fact.sdk.heads`).

The CI and review waits read it on every poll from the PR they already read. The author of a head outside the run's own
commits is read too, from the commit (`GET /repos/{repo}/commits/{sha}`: its GitHub login, else its git author's name),
so the run's end names who pushed; a failure to read it leaves it empty and never hides the push.
"""

from collections.abc import Collection
from typing import Any

import httpx
from fact.core.github import GitHubError
from fact.core.logging import get_logger
from fact.core.types import BranchHead, PRRef

log = get_logger(__name__)


async def commit_author(client: httpx.AsyncClient, repo: str, sha: str) -> str:
    """Return the commit's author as GitHub reports it: their login, else the git author's name; empty if unread."""
    try:
        body = (await client.get(f"/repos/{repo}/commits/{sha}")).json()
    except (GitHubError, httpx.HTTPError) as exc:
        log.warning("commit_author_unread", repo=repo, sha=sha, error=str(exc))
        return ""
    login = (body.get("author") or {}).get("login")
    return str(login or ((body.get("commit") or {}).get("author") or {}).get("name") or "")


async def pr_head(client: httpx.AsyncClient, pr: PRRef, body: dict[str, Any], own: Collection[str]) -> BranchHead:
    """
    Return the head of the PR whose `GET /pulls/{n}` is `body`, its author read when it is not in `own`.

    With `own` empty (the run's own commits not given) nothing counts as foreign and no author is read.
    """
    head = body.get("head") or {}
    sha = str(head.get("sha") or pr.head_sha)
    head_ref = BranchHead(repo=pr.repo, branch=str(head.get("ref") or ""), sha=sha)
    if not own or sha in own:
        return head_ref
    return head_ref.model_copy(update={"author": await commit_author(client, pr.repo, sha)})


def foreign(head: BranchHead, own: Collection[str]) -> bool:
    """Whether `head` is outside the run's own commits `own` (never when they were not given)."""
    return bool(own) and head.sha not in own
