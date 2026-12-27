"""
The Tasks page's half of the GitHub Issues task source: one task's view.

`GitHubIssueViews` is a mixin of `GitHubIssuesSource`, which provides the reads it uses. A task's state follows
`fact.core.tasks.views.open_state`; its relations are read over REST, a few requests (the instance caches what it read).
"""

from collections.abc import Collection
from typing import TYPE_CHECKING, Any

from fact.core.tasks.github_fields import IDEA_LABEL, READY_LABEL, has_label, is_human_task, label_names
from fact.core.tasks.views import TaskView, is_running, open_state

if TYPE_CHECKING:
    from fact.core.tasks.github_issues import GitHubIssuesSource


def issue_url(issue: dict[str, Any], repo: str) -> str:
    return str(issue.get("html_url") or f"https://github.com/{repo}/issues/{issue['number']}")


class GitHubIssueViews:
    async def _view(self: GitHubIssuesSource, issue: dict[str, Any], running: Collection[str]) -> TaskView:
        task = await self._task(issue)
        gate = await self.not_ready_ancestor(task.key)
        blocked_by = (*([gate] if gate else []), *await self._waiting_on(task))
        hidden = await self.waits_on_hidden(task.key)
        human = is_human_task(label_names(issue))  # never ready
        state = open_state(
            closed=issue.get("state") == "closed",
            needs_human=task.needs_human,
            running=is_running(task.key, running),
            ready=has_label(issue, READY_LABEL) and not human,
            blocked_by=blocked_by,
            idea=has_label(issue, IDEA_LABEL),
            human_waits=human and (hidden or await self._human_waits(gate, blocked_by)),
            waits_on_hidden=hidden,
        )
        return TaskView(
            task=task,
            state=state,
            blocked_by=blocked_by,
            labels=tuple(label_names(issue)),
            parent=await self._parent(task.key),
            sub_issues=tuple(self._sub_issues.get(task.key.lower(), [])),
            url=issue_url(issue, self.repo),
            waits_on_hidden=hidden,
        )

    async def _human_waits(self: GitHubIssuesSource, gate: str | None, blocked_by: tuple[str, ...]) -> bool:
        """
        Whether a human task is not due yet: an ancestor not ready, or a dependency still open.

        A dependency closed without completing (not planned, a duplicate) no longer holds it, as in the mirror's
        `human_waits_on` (`docs/spec/planning.md`, Human tasks): the person decides whether it still makes sense.
        """
        if gate:
            return True
        return any([not await self.is_closed(key) for key in blocked_by])

    async def view(self: GitHubIssuesSource, key: str, running: Collection[str] = ()) -> TaskView | None:
        """Issue `key` of this repository, open or closed; None for a PR or another source's key."""
        if not self._owns(key):
            return None
        issue = await self._issue(key)
        if issue is None or "pull_request" in issue:
            return None
        return await self._view(issue, running)
