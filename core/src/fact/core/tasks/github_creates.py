"""
The planning half of the GitHub Issues task source: creating issues, finding them again, parent and blocked-by links.

`GitHubIssueCreates` is a mixin of `GitHubIssuesSource`, which provides `_client`, `_pages` and `_issue`; it implements
`fact.core.tasks.proposals.TaskWriter`, through which `apply_proposal` writes a planning run's proposal. Each link is
read before it is written, so writing one again changes nothing. A marker (`fact:proposed`, `fact:superseded`) counts
only in an issue or a comment the App's bot user wrote: anyone can type one into their own.
"""

from collections.abc import Callable, Coroutine
from contextlib import AbstractAsyncContextManager
from typing import Any
from urllib.parse import quote

import httpx
from fact.core.github.access import GitHubAccess
from fact.core.github.app_models import split_full_name
from fact.core.github.authorship import app_bodies, by_app
from fact.core.github.client import GitHubNotFoundError
from fact.core.logging import get_logger
from fact.core.tasks.base import parse_key
from fact.core.tasks.github_fields import HUMAN_LABEL, IDEA_LABEL, PLANNED_LABEL, READY_LABEL, issue_key

log = get_logger(__name__)

PER_PAGE = 100
FINDABLE_LABELS = (
    PLANNED_LABEL,
    READY_LABEL,
    IDEA_LABEL,
    HUMAN_LABEL,
)  # every task an Apply creates carries one of them


def _path(key: str) -> tuple[str, str]:
    """Return the key's repository and its issue's API path (`/repos/o/r/issues/n`)."""
    parsed = parse_key(key)
    if parsed.prefix != "gh" or parsed.repo is None:
        msg = f"{key} is not a GitHub issue"
        raise ValueError(msg)
    owner, name = split_full_name(parsed.repo)
    return parsed.repo, f"/repos/{owner}/{name}/issues/{parsed.id}"


class GitHubIssueCreates:
    repo: str
    app: GitHubAccess
    _client: Callable[[str], AbstractAsyncContextManager[httpx.AsyncClient]]
    _pages: Callable[[httpx.AsyncClient, str], Coroutine[Any, Any, list[dict[str, Any]]]]
    _issue: Callable[[str], Coroutine[Any, Any, dict[str, Any] | None]]

    async def find_marked(self, markers: list[str]) -> dict[str, str]:
        """
        Key of the issue of this repository whose body holds each marker, open or closed; a marker none holds is left out.

        Only issues the App's bot user created count. Reads every issue labeled `fact:planned`, `fact:ready`,
        `fact:idea` or `type:human` once (the listing, never the search, which lags behind).
        """
        owner, name = split_full_name(self.repo)
        slug = (await self.app.app_info()).slug
        found: dict[str, str] = {}
        async with self._client(self.repo) as client:
            for label in FINDABLE_LABELS:
                url = f"/repos/{owner}/{name}/issues?state=all&labels={quote(label, safe='')}&per_page={PER_PAGE}"
                for issue in await self._pages(client, url):
                    if "pull_request" in issue or not by_app(issue, slug):
                        continue
                    body = str(issue.get("body") or "")
                    for marker in markers:
                        if marker not in found and marker in body:
                            found[marker] = issue_key(issue, self.repo)
                if len(found) == len(markers):
                    break
        return found

    async def create(self, title: str, body: str, labels: list[str]) -> str:
        """Create an issue in this repository; return its key."""
        owner, name = split_full_name(self.repo)
        async with self._client(self.repo) as client:
            payload = {"title": title, "body": body, "labels": labels}
            created = (await client.post(f"/repos/{owner}/{name}/issues", json=payload)).json()
        key = issue_key(created, self.repo)
        log.info("task_created", task_key=key, labels=labels)
        return key

    async def read_body(self, key: str) -> str:
        """Return the issue's body as it is now."""
        repo, path = _path(key)
        async with self._client(repo) as client:
            return str((await client.get(path)).json().get("body") or "")

    async def edit(self, key: str, *, title: str | None = None, body: str | None = None) -> None:
        """Change the issue's title and body; None keeps one."""
        fields = {k: v for k, v in {"title": title, "body": body}.items() if v is not None}
        if not fields:
            return
        repo, path = _path(key)
        async with self._client(repo) as client:
            await client.patch(path, json=fields)
        log.info("task_edited", task_key=key, fields=sorted(fields))

    async def _database_id(self, key: str) -> int:
        issue = await self._issue(key)
        if issue is None:
            msg = f"GitHub has no issue {key}"
            raise ValueError(msg)
        return int(issue["id"])

    async def set_parent(self, key: str, parent: str) -> None:
        """Make issue `key` a sub-issue of `parent`, moving it from another parent; nothing if it already is."""
        repo, path = _path(key)
        async with self._client(repo) as client:
            try:
                current = issue_key((await client.get(f"{path}/parent")).json(), repo)
            except GitHubNotFoundError:
                current = None
        if current is not None and current.lower() == parent.lower():
            return
        parent_repo, parent_path = _path(parent)
        sub_issue_id = await self._database_id(key)
        async with self._client(parent_repo) as client:
            payload = {"sub_issue_id": sub_issue_id, "replace_parent": current is not None}
            await client.post(f"{parent_path}/sub_issues", json=payload)
        log.info("task_parent_set", task_key=key, parent=parent)

    async def add_blocker(self, key: str, blocker: str) -> None:
        """Mark issue `key` blocked by `blocker`; nothing if it already is."""
        repo, path = _path(key)
        url = f"{path}/dependencies/blocked_by"
        async with self._client(repo) as client:
            current = [
                issue_key(issue, repo).lower() for issue in await self._pages(client, f"{url}?per_page={PER_PAGE}")
            ]
            if blocker.lower() in current:
                return
            await client.post(url, json={"issue_id": await self._database_id(blocker)})
        log.info("task_blocker_added", task_key=key, blocker=blocker)

    async def supersede(self, key: str, comment: str, marker: str) -> None:
        """
        Close issue `key` as not planned, after a comment (`comment`, holding `marker`) linking what replaces it.

        Idempotent: a comment of the App's bot user holding `marker` is not posted twice, and a closed issue is left as
        it is.
        """
        repo, path = _path(key)
        slug = (await self.app.app_info()).slug
        async with self._client(repo) as client:
            issue = (await client.get(path)).json()
            if issue.get("state") == "closed":
                log.info("task_already_closed", task_key=key)
                return
            comments = await self._pages(client, f"{path}/comments?per_page={PER_PAGE}")
            if marker not in app_bodies(comments, slug):
                await client.post(f"{path}/comments", json={"body": comment})
            await client.patch(path, json={"state": "closed", "state_reason": "not_planned"})
        log.info("task_superseded", task_key=key)
