"""
A fake GitHub for the task mirror tests: the REST listing and reads, the GraphQL reads and the write-backs.

PRs are read one at a time (`GET /repos/{repo}/pulls/{n}`, from `pulls`: number -> `open`, `merged` or `closed`), and
a PATCH closes one; a branch's list of open PRs is always empty.

Each issue's GraphQL node carries its history (author, the `fact:ready` label event, edits) for its trust: by default
written and labeled by `MAINTAINER`; `GET /repos/{repo}/collaborators/{login}/permission` answers `write` for
`maintainers` (`permission_status` fails it), `read` for anyone else.

The listing takes `since` (or `state=open`, the Tasks page's), pages and ETags; the REST reads are what a start reads of one issue (it, its parent,
sub-issues and blockers); GraphQL serves `nodes`, aliased `issueOrPullRequest`, one issue, and the comparison's listing
of the repository's labels and its open tasks by page; the write-backs are
labels, comments and closing; the repository's labels list none and create any.

Each write bumps the issue's `updated_at`, as GitHub does; adding a blocked-by link or a sub-issue does not.
"""

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from fact.core.github import github_client
from issues_env import BOT, MAINTAINER, AppInfo, history

REPO = "acme/app"
_ALIAS = re.compile(r'(n\d+): repository\(owner: "([^"]+)", name: "([^"]+)"\) \{ issueOrPullRequest\(number: (\d+)\)')
_LAST = {"hasNextPage": False, "endCursor": None}
START = datetime(2026, 11, 1, tzinfo=UTC)


