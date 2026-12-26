"""
GitHub as the seeded API's GitHub App sees it (`scripts/seeded_api.py`): a few repositories of `example`, in memory.

The App is a real `GitHubApp` with a throwaway key over an `httpx.MockTransport`, so onboarding runs the API's own
code: `example/demo` is the seeded project's home, `example/shop` can be registered, `example/no-config` has no
`.fact/project.yaml` and `example/broken` an invalid one; `example/vault` is the private project `vault`'s home and
`example/empty` the home of `empty`, which has nothing in it.

`example/demo` also has issues, its tasks (`ISSUES`): #1 ready, #2 blocked by #3 and held for a person, #3 planned, #4
a human task, due (`fact.api.human_tasks`), #5 done by a run of the history (`seeded_history.py`); their reads are the REST ones a task's page and a start make, and adding or
removing a label changes the issue (Mark ready), as closing it does (Done on #4, Drop). Its GraphQL
(`seeded_graphql.py`) answers the history a start reads for the issue's trust and the mirror's read after each write:
every issue written and marked ready by `MAINTAINER`, a maintainer of `example/demo`. So `mirror_tasks` writes them
into the task mirror as the task sync would, trusted, for the Tasks page's list.
"""

import json
from datetime import UTC, datetime, timedelta
from functools import cache
from typing import Any
from urllib.parse import unquote

import httpx
import seeded_roles
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fact.api.human_tasks import notify_due
from fact.api.mirror.derived import refresh
from fact.core.github import GitHubApp
from fact.core.github import app as github_app
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks.github_fields import priority, work_type
from seeded_graphql import MAINTAINER, graphql_answer
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

OWNER = "example"
INSTALLATION = {"id": 1, "account": {"login": OWNER}, "permissions": {"contents": "write", "pull_requests": "write"}}
APP = {"id": 1, "slug": "fact-seeded", "name": "fact (seeded)"}
SHOP_YAML = f"""name: shop
fact: ">=0.0.0"
repositories:
  - full_name: {OWNER}/shop
    role: app
task_source:
  type: github
  repo: {OWNER}/shop
"""

# `empty`, a project with nothing in it, for its tabs' empty states (`seeded_api.py`)
EMPTY_YAML = f"""name: empty
fact: ">=0.0.0"
repositories:
  - full_name: {OWNER}/empty
    role: app
task_source:
  type: github
  repo: {OWNER}/empty
"""

TASKS_REPO = f"{OWNER}/demo"
DONE_ISSUE = 5  # closed as completed, the only one: `seeded_history.py` has its run
HEAD_SHA = "5f0e9d8c7b6a5f4e3d2c1b0a9f8e7d6c5b4a3921"  # every repository's default branch head and merge base
TASK_BODY = """Show the project's open tasks in the UI, with a page for each one.

Rows link to the **tracker**; everything else stays there.

## Acceptance criteria

- [ ] The list shows each task's state
- [ ] A task's page starts a run
"""
HUMAN_BODY = """## Goal

The settings form saves through the payments service, which needs its API key: without it every save fails.

## Do

1. Open the repository's Settings, then Secrets and variables, then Actions.
2. Add the secret `PAYMENTS_API_KEY` with the key from the payments dashboard.

## Acceptance criteria

- [ ] `PAYMENTS_API_KEY` is listed under the repository's Actions secrets
"""


def _issues() -> dict[int, dict[str, Any]]:
    """Return the demo project's issues: number -> its fields as GitHub's REST API returns them, plus what blocks it."""
    issues = {
        1: ("Show the tasks page", ["fact:ready", "type:feature", "complexity:standard"], TASK_BODY, []),
        2: (
            "Wire the settings form",
            ["fact:ready", "fact:needs-human", "type:feature", "priority:high"],
            "Save the form.",
            [3],
        ),
        3: ("Pick a form library", ["fact:planned", "type:chore", "complexity:trivial"], "Compare two.", []),
        4: ("Add the payments API key", ["type:human", "fact:needs-human"], HUMAN_BODY, []),
        DONE_ISSUE: ("Remember the last tab", ["type:feature", "complexity:trivial"], "Open on the last tab.", []),
    }
    return {
        n: {
            "number": n,
            "title": title,
            "body": body,
            "state": "closed" if n == DONE_ISSUE else "open",
            "state_reason": "completed" if n == DONE_ISSUE else None,
            "labels": [{"name": name} for name in labels],
            "html_url": f"https://github.com/{TASKS_REPO}/issues/{n}",
            "repository_url": f"https://api.github.com/repos/{TASKS_REPO}",
            "sub_issues_summary": {"total": 0},
            "blocked_by": blocked_by,
            "updated_at": datetime.now(UTC).isoformat(),
        }
        for n, (title, labels, body, blocked_by) in issues.items()
    }


