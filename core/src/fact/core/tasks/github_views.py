"""
The Tasks page's half of the GitHub Issues task source: every open task with its state, and one task's view.

`GitHubIssueViews` is a mixin of `GitHubIssuesSource`, which provides the reads it uses. A task is an open issue (not a
PR) carrying a `fact:*` label, as the task mirror keeps; its state follows `fact.core.tasks.views.open_state`. Each
issue's relations are read over REST, so a listing costs a few requests per task (the instance caches what it read);
`list_open` reads up to `CONCURRENT_READS` issues at a time, so a page load takes about as long as its slowest few.
"""

import asyncio
from collections.abc import AsyncIterator, Callable, Collection, Coroutine
from contextlib import AbstractAsyncContextManager
from typing import Any

import httpx
from fact.core.github.app_models import split_full_name
from fact.core.tasks.github_fields import IDEA_LABEL, READY_LABEL, has_label, is_human_task, label_names
from fact.core.tasks.views import TaskView, is_running, open_state
from fact.core.types import Task

PER_PAGE = 100
FACT_PREFIX = "fact:"
CONCURRENT_READS = 8  # issues whose relations list_open reads at a time


def is_task_issue(issue: dict[str, Any]) -> bool:
    """Whether the listed issue is a task: an issue, not a PR, with at least one `fact:*` label."""
    return "pull_request" not in issue and any(n.lower().startswith(FACT_PREFIX) for n in label_names(issue))


def issue_url(issue: dict[str, Any], repo: str) -> str:
    return str(issue.get("html_url") or f"https://github.com/{repo}/issues/{issue['number']}")


class GitHubIssueViews:
    repo: str
    _client: Callable[[str], AbstractAsyncContextManager[httpx.AsyncClient]]
    _sub_issues: dict[str, list[str]]
    _pages: Callable[[httpx.AsyncClient, str], Coroutine[Any, Any, list[dict[str, Any]]]]
    _remember: Callable[[dict[str, Any], str], str]
    _issue: Callable[[str], Coroutine[Any, Any, dict[str, Any] | None]]
    _owns: Callable[[str], bool]
    _parent: Callable[[str], Coroutine[Any, Any, str | None]]
    _task: Callable[[httpx.AsyncClient, dict[str, Any]], Coroutine[Any, Any, Task]]
    _waiting_on: Callable[[Task], Coroutine[Any, Any, tuple[str, ...]]]
    not_ready_ancestor: Callable[[str], Coroutine[Any, Any, str | None]]
    is_closed: Callable[[str], Coroutine[Any, Any, bool]]

    async def _open_issues(self, client: httpx.AsyncClient) -> AsyncIterator[dict[str, Any]]:
        owner, name = split_full_name(self.repo)
        for issue in await self._pages(client, f"/repos/{owner}/{name}/issues?state=open&per_page={PER_PAGE}"):
            if is_task_issue(issue):
                self._remember(issue, self.repo)
                yield issue

    async def _view(self, client: httpx.AsyncClient, issue: dict[str, Any], running: Collection[str]) -> TaskView:
        task = await self._task(client, issue)
        gate = await self.not_ready_ancestor(task.key)
        blocked_by = (*([gate] if gate else []), *await self._waiting_on(task))
        human = is_human_task(label_names(issue))  # never ready
        state = open_state(
            closed=issue.get("state") == "closed",
            needs_human=task.needs_human,
            running=is_running(task.key, running),
            ready=has_label(issue, READY_LABEL) and not human,
            blocked_by=blocked_by,
            idea=has_label(issue, IDEA_LABEL),
            human_waits=human and await self._human_waits(gate, blocked_by),
        )
        return TaskView(
            task=task,
            state=state,
            blocked_by=blocked_by,
            labels=tuple(label_names(issue)),
            parent=await self._parent(task.key),
            sub_issues=tuple(self._sub_issues.get(task.key.lower(), [])),
            url=issue_url(issue, self.repo),
        )

    async def _human_waits(self, gate: str | None, blocked_by: tuple[str, ...]) -> bool:
        """
        Whether a human task is not due yet: an ancestor not ready, or a dependency still open.

        A dependency closed without completing (not planned, a duplicate) no longer holds it, as in the mirror's
        `human_waits_on` (`docs/spec/planning.md`, Human tasks): the person decides whether it still makes sense.
        """
        if gate:
            return True
        return any([not await self.is_closed(key) for key in blocked_by])

    async def list_open(self, running: Collection[str] = ()) -> list[TaskView]:
        """Every open issue of the repository carrying a `fact:*` label, in GitHub's order (newest first)."""
        gate = asyncio.Semaphore(CONCURRENT_READS)

        async def read(client: httpx.AsyncClient, issue: dict[str, Any]) -> TaskView:
            async with gate:
                return await self._view(client, issue, running)

        async with self._client(self.repo) as client:
            issues = [issue async for issue in self._open_issues(client)]
            return list(await asyncio.gather(*(read(client, issue) for issue in issues)))

    async def view(self, key: str, running: Collection[str] = ()) -> TaskView | None:
        """Issue `key` of this repository, open or closed; None for a PR or another source's key."""
        if not self._owns(key):
            return None
        issue = await self._issue(key)
        if issue is None or "pull_request" in issue:
            return None
        async with self._client(self.repo) as client:
            return await self._view(client, issue, running)
