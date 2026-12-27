"""
The mirror's GraphQL reads, each with the issues' relations: one task, a batch, and a repository's open tasks by page.

The client's token decides which linked issues GitHub shows (`GitHubApp.links_token`); `fact.api.mirror.issue` tells when
one is hidden.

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
from fact.api.mirror.issue import Issue, from_graphql, names_task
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
    blockedBy(first: 100) {{ nodes {{ ...Ref }} pageInfo {{ hasNextPage }} }}
    issueDependenciesSummary {{ totalBlockedBy }}
    {HISTORY_FIELDS}
  }}
  ... on PullRequest {{ id number title state merged updatedAt closedAt repository {{ nameWithOwner }} }}
}}"""
ONE_QUERY = (
    "query($owner: String!, $name: String!, $number: Int!) {\n"
    "  repository(owner: $owner, name: $name) { issueOrPullRequest(number: $number) { ...Item } }\n"
    "}" + FRAGMENTS
)
_REPOSITORY = "repository(owner: $owner, name: $name)"
_PAGE = "pageInfo { hasNextPage endCursor }"
LABELS_QUERY = (
    "query($owner: String!, $name: String!, $after: String) {\n"
    f"  {_REPOSITORY} {{ labels(first: 100, after: $after) {{ nodes {{ name }} {_PAGE} }} }}\n"
    "}"
)
# an issue with any of the labels; the oldest first, so an issue opened or closed meanwhile moves no page
OPEN_QUERY = (
    "query($owner: String!, $name: String!, $labels: [String!], $after: String) {\n"
    f"  {_REPOSITORY} {{ issues(first: {BATCH}, after: $after, states: OPEN, labels: $labels, "
    f"orderBy: {{field: CREATED_AT, direction: ASC}}) {{ nodes {{ ...Item }} {_PAGE} }} }}\n"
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
    repository = await _repository(client, ONE_QUERY, parsed.repo, number=int(parsed.id))
    return _issue(repository.get("issueOrPullRequest"))


async def _repository(client: httpx.AsyncClient, query: str, repo: str, **variables: object) -> dict[str, Any]:
    owner, name = split_full_name(repo)
    data = await _post(client, query, {"owner": owner, "name": name, **variables})
    if (repository := data.get("repository")) is None:  # not its issues gone: the repository is, to this token
        msg = f"GitHub cannot see {repo}: it may be renamed, moved or no longer installed"
        raise GitHubNotFoundError(msg)
    return repository


async def task_labels(client: httpx.AsyncClient, repo: str) -> list[str]:
    """Return the names of the repository's `fact:*` labels."""
    names, after = list[str](), None
    while True:
        page = (await _repository(client, LABELS_QUERY, repo, after=after))["labels"]
        names += [str(node["name"]) for node in page["nodes"] if node and names_task([str(node["name"])])]
        if not page["pageInfo"]["hasNextPage"]:
            return names
        after = page["pageInfo"]["endCursor"]


@dataclass(frozen=True)
class OpenPage:
    issues: list[Issue]
    after: str | None  # the next page's cursor; None: it was the last


async def read_open(client: httpx.AsyncClient, repo: str, labels: list[str], after: str | None) -> OpenPage:
    """Read a page of the repository's open issues carrying one of `labels`, the oldest first."""
    if not labels:  # GitHub would list every issue
        return OpenPage([], None)
    page = (await _repository(client, OPEN_QUERY, repo, labels=labels, after=after))["issues"]
    issues = [issue for node in page["nodes"] if (issue := _issue(node)) is not None]
    return OpenPage(issues, page["pageInfo"]["endCursor"] if page["pageInfo"]["hasNextPage"] else None)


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