def _rest(issue: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in issue.items() if k != "blocked_by"}


def _issue_read(issue: dict[str, Any], rest: list[str], issues: dict[int, dict[str, Any]]) -> httpx.Response:
    if rest == ["dependencies", "blocked_by"]:
        return httpx.Response(200, json=[_rest(issues[b]) for b in issue["blocked_by"]])
    if rest == ["sub_issues"]:
        return httpx.Response(200, json=[])
    return httpx.Response(200, json=_rest(issue)) if not rest else _not_found()  # no parent


def _label_write(request: httpx.Request, issue: dict[str, Any], rest: list[str]) -> httpx.Response:
    names = [label["name"] for label in issue["labels"]]
    if not rest and request.method == "PATCH":  # Done on a human task, Drop: the issue closes
        change = json.loads(request.content)
        issue["state"], issue["state_reason"] = change.get("state", "open"), change.get("state_reason")
        issue["updated_at"] = datetime.now(UTC).isoformat()
        return httpx.Response(200, json=_rest(issue))
    if rest == ["comments"] and request.method == "POST":  # Drop's comment
        return httpx.Response(201, json={"id": 1})
    if rest == ["labels"] and request.method == "POST":
        names += [n for n in json.loads(request.content)["labels"] if n not in names]
    elif rest[:1] == ["labels"] and request.method == "DELETE" and unquote("/".join(rest[1:])) in names:
        names.remove(unquote("/".join(rest[1:])))
    else:
        return _not_found()
    issue["labels"] = [{"name": n} for n in names]
    issue["updated_at"] = datetime.now(UTC).isoformat()
    return httpx.Response(200, json=issue["labels"])


def _issue_answer(request: httpx.Request, issues: dict[int, dict[str, Any]]) -> httpx.Response:
    """Answer `/repos/example/demo/issues...`: the open listing, one issue, its parent, blockers, sub-issues, labels."""
    parts = request.url.path.split("/")[5:]  # after /repos/example/demo/issues
    if not parts:
        return httpx.Response(
            200, json=[_rest(i) for _, i in sorted(issues.items(), reverse=True) if i["state"] == "open"]
        )
    issue = issues.get(int(parts[0])) if parts[0].isdigit() else None
    if issue is None:
        return _not_found()
    if request.method == "GET":
        return _issue_read(issue, parts[1:], issues)
    return _label_write(request, issue, parts[1:])


def _permission(path: str) -> httpx.Response:
    login = path.rsplit("/", 2)[-2]
    return httpx.Response(200, json={"permission": "write" if login == MAINTAINER else "read"})


def _trust_answer(request: httpx.Request, issues: dict[int, dict[str, Any]]) -> httpx.Response | None:
    """Answer what a start reads for an issue's trust: its history, and who maintains the repository."""
    if request.url.path == "/graphql":
        return graphql_answer(request, TASKS_REPO, issues)
    if request.url.path.startswith(f"/repos/{TASKS_REPO}/collaborators/"):
        return _permission(request.url.path)
    return None


def _project_files(demo_yaml: str) -> dict[str, str | None]:
    """Each repository the App reaches, with its `.fact/project.yaml` (None: it has none)."""
    return {
        f"{OWNER}/demo": demo_yaml,
        f"{OWNER}/shop": SHOP_YAML,
        f"{OWNER}/no-config": None,
        f"{OWNER}/broken": "name: [broken\n",
        f"{OWNER}/widgets": None,  # the home of `widgets`, onboarding (`seeded_onboarding.py`)
        f"{OWNER}/empty": EMPTY_YAML,  # the home of `empty`, no task, run or notification (`seeded_api.py`)
        seeded_roles.HOME: seeded_roles.PROJECT_YAML,  # the home of `vault`, private (`seeded_roles.py`)
    }


