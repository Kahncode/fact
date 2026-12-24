"""
The seeded GitHub's GraphQL (`scripts/seeded_github.py`): the two reads of one of `example/demo`'s issues.

A start reads the issue's history for its trust (`fact.core.tasks.issue_trust`), the mirror reads the issue whole
(`fact.api.mirror.graphql.read_one`) after each of fact's writes: without the second, an edited label would be stored on
the issue and never shown on the task's page, which reads the mirror. `MAINTAINER` wrote every issue and marked it ready.
"""

import json
from typing import Any

import httpx

MAINTAINER = "seeded-maintainer"
CREATED = "2026-11-01T00:00:00Z"


def _history() -> dict[str, Any]:
    actor = {"__typename": "User", "login": MAINTAINER}
    ready = {"__typename": "LabeledEvent", "createdAt": CREATED, "actor": actor, "label": {"name": "fact:ready"}}
    return {
        "author": actor,
        "timelineItems": {"nodes": [ready]},
        "userContentEdits": {"totalCount": 0, "nodes": []},
    }


def _ref(issue: dict[str, Any], repo: str) -> dict[str, Any]:
    return {
        "id": f"I_seeded_{issue['number']}",
        "number": issue["number"],
        "state": issue["state"].upper(),
        "stateReason": issue["state_reason"].upper() if issue["state_reason"] else None,
        "repository": {"nameWithOwner": repo},
    }


def _whole(issue: dict[str, Any], repo: str, issues: dict[int, dict[str, Any]]) -> dict[str, Any]:
    """Return the issue as the mirror's `Item` fragment selects it, its relations and history with it."""
    return {
        **_ref(issue, repo),
        **_history(),
        "__typename": "Issue",
        "title": issue["title"],
        "body": issue["body"],
        "createdAt": CREATED,
        "updatedAt": issue["updated_at"],
        "closedAt": issue["updated_at"] if issue["state"] == "closed" else None,
        "labels": {"nodes": issue["labels"]},
        "parent": None,
        "subIssues": {"nodes": []},
        "blockedBy": {"nodes": [_ref(issues[b], repo) for b in issue["blocked_by"]]},
    }


def graphql_answer(request: httpx.Request, repo: str, issues: dict[int, dict[str, Any]]) -> httpx.Response:
    """Answer a read of one issue of `repo`, null for one it does not have; any other query is a 404."""
    body = json.loads(request.content)
    query, issue = body["query"], issues.get(body["variables"].get("number"))
    if "issueOrPullRequest(number: $number)" in query:
        found = {"issueOrPullRequest": _whole(issue, repo, issues) if issue else None}
    elif "issue(number: $number)" in query:
        found = {"issue": _history() if issue else None}
    else:
        return httpx.Response(404, json={"message": "Not Found"})
    return httpx.Response(200, json={"data": {"repository": found}})
