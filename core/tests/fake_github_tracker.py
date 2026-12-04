"""
A stateful fake GitHub (`httpx.MockTransport`) for one repository's issues, as applying a proposal writes them.

It creates issues (number and database id counting up), lists them by label, edits them, keeps their labels, native
status (set through GraphQL), parent and blocked-by links, and comments. `fail` holds a predicate on the request: the first request
it matches answers 500 once, for a partial failure.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx
from fact.core.github import AppInfo, github_client
from fact.core.tasks import GitHubIssuesSource

REPO = "acme/app"
SLUG = "fact"
BOT = {"login": f"{SLUG}[bot]", "type": "Bot"}  # the App's bot user, which creates every issue and comment here
STATUSES = ["Backlog", "Todo", "In progress", "In review", "Done", "Not planned", "Duplicate"]


@dataclass
class FakeTracker:
    issues: dict[int, dict] = field(default_factory=dict)
    parents: dict[int, int] = field(default_factory=dict)  # sub-issue number -> parent number
    blockers: dict[int, list[int]] = field(default_factory=dict)  # issue number -> its blockers' numbers
    comments: dict[int, list[str]] = field(default_factory=dict)  # issue number -> its comments' bodies
    fail: Callable[[httpx.Request], bool] | None = None
    creates: int = 0

    def add(self, title: str, labels: tuple[str, ...] = (), body: str = "", user: dict | None = None) -> int:
        number = len(self.issues) + 1
        self.issues[number] = {
            "number": number,
            "id": 1000 + number,
            "node_id": f"I_{number}",
            "title": title,
            "body": body,
            "state": "open",
            "labels": [{"name": name} for name in labels],
            "repository_url": f"https://api.github.com/repos/{REPO}",
            "status": None,
            "user": user or BOT,
        }
        return number

    def labels(self, number: int) -> set[str]:
        return {label["name"] for label in self.issues[number]["labels"]}

    def status(self, number: int) -> str | None:
        return (self.issues[number]["status"] or {}).get("name")

    def handle(self, request: httpx.Request) -> httpx.Response:
        if self.fail is not None and self.fail(request):
            self.fail = None
            return httpx.Response(500, json={"message": "Server Error"})
        payload = json.loads(request.content) if request.content else {}
        if request.url.path == "/graphql":
            return self._graphql(payload)
        rest = request.url.path.strip("/").split("/")[4:]  # repos, owner, repo, issues, ...
        if not rest:
            return self._create(payload) if request.method == "POST" else self._listing(request)
        number = int(rest[0])
        if number not in self.issues:
            return httpx.Response(404, json={"message": "Not Found"})
        return self._issue_route(request.method, number, rest[1:], payload)

    def _issue_route(self, method: str, number: int, rest: list[str], payload: dict) -> httpx.Response:  # noqa: PLR0911
        if rest[:1] in (["parent"], ["sub_issues"], ["dependencies"]):
            return self._link_route(method, number, rest, payload)
        issue = self.issues[number]
        match rest, method:
            case [], "GET":
                return httpx.Response(200, json=issue)
            case [], "PATCH":
                issue.update(payload)
                return httpx.Response(200, json=issue)
            case ["comments"], "GET":
                return httpx.Response(200, json=[{"user": BOT, "body": body} for body in self.comments.get(number, [])])
            case ["comments"], "POST":
                self.comments.setdefault(number, []).append(payload["body"])
                return httpx.Response(201, json={"body": payload["body"]})
            case ["labels"], "POST":
                issue["labels"] += [{"name": n} for n in payload["labels"] if n not in self.labels(number)]
                return httpx.Response(200, json=issue["labels"])
            case ["labels", name], "DELETE":
                if name not in self.labels(number):
                    return httpx.Response(404, json={"message": "Label does not exist"})
                issue["labels"] = [label for label in issue["labels"] if label["name"] != name]
                return httpx.Response(200, json=issue["labels"])
        return httpx.Response(404, json={"message": "Not Found"})

    def _link_route(self, method: str, number: int, rest: list[str], payload: dict) -> httpx.Response:  # noqa: PLR0911
        issue = self.issues[number]
        match rest, method:
            case ["parent"], "GET":
                parent = self.parents.get(number)
                return httpx.Response(200, json=self.issues[parent]) if parent else httpx.Response(404, json={})
            case ["sub_issues"], "POST":
                child = next(n for n, i in self.issues.items() if i["id"] == payload["sub_issue_id"])
                if child in self.parents and not payload.get("replace_parent"):
                    return httpx.Response(422, json={"message": "already has a parent"})
                self.parents[child] = number
                return httpx.Response(201, json=issue)
            case ["dependencies", "blocked_by"], "GET":
                return httpx.Response(200, json=[self.issues[n] for n in self.blockers.get(number, [])])
            case ["dependencies", "blocked_by"], "POST":
                blocker = next(n for n, i in self.issues.items() if i["id"] == payload["issue_id"])
                if blocker in self.blockers.get(number, []):
                    return httpx.Response(422, json={"message": "already blocked by it"})
                self.blockers.setdefault(number, []).append(blocker)
                return httpx.Response(201, json=issue)
        return httpx.Response(404, json={"message": "Not Found"})

    def _create(self, payload: dict) -> httpx.Response:
        self.creates += 1
        number = self.add(payload["title"], tuple(payload.get("labels", ())), payload.get("body", ""))
        return httpx.Response(201, json=self.issues[number])

    def _listing(self, request: httpx.Request) -> httpx.Response:
        assert request.url.params["state"] == "all"
        wanted = request.url.params["labels"]
        found = [i for n, i in sorted(self.issues.items()) if wanted in self.labels(n)]
        return httpx.Response(200, json=found)

    def _graphql(self, payload: dict) -> httpx.Response:
        if "planningStatuses" in payload["query"]:
            nodes = [{"id": f"S_{name}", "name": name} for name in STATUSES]
            return httpx.Response(200, json={"data": {"repository": {"planningStatuses": {"nodes": nodes}}}})
        number = int(payload["variables"]["issueId"].removeprefix("I_"))
        self.issues[number]["status"] = {"name": payload["variables"]["statusId"].removeprefix("S_")}
        return httpx.Response(200, json={"data": {"setIssueStatus": {"clientMutationId": None}}})


@dataclass(frozen=True)
class _Token:
    token: str


@dataclass
class _App:
    tracker: FakeTracker

    async def app_info(self) -> AppInfo:
        return AppInfo(id=1, slug=SLUG, name=SLUG)

    async def installation_token(self, full_name: str) -> _Token:
        return _Token(f"tok-{full_name}")

    def api_client(self, token: str | None) -> httpx.AsyncClient:
        return github_client(token, api_url="https://gh.test", transport=httpx.MockTransport(self.tracker.handle))


def source(tracker: FakeTracker) -> GitHubIssuesSource:
    """Return a fresh source on the tracker, as each Apply (each activity attempt) makes one."""
    return GitHubIssuesSource(REPO, _App(tracker))  # type: ignore[arg-type]