@cache
def _private_key() -> str:
    """Return the App's key, made once: it takes a tenth of a second, and each reset installs the App again."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return pem.decode()


def _not_found() -> httpx.Response:
    return httpx.Response(404, json={"message": "Not Found"})


def _app_answer(path: str, files: dict[str, str | None]) -> httpx.Response | None:
    """Answer the App-level routes: the App, its installation, a token, the repositories it reaches."""
    expires = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    answers = {
        "/app": (200, APP),
        "/app/installations": (200, [INSTALLATION]),
        "/app/installations/1/access_tokens": (201, {"token": "seeded-token", "expires_at": expires}),
        "/installation/repositories": (200, {"repositories": [{"full_name": name} for name in files]}),
    }
    if path not in answers:
        return None
    status, body = answers[path]
    return httpx.Response(status, json=body)


def _repo_answer(path: str, repo: str, files: dict[str, str | None]) -> httpx.Response:
    """Answer a route under one repository: its installation, its open PRs (none), a commit, `.fact/project.yaml`."""
    if path == f"/repos/{repo}/installation":
        return httpx.Response(200, json=INSTALLATION)
    if path == f"/repos/{repo}/pulls":  # a planning draft's Discard: no work branch has an open PR
        return httpx.Response(200, json=[])
    if path.startswith(f"/repos/{repo}/commits/"):  # a copied benchmark task's base: the default branch's head
        return httpx.Response(200, json={"sha": HEAD_SHA})
    if path.startswith(f"/repos/{repo}/compare/"):  # or its PR head's merge base with the default branch
        return httpx.Response(200, json={"merge_base_commit": {"sha": HEAD_SHA}})
    text = files[repo] if path == f"/repos/{repo}/contents/.fact/project.yaml" else None
    return _not_found() if text is None else httpx.Response(200, text=text)


def _handler(files: dict[str, str | None]) -> httpx.MockTransport:
    issues = _issues()

    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if (answer := _app_answer(path, files) or _trust_answer(request, issues)) is not None:
            return answer
        if path == f"/repos/{TASKS_REPO}/issues" or path.startswith(f"/repos/{TASKS_REPO}/issues/"):
            return _issue_answer(request, issues)
        if path in {f"/repos/{name}" for name in files}:  # a home's metadata, as New project and Make public read it
            meta = {"full_name": path.removeprefix("/repos/"), "default_branch": "main", "private": False}
            return httpx.Response(200, json=meta)
        repo = next((name for name in files if path.startswith(f"/repos/{name}/")), None)
        if repo is None:
            return _not_found()
        return _repo_answer(path, repo, files)

    return httpx.MockTransport(handle)


def install(demo_yaml: str) -> None:
    """Make every `github_app.shared_app(...)` of this process the seeded App."""
    app = GitHubApp(
        APP["id"], _private_key(), api_url="https://github.seeded", transport=_handler(_project_files(demo_yaml))
    )
    github_app.shared_app = lambda _settings=None: app


async def mirror_tasks(sessions: async_sessionmaker[AsyncSession], project: str) -> None:
    """Write the demo issues into the task mirror as the task sync would, with their body and what blocks each one."""
    now = datetime.now(UTC)
    async with sessions() as session:
        for number, issue in _issues().items():
            labels = [label["name"] for label in issue["labels"]]
            session.add(
                MirroredTask(
                    key=f"gh:{TASKS_REPO}#{number}",
                    project=project,
                    repo=TASKS_REPO,
                    title=issue["title"],
                    body=issue["body"],  # a reader who may not write is shown the task from the mirror only
                    state=issue["state"],
                    close_reason=issue["state_reason"],
                    closed_at=now if issue["state"] == "closed" else None,
                    labels=labels,
                    priority=priority(labels),
                    work_type=work_type(labels),
                    blockers=[f"gh:{TASKS_REPO}#{b}" for b in issue["blocked_by"]],
                    updated_at=now,
                    synced_at=now,
                    relations_synced_at=now,
                    trust="trusted",  # `MAINTAINER` wrote and marked each one
                )
            )
        keys = [f"gh:{TASKS_REPO}#{number}" for number in _issues()]
        # #4 is due: its `task_held` brings it to the Inbox
        await notify_due(session, now, await refresh(session, keys))
        await session.commit()
