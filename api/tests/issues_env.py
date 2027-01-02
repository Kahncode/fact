"""
Shared by the `gh:` API tests: project `issues` whose task source is GitHub Issues on `acme/app`, and a fake GitHub.

Each issue's history (`fact.core.tasks.issue_trust`) is read through GraphQL: written and labeled `fact:ready` by
`MAINTAINER`, whose permission lookup answers `write`; anyone else's answers `read`.
"""

import copy
import json
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from fact.core.github import github_client
from project_homes import declare_home, home_contents
from task_repo import write

PROJECT = "issues"
PROJECT_YAML = """name: issues
fact: ">=0.36"
repositories:
  - full_name: acme/app
    role: app
task_source:
  type: github
  repo: acme/app
"""
_READY = [{"name": "fact:ready"}, {"name": "type:bug"}]
ISSUES = {
    12: {"number": 12, "title": "Fix it", "body": "Depends on #3\n", "labels": _READY},
    13: {"number": 13, "title": "Then this", "body": "Depends on #12\n", "labels": _READY},
    3: {"number": 3, "title": "Done", "body": "", "state": "closed", "state_reason": "completed", "labels": []},
    14: {"number": 14, "title": "Held", "body": "", "labels": [*_READY, {"name": "fact:needs-human"}]},
    20: {"number": 20, "title": "A plan", "body": "", "labels": [{"name": "fact:planned"}]},
    21: {"number": 21, "title": "Its step", "body": "", "labels": _READY},
}
PARENTS = {21: 20}  # sub-issue -> parent
MAINTAINER = "maint"
BOT = "fact-test"  # the App's slug
_START = datetime(2026, 11, 1, tzinfo=UTC)


