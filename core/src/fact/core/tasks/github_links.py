"""
The links of a GitHub issue: its parent and ancestors, its blockers and its sub-issues, and those GitHub hides.

`GitHubIssueLinks` is a mixin of `GitHubIssuesSource`, which keeps what was read. GitHub shows a token only the linked
issues of the repositories it reaches, so links are read with a token of their own (`LinksToken`). One GitHub still does
not show is told by a null in the list, or by a blocker count higher than the blockers listed; a hidden parent looks like
no parent.
"""

from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any

import httpx
from fact.core.github.app_models import InstallationToken, split_full_name
from fact.core.github.client import GitHubNotFoundError
from fact.core.github.pages import pages
from fact.core.logging import get_logger
from fact.core.tasks.base import parse_key
from fact.core.tasks.github_fields import READY_LABEL, has_label, issue_key

if TYPE_CHECKING:
    from fact.core.tasks.github_issues import GitHubIssuesSource

log = get_logger(__name__)

type LinksToken = Callable[[str], Awaitable[InstallationToken]]  # a repository's token to read its issues' links
MAX_ANCESTORS = 16  # GitHub nests sub-issues 8 levels deep; the bound only guards against a cycle


class GitHubIssueLinks:
    @asynccontextmanager
    async def _links_client(self: GitHubIssuesSource, repo: str) -> AsyncGenerator[httpx.AsyncClient]:
        """Open a client to read the links of `repo`'s issues, which also reaches the issues they name."""
        if self._links is None:
            async with self._client(repo) as client:
                yield client
            return
        async with self.app.api_client((await self._links(repo)).token) as client:
            yield client

    async def _parent(self: GitHubIssuesSource, key: str) -> str | None:
        """Key of issue `key`'s parent (whose issue is remembered), asked once per instance; None without one."""
        if key.lower() in self._parents:
            return self._parents[key.lower()]
        parsed = parse_key(key)
        assert parsed.repo is not None  # noqa: S101 - a gh key always has one
        owner, name = split_full_name(parsed.repo)
        parent: str | None = None
        try:
            async with self._links_client(parsed.repo) as client:
                parent = self._remember(
                    (await client.get(f"/repos/{owner}/{name}/issues/{parsed.id}/parent")).json(), parsed.repo
                )
        except GitHubNotFoundError:  # a top-level issue, or one on a repository the App cannot read
            pass
        self._parents[key.lower()] = parent
        return parent

    async def _ancestors(self: GitHubIssuesSource, key: str) -> list[str]:
        """Keys of issue `key`'s ancestors, nearest first (each one's issue remembered); none for another key."""
        if parse_key(key).prefix != "gh":
            return []
        chain: list[str] = []
        seen = {key.lower()}
        current = key
        for _ in range(MAX_ANCESTORS):
            parent = await self._parent(current)
            if parent is None or parent.lower() in seen:
                break
            seen.add(parent.lower())
            chain.append(parent)
            current = parent
        return chain

    async def not_ready_ancestor(self: GitHubIssuesSource, key: str) -> str | None:
        """Return the nearest ancestor of issue `key` without `fact:ready`; None when all have it, or for another key."""
        for ancestor in await self._ancestors(key):
            if not has_label(self._issues.get(ancestor.lower(), {}), READY_LABEL):
                return ancestor
        return None

    async def _blocked_by(self: GitHubIssuesSource, key: str) -> list[str]:
        """Keys of the issues blocking issue `key`, asked once per instance; none if its repository is unreadable."""
        if (cached := self._blockers.get(key.lower())) is not None:
            return cached
        parsed = parse_key(key)
        assert parsed.repo is not None  # noqa: S101 - a gh key always has one
        owner, name = split_full_name(parsed.repo)
        url = f"/repos/{owner}/{name}/issues/{parsed.id}/dependencies/blocked_by"
        blockers: list[str] = []
        try:
            async with self._links_client(parsed.repo) as client:
                listed = await pages(client, url)
            blockers = [self._remember(issue, parsed.repo) for issue in listed if issue]
            if len(blockers) < max(len(listed), self._blockers_counted(key)):
                self._hidden.add(key.lower())
        except GitHubNotFoundError:  # an ancestor on a repository the App cannot read
            log.warning("task_blockers_unreadable", task_key=key)
        self._blockers[key.lower()] = blockers
        return blockers

    def _blockers_counted(self: GitHubIssuesSource, key: str) -> int:
        """Return how many blockers, open and closed, GitHub says issue `key` (remembered) has."""
        summary = self._issues.get(key.lower(), {}).get("issue_dependencies_summary")
        return int(summary.get("total_blocked_by") or 0) if isinstance(summary, dict) else 0

    async def waits_on_hidden(self: GitHubIssuesSource, key: str) -> bool:
        """Whether issue `key` has a blocker or sub-issue GitHub does not show, or an ancestor such a blocker."""
        if await self._issue(key) is None:
            return False
        for each in [key, *await self._ancestors(key)]:
            await self._blocked_by(each)
            if each.lower() in self._hidden:
                return True
        return key.lower() in self._hidden_subs

    async def _open_sub_issues(self: GitHubIssuesSource, issue: dict[str, Any]) -> list[str]:
        """Keys of the issue's open sub-issues; each one's parent is known from here on, without asking GitHub."""
        own = issue_key(issue, self.repo)
        summary = issue.get("sub_issues_summary")
        if isinstance(summary, dict) and not summary.get("total"):
            self._sub_issues[own.lower()] = []
            return []  # GitHub says it has none: skip the request
        owner, name = split_full_name(self.repo)
        url = f"/repos/{owner}/{name}/issues/{issue['number']}/sub_issues"
        keys = []
        async with self._links_client(self.repo) as client:
            subs = await pages(client, url)
        for sub in subs:
            if not sub:
                self._hidden_subs.add(own.lower())
                continue
            key = self._remember(sub, self.repo)
            self._parents[key.lower()] = own
            if sub.get("state") == "open":
                keys.append(key)
        self._sub_issues[own.lower()] = keys
        return keys
