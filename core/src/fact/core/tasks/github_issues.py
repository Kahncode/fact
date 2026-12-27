"""
GitHub Issues task source: open issues labeled `fact:ready` in one repository are tasks (`gh:owner/repo#12`).

An issue's links (parent, blockers, sub-issues) are read in `github_links`; write-backs (labels, comments, status, closing) are in `github_writes`, the
view of one task in `github_views`, what applying a planning proposal writes in `github_creates`; the
issue's fields (type, complexity, priority, acceptance criteria, `Depends on` lines) are read in `github_fields`.

- Dependencies come from GitHub's blocked-by links, from `Depends on #n` lines in the body and from the issue's open
  sub-issues. A blocked-by or `Depends on` dependency is done when its issue is closed as completed; a sub-issue
  closed for any reason is out of its parent's way, so only open ones are listed.
- A parent's label gates its sub-issues, transitively: an issue is ready only when it and every ancestor carry
  `fact:ready` (`not_ready_ancestor`).
- An ancestor's dependencies hold its sub-issues: a sub-issue also depends on every ancestor's blocked-by links and
  `Depends on` lines (never on the ancestor's sub-issues).
- A parent runs by its work type (`type:epic` is for people, never read): a parent without a work type never runs;
  the task sync closes it once it is ready with nothing to wait on (`fact.api.sync.actions`).

The scheduler never lists issues here: it picks from the task mirror (`fact.api.mirror`) and reads each candidate
again with `get` before starting it.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fact.core.github.access import GitHubAccess
from fact.core.github.app_models import split_full_name
from fact.core.github.client import GitHubError, GitHubNotFoundError
from fact.core.holds import NEEDS_HUMAN
from fact.core.logging import get_logger
from fact.core.tasks.base import GITHUB_PREFIX, dependency_key, parse_key
from fact.core.tasks.github_creates import GitHubIssueCreates
from fact.core.tasks.github_fields import (
    READY_LABEL,
    acceptance_criteria,
    complexity,
    depends_on_lines,
    is_done,
    issue_key,
    label_names,
    priority,
    task_type,
    unique_keys,
)
from fact.core.tasks.github_links import GitHubIssueLinks, LinksToken
from fact.core.tasks.github_views import GitHubIssueViews
from fact.core.tasks.github_writes import GitHubIssueWrites
from fact.core.tasks.issue_trust import HISTORY_FIELDS, Distrust, IssueHistory, decide, trusted_actors
from fact.core.types import Task

log = get_logger(__name__)

__all__ = ["READY_LABEL", "GitHubIssuesSource", "acceptance_criteria", "complexity", "depends_on_lines", "task_type"]

HISTORY_QUERY = (
    "query($owner: String!, $name: String!, $number: Int!) {\n"
    "  repository(owner: $owner, name: $name) { issue(number: $number) {\n"
    "    labels(first: 100) { nodes { name } }\n    " + HISTORY_FIELDS + "\n  } }\n}"
)


class GitHubIssuesSource(GitHubIssueLinks, GitHubIssueWrites, GitHubIssueViews, GitHubIssueCreates):
    """
    Issues of `repo` ("owner/repo") read and written with the App's installation token. Implements `TaskSource`.

    `links` gives the token an issue's parent, blockers and sub-issues are read with: GitHub shows only the linked issues
    of the repositories a token reaches (`GitHubApp.links_token`).

    Issue states, parent and blocked-by links fetched by one instance are reused by it: keep an instance for one read
    (one request or one start), which then asks GitHub for each issue's parent and blockers at most once.
    """

    def __init__(self, repo: str, app: GitHubAccess, links: LinksToken | None = None) -> None:
        split_full_name(repo)
        self.repo = repo
        self.app = app
        self._links = links  # the token links are read with; None: the repository's own (a run's access)
        self._issues: dict[str, dict[str, Any]] = {}  # lower-cased key -> issue, as fetched
        self._parents: dict[str, str | None] = {}  # lower-cased key -> its parent's key; None: a top-level issue
        self._blockers: dict[str, list[str]] = {}  # lower-cased key -> keys of its blocked-by issues
        self._sub_issues: dict[str, list[str]] = {}  # lower-cased key -> keys of its open sub-issues, as last read
        self._hidden: set[str] = set()  # lower-cased keys of the issues with a blocker GitHub does not show
        self._hidden_subs: set[str] = set()  # and of those with such a sub-issue

    @asynccontextmanager
    async def _client(self, repo: str) -> AsyncGenerator[httpx.AsyncClient]:
        token = await self.app.installation_token(repo)
        async with self.app.api_client(token.token) as client:
            yield client

    def _remember(self, issue: dict[str, Any], repo: str) -> str:
        key = issue_key(issue, repo)
        self._issues[key.lower()] = issue
        return key

    async def _issue(self, key: str) -> dict[str, Any] | None:
        """Fetch the issue (or PR) behind `key`, fetched once per instance; None if GitHub has none."""
        if (cached := self._issues.get(key.lower())) is not None:
            return cached
        parsed = parse_key(key)
        assert parsed.repo is not None  # noqa: S101 - a gh key always has one
        owner, name = split_full_name(parsed.repo)
        try:
            async with self._client(parsed.repo) as client:
                issue = (await client.get(f"/repos/{owner}/{name}/issues/{parsed.id}")).json()
        except GitHubNotFoundError:  # no such issue, or the App is not installed on its repository
            log.warning("task_issue_unreadable", task_key=key)
            return None
        self._issues[key.lower()] = issue
        return issue

    async def _own_dependencies(self, key: str, issue: dict[str, Any]) -> list[str]:
        """Return the issue's blocked-by links and `Depends on` lines (not its sub-issues)."""
        body = str(issue.get("body") or "")
        return [*await self._blocked_by(key), *depends_on_lines(body, parse_key(key).repo or self.repo)]

    async def _inherited_dependencies(self, key: str) -> list[str]:
        """Return the own dependencies of every ancestor of issue `key`, nearest ancestor first."""
        deps: list[str] = []
        for ancestor in await self._ancestors(key):
            if (issue := await self._issue(ancestor)) is not None:
                deps.extend(await self._own_dependencies(ancestor, issue))
        return deps

    async def _task(self, issue: dict[str, Any]) -> Task:
        body = str(issue.get("body") or "").replace("\r\n", "\n")
        labels = label_names(issue)
        number = int(issue["number"])
        own = f"{GITHUB_PREFIX}{self.repo}#{number}"
        deps = [
            *await self._own_dependencies(own, issue),
            *await self._open_sub_issues(issue),
            *await self._inherited_dependencies(own),
        ]
        return Task(
            key=own,
            id=str(number),
            title=str(issue.get("title") or ""),
            body=body,
            acceptance_criteria=acceptance_criteria(body),
            type=task_type(labels),
            complexity=complexity(labels),
            priority=priority(labels),
            labels=labels,
            depends_on=[d for d in unique_keys(deps) if d.lower() != own.lower()],
            needs_human=NEEDS_HUMAN.lower() in (n.lower() for n in labels),
        )

    def _owns(self, key: str) -> bool:
        try:
            parsed = parse_key(key)
        except ValueError:
            return False
        return parsed.prefix == "gh" and (parsed.repo or "").lower() == self.repo.lower()

    async def get(self, key: str) -> Task | None:
        """Read issue `key` of this repository, open or closed; None for a PR or another source's key."""
        if not self._owns(key):
            return None
        issue = await self._issue(key)
        if issue is None or "pull_request" in issue:
            return None
        return await self._task(issue)

    async def untrusted(self, key: str) -> Distrust | None:
        """
        Return why issue `key`'s text may not reach an agent, None when it may (`fact.core.tasks.issue_trust`).

        Read from GitHub each time: its author, label events and edit history. A failed read or lookup raises.
        """
        parsed = parse_key(key)
        owner, name = split_full_name(self.repo)
        bot = (await self.app.app_info()).slug
        async with self._client(self.repo) as client:
            variables = {"owner": owner, "name": name, "number": int(parsed.id)}
            body = (await client.post("/graphql", json={"query": HISTORY_QUERY, "variables": variables})).json()
            if body.get("errors"):
                msg = f"GitHub GraphQL failed: {body['errors'][0].get('message', '')}"[:300]
                raise GitHubError(msg)
            node = ((body.get("data") or {}).get("repository") or {}).get("issue")
            if node is None:
                return Distrust("author", None)  # GitHub shows no such issue: nothing of it is trusted
            labels = ((node.get("labels") or {}).get("nodes")) or []
            ready = READY_LABEL in (str(n.get("name") or "").lower() for n in labels if n)
            return await decide(IssueHistory.parse(node), trusted_actors(client, self.repo, bot), ready=ready)

    async def is_closed(self, key: str) -> bool:
        """Whether issue `key` is closed, for any reason; an issue GitHub no longer shows counts as closed."""
        issue = await self._issue(key)
        return issue is None or issue.get("state") == "closed"

    async def assignees(self, key: str) -> list[str]:
        """Return the logins issue `key` is assigned to, as GitHub shows it to this instance's first read."""
        issue = await self._issue(key)
        return [str(a["login"]) for a in (issue or {}).get("assignees") or []]

    async def deps_done(self, task: Task) -> bool:
        return not await self._waiting_on(task)

    async def _waiting_on(self, task: Task) -> tuple[str, ...]:
        """Keys of the dependencies not done, in order."""
        waiting = []
        for dep in task.depends_on:
            issue = await self._issue(key := dependency_key(task, dep))
            if issue is None or not is_done(issue):
                waiting.append(key)
        return tuple(waiting)
