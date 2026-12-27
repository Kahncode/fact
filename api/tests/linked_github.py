"""
A fake GitHub of several private repositories: a token sees only the issues of the repositories it was minted for.

An issue linked from one a token sees, itself out of its reach, is hidden as `hides` says: a null node, or left out of
the links but counted (`issueDependenciesSummary`). REST leaves it out and counts it; a hidden parent is a 404.
"""

import json
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx
from mirror_github import REPO, MirrorGitHub


@dataclass
class LinkedGitHub(MirrorGitHub):
    repos: dict[int, str] = field(default_factory=dict)  # issue -> its repository, when not `REPO`
    hides: Literal["null", "count"] = "null"
    reach: frozenset[str] = frozenset()  # the repositories the request's token was minted for
    asked: str = REPO  # the repository the request is about

    def repo_of(self, n: int) -> str:
        return self.repos.get(n, REPO)

    def _sees(self, n: int) -> bool:
        return self.repo_of(n) in self.reach

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.reach = frozenset(request.headers["Authorization"].removeprefix("Bearer tok-").split(","))
        parts = request.url.path.strip("/").split("/")
        self.asked = "/".join(parts[1:3])
        if request.method != "GET" and request.url.path != "/graphql":
            assert self.reach == {self.asked}  # a write's token reaches its one repository
        return super().handle(request)

    def _rest(self, n: int, f: Any) -> dict[str, Any]:  # noqa: ANN401
        return {**super()._rest(n, f), "issue_dependencies_summary": {"total_blocked_by": len(f.blocked_by)}}

    def _listing(self, request: httpx.Request) -> httpx.Response:
        listed = super()._listing(request).json()
        return httpx.Response(200, json=[i for i in listed if i["repository_url"].endswith(f"/{self.asked}")])

    def _read(self, parts: list[str]) -> httpx.Response:
        n = int(parts[4])
        if self.repo_of(n) != self.asked or not self._sees(n):
            return httpx.Response(404, json={"message": "Not Found"})
        if parts[5:] == ["dependencies", "blocked_by"]:
            seen = [b for b in self.issues[n].blocked_by if self._sees(b)]
            return httpx.Response(200, json=[self._rest(b, self.issues[b]) for b in seen])
        return super()._read(parts)

    def _found(self, n: int | None) -> httpx.Response:
        return super()._found(n if n is not None and self._sees(n) else None)

    def _ref(self, n: int) -> dict[str, Any] | None:
        return super()._ref(n) if self._sees(n) else None

    def node(self, n: int) -> dict[str, Any] | None:
        node = super().node(n) if self._sees(n) else None
        if node is None:
            return None
        if self.hides == "count":
            node["blockedBy"]["nodes"] = [b for b in node["blockedBy"]["nodes"] if b is not None]
        return {**node, "issueDependenciesSummary": {"totalBlockedBy": len(self.issues[n].blocked_by)}}

    def _graphql(self, request: httpx.Request) -> httpx.Response:
        variables = json.loads(request.content)["variables"]
        self.asked = f"{variables.get('owner')}/{variables.get('name')}"
        return super()._graphql(request)

    def _open_page(self, labels: list[str], after: str | None) -> dict[str, Any]:
        page = super()._open_page(labels, after)
        nodes = [n for n in page["nodes"] if n and n["repository"]["nameWithOwner"] == self.asked]
        return {**page, "nodes": nodes}
