"""
The mirror's GraphQL reads: one task with its relations (hydrate), and batches of mirrored rows (the hydrate phase).

A row with a node id is read through `nodes(ids: [...])`; one without (a `Depends on` reference never read yet) by
its repository and number, as an aliased `issueOrPullRequest`. A node GitHub answers null (`NOT_FOUND`) is gone: a
deleted issue, or one the App can no longer see. A repository GitHub answers null for is not an issue gone: `read_one`
raises `GitHubNotFoundError`, so a renamed or unreachable repository never reads as its issues deleted. Any other GraphQL
error raises `GitHubError`.
"""

import json
from dataclasses import dataclass
from typing import Any

import httpx
from fact.api.mirror.issue import Issue, from_graphql
from fact.core.github import GitHubError, GitHubNotFoundError
from fact.core.github.app_models import split_full_name
from fact.core.tasks import parse_key
from fact.core.tasks.issue_trust import HISTORY_FIELDS

BATCH = 100  # GitHub's most ids in one `nodes` call
_REF = "id number state stateReason repository { nameWithOwner }"
FRAGMENTS = f"""
fragment Ref on Issue {{ {_REF} }}
fragment Item on Node {{
  __typename
  ... on Issue {{
    id number title state stateReason createdAt updatedAt closedAt body
    repository {{ nameWithOwner }}
    labels(first: 100) {{ nodes {{ name }} }}
    parent {{ ...Ref }}
    subIssues(first: 100) {{ nodes {{ ...Ref }} }}
    blockedBy(first: 100) {{ nodes {{ ...Ref }} }}
    {HISTORY_FIELDS}
  }}
  ... on PullRequest {{ id number title state merged updatedAt closedAt repository {{ nameWithOwner }} }}
}}"""
ONE_QUERY = (
    "query($owner: String!, $name: String!, $number: Int!) {\n"
    "  repository(owner: $owner, name: $name) { issueOrPullRequest(number: $number) { ...Item } }\n"
    "}" + FRAGMENTS
)


@dataclass(frozen=True)
class Wanted:
    """A row to read: by node id when it has one, else by its key's repository and number."""

    key: str
    node_id: str | None


async def _post(client: httpx.AsyncClient, query: str, variables: dict[str, Any]) -> dict[str, Any]:
    body = (await client.post("/graphql", json={"query": query, "variables": variables})).json()
    errors = [e for e in body.get("errors") or [] if e.get("type") != "NOT_FOUND"]
    if errors:
        raise GitHubError(f"GitHub GraphQL failed: {errors[0].get('message', '')}"[:300])
    return body.get("data") or {}


def _issue(node: dict[str, Any] | None) -> Issue | None:
    return from_graphql(node) if node and node.get("__typename") in {"Issue", "PullRequest"} else None


async def read_one(client: httpx.AsyncClient, key: str) -> Issue | None:
    """Read issue `key` with its relations in one query; None when its repository has no such issue."""
    parsed = parse_key(key)
    assert parsed.repo is not None  # noqa: S101 - callers pass `gh:` keys
    owner, name = split_full_name(parsed.repo)
    data = await _post(client, ONE_QUERY, {"owner": owner, "name": name, "number": int(parsed.id)})
    if (repository := data.get("repository")) is None:  # not the issue gone: the repository is, to this token
        msg = f"GitHub cannot see {parsed.repo}: it may be renamed, moved or no longer installed"
        raise GitHubNotFoundError(msg)
    return _issue(repository.get("issueOrPullRequest"))


def batch_query(wanted: list[Wanted]) -> tuple[str, dict[str, Any]]:
    """Return the query reading `wanted` (at most `BATCH`) and its variables; `n<i>` aliases read by number."""
    lookups = []
    for i, w in enumerate(wanted):
        if w.node_id:
            continue
        parsed = parse_key(w.key)
        owner, name = split_full_name(parsed.repo or "")
        lookups.append(
            f"  n{i}: repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) "
            f"{{ issueOrPullRequest(number: {int(parsed.id)}) {{ ...Item }} }}"
        )
    query = "query($ids: [ID!]!) {\n  nodes(ids: $ids) { ...Item }\n" + "\n".join(lookups) + "\n}" + FRAGMENTS
    return query, {"ids": [w.node_id for w in wanted if w.node_id]}


async def read_batch(client: httpx.AsyncClient, wanted: list[Wanted]) -> dict[str, Issue | None]:
    """Read `wanted` in one query; map each one's key (lower-cased) to its issue, or None when it is gone."""
    query, variables = batch_query(wanted)
    data = await _post(client, query, variables)
    by_id = iter(data.get("nodes") or [])
    found: dict[str, Issue | None] = {}
    for i, w in enumerate(wanted):
        node = next(by_id, None) if w.node_id else ((data.get(f"n{i}") or {}).get("issueOrPullRequest"))
        found[w.key.lower()] = _issue(node)
    return found