def _created(n: int) -> str:
    """Return when issue `n` was opened: in the order of the numbers, all before `START`."""
    return (START - timedelta(days=1) + timedelta(seconds=n)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iso(minutes: int) -> str:
    return (START + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Fake:
    title: str
    labels: list[str]
    state: str = "open"
    reason: str | None = None
    body: str = ""
    updated: int = 0  # minutes after `START`
    closed: int | None = None  # when it was closed, in minutes after `START`
    parent: int | None = None
    blocked_by: list[int] = field(default_factory=list)
    author: str = MAINTAINER
    labeled_by: str | None = MAINTAINER  # who applied `fact:ready`, at minute `labeled_at`; None: no event yet
    labeled_at: int = 1
    edits: list[tuple[str, int]] = field(default_factory=list)  # (editor, minute) of each body edit
    bots: frozenset[str] = frozenset({BOT})  # the logins above that are bots


@dataclass
class MirrorGitHub:
    issues: dict[int, Fake] = field(default_factory=dict)
    page_size: int = 100
    remaining: int = 4000  # the rate budget every answer reports
    reset: timedelta = timedelta(hours=1)  # and when it resets, from now
    requests: list[tuple[str, str, int]] = field(default_factory=list)  # (method, path, status)
    comments: list[tuple[int, str]] = field(default_factory=list)
    clock: int = 100  # the minute the next write happens at
    pulls: dict[int, str] = field(default_factory=dict)  # PR number -> `open`, `merged` or `closed`
    merged_by: dict[int, dict[str, str]] = field(default_factory=dict)  # PR number -> who merged it, else a person
    maintainers: set[str] = field(default_factory=lambda: {MAINTAINER})
    permission_status: int = 200
    compared: list[int] = field(default_factory=list)  # each issue a listing of the open tasks answered

    def add(self, n: int, *labels: str, **kw: Any) -> Fake:  # noqa: ANN401
        self.issues[n] = Fake(title=f"Issue {n}", labels=list(labels), **kw)
        return self.issues[n]

    def _touch(self, n: int) -> None:
        self.clock += 1
        self.issues[n].updated = self.clock

    # REST

    def _rest(self, n: int, f: Fake) -> dict[str, Any]:
        return {
            "number": n,
            "node_id": f"I_{n}",
            "title": f.title,
            "body": f.body,
            "state": f.state,
            "state_reason": f.reason,
            "labels": [{"name": name} for name in f.labels],
            "created_at": _created(n),
            "updated_at": _iso(f.updated),
            "closed_at": None if f.closed is None else _iso(f.closed),
            "repository_url": f"https://gh.test/repos/{REPO}",
            "html_url": f"https://github.test/{REPO}/issues/{n}",
        }

    def _listing(self, request: httpx.Request) -> httpx.Response:
        params = request.url.params
        if params["state"] == "open":  # the Tasks page's listing: open issues in GitHub's default order
            found = [self._rest(n, f) for n, f in sorted(self.issues.items(), reverse=True) if f.state == "open"]
        else:
            assert params["state"] == "all"
            assert (params["sort"], params["direction"]) == ("updated", "asc")
            found = sorted(
                (self._rest(n, f) for n, f in self.issues.items()), key=lambda i: (i["updated_at"], i["number"])
            )
        since = datetime.fromisoformat(params["since"]) if "since" in params else None
        found = [i for i in found if since is None or datetime.fromisoformat(i["updated_at"]) >= since]
        page = int(params.get("page", "1"))
        items = found[(page - 1) * self.page_size : page * self.page_size]
        body = json.dumps(items).encode()
        etag = '"' + hashlib.sha256(str(request.url).encode() + body).hexdigest()[:16] + '"'
        if request.headers.get("If-None-Match") == etag:
            return httpx.Response(304)
        headers = {"ETag": etag}
        if page * self.page_size < len(found):
            next_url = request.url.copy_set_param("page", str(page + 1))
            headers["Link"] = f'<{next_url}>; rel="next"'
        return httpx.Response(200, content=body, headers=headers)

    def _read(self, parts: list[str]) -> httpx.Response:
        n = int(parts[4])
        if n not in self.issues:
            return httpx.Response(404, json={"message": "Not Found"})
        rest, children = parts[5:], [c for c, child in sorted(self.issues.items()) if child.parent == n]
        if rest == ["parent"]:
            parent = self.issues[n].parent
            return self._found(parent)
        if rest == ["sub_issues"]:
            return httpx.Response(200, json=[self._rest(c, self.issues[c]) for c in children])
        if rest == ["comments"]:  # what fact posted, by the App's bot user
            bot = {"login": f"{BOT}[bot]", "type": "Bot"}
            return httpx.Response(200, json=[{"body": body, "user": bot} for c, body in self.comments if c == n])
        if rest == ["dependencies", "blocked_by"]:
            blockers = [b for b in self.issues[n].blocked_by if b in self.issues]
            return httpx.Response(200, json=[self._rest(b, self.issues[b]) for b in blockers])
        return httpx.Response(
            200, json={**self._rest(n, self.issues[n]), "sub_issues_summary": {"total": len(children)}}
        )

    def _pulls(self, request: httpx.Request, parts: list[str]) -> httpx.Response:
        """Answer a branch's open PRs (none listed), or one PR, which a PATCH closes."""
        if len(parts) == 4:  # noqa: PLR2004 - `/repos/{owner}/{repo}/pulls`
            return httpx.Response(200, json=[])
        n = int(parts[4])
        if request.method == "PATCH" and n in self.pulls:
            self.pulls[n] = json.loads(request.content).get("state", self.pulls[n])
        return self._pull(n)

    def _pull(self, n: int) -> httpx.Response:
        if n not in self.pulls:
            return httpx.Response(404, json={"message": "Not Found"})
        merged = self.pulls[n] == "merged"
        state = "open" if self.pulls[n] == "open" else "closed"
        merged_by = self.merged_by.get(n, {"login": MAINTAINER, "type": "User"}) if merged else None
        return httpx.Response(200, json={"number": n, "state": state, "merged": merged, "merged_by": merged_by})

    def _found(self, n: int | None) -> httpx.Response:
        if n is None or n not in self.issues:
            return httpx.Response(404, json={"message": "Not Found"})
        return httpx.Response(200, json=self._rest(n, self.issues[n]))

    def _write(self, request: httpx.Request, parts: list[str]) -> httpx.Response:
        n = int(parts[4])
        if n not in self.issues:
            return httpx.Response(404, json={"message": "Not Found"})
        issue = self.issues[n]
        if parts[5:] == ["labels"] and request.method == "POST":
            issue.labels += [x for x in json.loads(request.content)["labels"] if x not in issue.labels]
        elif parts[5:6] == ["labels"] and request.method == "DELETE":
            if parts[6] not in issue.labels:
                return httpx.Response(404, json={"message": "Label does not exist"})
            issue.labels.remove(parts[6])
        elif parts[5:] == ["comments"]:
            self.comments.append((n, json.loads(request.content)["body"]))
        elif request.method == "PATCH":
            change = json.loads(request.content)
            issue.state, issue.reason = change.get("state", issue.state), change.get("state_reason", issue.reason)
        self._touch(n)
        return httpx.Response(200, json=self._rest(n, issue))

    # GraphQL

    def _ref(self, n: int) -> dict[str, Any] | None:
        f = self.issues.get(n)
        if f is None:
            return None
        return {
            "id": f"I_{n}",
            "number": n,
            "state": f.state.upper(),
            "stateReason": f.reason.upper() if f.reason else None,
            "repository": {"nameWithOwner": REPO},
        }

    def node(self, n: int) -> dict[str, Any] | None:
        f = self.issues.get(n)
        if f is None:
            return None
        subs = [c for c, child in sorted(self.issues.items()) if child.parent == n]
        return {
            "__typename": "Issue",
            **(self._ref(n) or {}),
            "title": f.title,
            "body": f.body,
            "createdAt": _created(n),
            "updatedAt": _iso(f.updated),
            "closedAt": None if f.closed is None else _iso(f.closed),
            "labels": {"nodes": [{"name": name} for name in f.labels]},
            "parent": self._ref(f.parent) if f.parent else None,
            "subIssues": {"nodes": [self._ref(c) for c in subs]},
            "blockedBy": {"nodes": [self._ref(b) for b in f.blocked_by if b in self.issues]},
            **history(f.author, f.labeled_by, f.edits, f.bots, f.labeled_at),
        }

    def _open_page(self, labels: list[str], after: str | None) -> dict[str, Any]:
        """Return a page of the open issues with one of `labels`, the oldest first; its cursor is the last number."""
        numbers = [n for n, f in sorted(self.issues.items()) if f.state == "open" and set(labels) & set(f.labels)]
        numbers = [n for n in numbers if n > int(after or 0)]
        page = numbers[: self.page_size]
        more = {"hasNextPage": True, "endCursor": str(page[-1])} if len(numbers) > len(page) else _LAST
        self.compared += page
        return {"nodes": [self.node(n) for n in page], "pageInfo": more}

    def _graphql(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        query, variables = body["query"], body["variables"]
        data: dict[str, Any] = {}
        if "labels(first: 100, after: $after)" in query:
            names = sorted({name for f in self.issues.values() for name in f.labels})
            data["repository"] = {"labels": {"nodes": [{"name": name} for name in names], "pageInfo": _LAST}}
        elif "states: OPEN" in query:
            data["repository"] = {"issues": self._open_page(variables["labels"], variables["after"])}
        elif "issue(number: $number)" in query:  # a start's read of one issue's history
            data["repository"] = {"issue": self.node(variables["number"])}
        elif "$number" in query:
            data["repository"] = {"issueOrPullRequest": self.node(variables["number"])}
        else:
            data["nodes"] = [self.node(int(i.removeprefix("I_"))) for i in variables["ids"]]
            for alias, _owner, _name, number in _ALIAS.findall(query):
                data[alias] = {"issueOrPullRequest": self.node(int(number))}
        gone = [{"type": "NOT_FOUND", "message": "gone"}] if None in data.get("nodes", []) else []
        return httpx.Response(200, json={"data": data, "errors": gone}, headers=self._limits("graphql"))

    def _limits(self, resource: str) -> dict[str, str]:
        reset = int((datetime.now(UTC) + self.reset).timestamp())
        return {
            "X-RateLimit-Resource": resource,
            "X-RateLimit-Remaining": str(self.remaining),
            "X-RateLimit-Reset": str(reset),
        }

    def _permission(self, login: str) -> httpx.Response:
        if self.permission_status != 200:  # noqa: PLR2004 - HTTP OK
            return httpx.Response(self.permission_status, json={"message": "unavailable"})
        return httpx.Response(200, json={"permission": "write" if login in self.maintainers else "read"})

    def handle(self, request: httpx.Request) -> httpx.Response:
        parts = request.url.path.strip("/").split("/")
        if request.url.path != "/graphql" and (len(parts) < 4 or parts[3] in {"git", "commits"}):  # noqa: PLR2004
            return httpx.Response(404, json={"message": "Not Found"})  # a default branch's checks: none served
        if parts[3:4] == ["collaborators"]:
            response = self._permission(parts[4])
        elif request.url.path == "/graphql":
            response = self._graphql(request)
        elif "/contents/" in request.url.path:  # no repository serves files: a home without a checkout is unread
            response = httpx.Response(404, json={"message": "Not Found"})
        elif parts[3:] == ["labels"]:  # the repository's labels: none yet, each created as asked (activation's sync)
            response = httpx.Response(201, json={}) if request.method == "POST" else httpx.Response(200, json=[])
        else:
            if parts[3:] == ["issues"] and request.method == "GET":
                response = self._listing(request)
            elif parts[3] == "pulls":
                response = self._pulls(request, parts)
            elif request.method == "GET":
                response = self._read(parts)
            else:
                response = self._write(request, parts)
            if response.status_code != httpx.codes.NOT_MODIFIED:
                response.headers.update(self._limits("core"))
        self.requests.append((request.method, request.url.path, response.status_code))
        return response

    def paths(self, method: str, path: str) -> list[int]:
        """Statuses of the requests made so far to `method path`."""
        return [status for m, p, status in self.requests if (m, p) == (method, path)]


@dataclass(frozen=True)
class _Token:
    token: str


@dataclass
class FakeApp:
    github: MirrorGitHub

    async def installation_token(self, full_name: str) -> _Token:
        return _Token(f"tok-{full_name}")

    async def app_info(self) -> AppInfo:
        return AppInfo()

    def api_client(self, token: str | None) -> httpx.AsyncClient:
        return github_client(token, api_url="https://gh.test", transport=httpx.MockTransport(self.github.handle))