def _iso(minutes: int) -> str:
    return (_START + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _actor(login: str, bots: frozenset[str]) -> dict[str, str]:
    return {"__typename": "Bot" if login in bots else "User", "login": login}


def history(  # noqa: PLR0913, PLR0917 - what an issue's history is made of
    author: str,
    labeled_by: str | None,
    edits: list[tuple[str, int]],
    bots: frozenset[str] = frozenset({BOT}),
    labeled_at: int = 1,
    labels: Collection[str] = ("fact:ready",),
) -> dict[str, Any]:
    """
    Return the GraphQL history fields of an issue: `fact:ready` applied at `labeled_at`, edits `(editor, minute)`.

    `labeled_by` None: the timeline shows no label event yet, as GitHub serves an issue created with its labels before
    it fills the issue's timeline. `labels` without `fact:ready`: nobody marked the issue ready, so there is none either.
    """
    label = {"__typename": "LabeledEvent", "createdAt": _iso(labeled_at), "label": {"name": "fact:ready"}}
    events = [] if labeled_by is None or "fact:ready" not in labels else [{**label, "actor": _actor(labeled_by, bots)}]
    return {
        "author": _actor(author, bots),
        "timelineItems": {"nodes": events},
        "userContentEdits": {
            "totalCount": len(edits),
            "nodes": [{"editedAt": _iso(at), "editor": _actor(who, bots)} for who, at in reversed(edits)],
        },
    }


@dataclass
class FakeIssues:
    """`ISSUES` as GitHub serves them; records each write as (method, path) and keeps labels as GitHub would."""

    issues: dict[int, dict] = field(default_factory=lambda: copy.deepcopy(ISSUES))
    writes: list[tuple[str, str]] = field(default_factory=list)  # shared with whatever else wants the order
    parents: dict[int, int] = field(default_factory=lambda: dict(PARENTS))
    blocked_by: dict[int, list[int]] = field(default_factory=dict)  # issue -> the issues blocking it
    comments: list[str] = field(default_factory=list)  # the body of each comment posted, in order

    def __post_init__(self) -> None:  # noqa: D105
        for issue in self.issues.values():
            issue.setdefault("state", "open")
            issue.setdefault("state_reason", None)

    def labels(self, n: int) -> set[str]:
        return {label["name"] for label in self.issues[n]["labels"]}

    def _graphql(self, request: httpx.Request) -> httpx.Response:
        n = json.loads(request.content)["variables"]["number"]
        if n not in self.issues:
            return httpx.Response(200, json={"data": {"repository": {"issue": None}}})
        node = history(MAINTAINER, MAINTAINER, [])
        return httpx.Response(200, json={"data": {"repository": {"issue": node}}})

    @staticmethod
    def _permission(login: str) -> httpx.Response:
        return httpx.Response(200, json={"permission": "write" if login == MAINTAINER else "read"})

    def handle(self, request: httpx.Request) -> httpx.Response:
        if (served := home_contents(request)) is not None:
            return served
        parts = request.url.path.strip("/").split("/")
        if request.url.path == "/graphql":
            return self._graphql(request)
        if parts[3:4] == ["collaborators"]:
            return self._permission(parts[4])
        if request.method == "GET" and parts[-1] == "comments":  # the write-backs' marker check: no comment yet
            return httpx.Response(200, json=[])
        return self._rest(request, parts)

    def _rest(self, request: httpx.Request, parts: list[str]) -> httpx.Response:
        if request.method != "GET":
            return self._write(request, parts)
        if request.url.path == "/repos/acme/app/issues":  # GitHub keeps the issues carrying every label asked for
            wanted = set(request.url.params["labels"].split(","))
            found = [i for i in self.issues.values() if i["state"] == "open" and wanted <= self.labels(i["number"])]
            return httpx.Response(200, json=found)
        if parts[-2:] == ["dependencies", "blocked_by"]:
            return httpx.Response(200, json=[self.issues[n] for n in self.blocked_by.get(int(parts[-3]), [])])
        if parts[-1] == "sub_issues":
            return httpx.Response(200, json=[self.issues[c] for c, p in self.parents.items() if p == int(parts[-2])])
        if parts[-1] == "parent":
            parent = self.parents.get(int(parts[-2]))
            return self._found(self.issues[parent] if parent else None)
        return self._found(self.issues.get(int(parts[-1])) if parts[1:3] == ["acme", "app"] else None)

    def _write(self, request: httpx.Request, parts: list[str]) -> httpx.Response:
        self.writes.append((request.method, request.url.path))
        issue = self.issues[int(parts[4])]
        if request.method == "POST" and parts[-1] == "labels":
            added = json.loads(request.content)["labels"]
            issue["labels"] = [*issue["labels"], *({"name": n} for n in added if n not in self.labels(issue["number"]))]
        elif request.method == "POST" and parts[-1] == "comments":
            self.comments.append(json.loads(request.content)["body"])
        elif request.method == "DELETE":
            if parts[-1] not in self.labels(issue["number"]):
                return httpx.Response(404, json={"message": "Label does not exist"})
            issue["labels"] = [label for label in issue["labels"] if label["name"] != parts[-1]]
        return httpx.Response(200, json={})

    @staticmethod
    def _found(found: dict | None) -> httpx.Response:
        return httpx.Response(200, json=found) if found else httpx.Response(404, json={"message": "Not Found"})


@dataclass(frozen=True)
class _Token:
    token: str


@dataclass(frozen=True)
class AppInfo:
    slug: str = BOT


@dataclass
class FakeApp:
    github: FakeIssues

    async def installation_token(self, full_name: str) -> _Token:
        return _Token(f"tok-{full_name}")

    async def links_token(self, full_name: str, others: Collection[str]) -> _Token:
        del others
        return await self.installation_token(full_name)

    async def app_info(self) -> AppInfo:
        return AppInfo()

    def api_client(self, token: str | None) -> httpx.AsyncClient:
        return github_client(token, api_url="https://gh.test", transport=httpx.MockTransport(self.github.handle))


def write_issues_config(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    write(home, {".fact/project.yaml": PROJECT_YAML})
    config = tmp_path / "fact.yaml"
    config.write_text(f"data_dir: {(tmp_path / 'data').as_posix()}\n", encoding="utf-8")
    declare_home(PROJECT, "acme/app", home)
    return config
