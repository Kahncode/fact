"""
An issue as the task mirror stores it, parsed from GitHub's REST issue JSON or a GraphQL `Issue`/`PullRequest` node.

`Issue.parent`, `sub_issues` and `blockers` are None when the read did not carry relations (a REST listing): the
row keeps those it had, and the hydrate phase reads them. A GraphQL read also carries the issue's history (author,
label events, edits), from which `fact.api.mirror.trust.judge` decides its `trust`. A PR (a `Depends on` may name one) is only ever a minimal
row: closed as completed once merged, closed as not planned when closed without merging.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fact.core.tasks.base import GITHUB_PREFIX
from fact.core.tasks.github_fields import depends_on_lines, label_names
from fact.core.tasks.issue_trust import Distrust, IssueHistory

FACT_LABEL_PREFIX = "fact:"
_REASONS = {"COMPLETED": "completed", "NOT_PLANNED": "not_planned", "DUPLICATE": "duplicate"}


@dataclass(frozen=True)
class Ref:
    """An issue another one references (parent, sub-issue, blocker): enough to keep its state."""

    key: str
    node_id: str | None
    state: str
    close_reason: str | None


@dataclass(frozen=True)
class Trust:
    """Whether an issue's text may reach an agent: decided (trusted, or untrusted for `distrust`), or not."""

    decided: bool
    distrust: Distrust | None = None


UNDECIDED = Trust(decided=False)
TRUSTED, UNTRUSTED = "trusted", "untrusted"  # a row's `trust`


@dataclass(frozen=True)
class Issue:
    key: str
    repo: str
    node_id: str | None
    title: str
    state: str  # `open` or `closed`
    close_reason: str | None
    labels: list[str]
    updated_at: datetime | None
    depends_on: list[str]
    is_pr: bool = False
    closed_at: datetime | None = None  # when it was closed; None while open
    parent: Ref | None = None
    sub_issues: list[Ref] | None = None
    blockers: list[Ref] | None = None
    relations: bool = False  # whether `parent`, `sub_issues` and `blockers` were read
    body: str = ""  # its body, with `\n` line endings; a PR's is not read
    history: IssueHistory | None = None  # read by GraphQL, for its trust
    created_at: datetime | None = None  # when it was opened in the tracker
    trust: Trust | None = None  # None: not judged (a REST read, or not `fact:ready`): the row's is not decided

    @property
    def ref(self) -> Ref:
        return Ref(self.key, self.node_id, self.state, self.close_reason)

    @property
    def fact_labelled(self) -> bool:
        return not self.is_pr and any(n.lower().startswith(FACT_LABEL_PREFIX) for n in self.labels)


def _time(value: object) -> datetime | None:
    return datetime.fromisoformat(str(value)) if value else None


def _key(repo: str, number: object) -> str:
    return f"{GITHUB_PREFIX}{repo}#{number}"


def from_rest(issue: dict[str, Any], repo: str) -> Issue:
    """Parse one item of `GET /repos/{repo}/issues` (relations not read)."""
    body = str(issue.get("body") or "").replace("\r\n", "\n")
    pr = issue.get("pull_request")
    state, reason = str(issue.get("state") or "open"), issue.get("state_reason")
    if pr is not None:
        reason = "completed" if pr.get("merged_at") else ("not_planned" if state == "closed" else None)
    return Issue(
        key=_key(repo, issue["number"]),
        repo=repo,
        node_id=issue.get("node_id"),
        title=str(issue.get("title") or ""),
        state=state,
        close_reason=reason if state == "closed" else None,
        labels=label_names(issue),
        updated_at=_time(issue.get("updated_at")),
        depends_on=depends_on_lines(body, repo),
        is_pr=pr is not None,
        closed_at=_time(issue.get("closed_at")) if state == "closed" else None,
        body=body,
        created_at=_time(issue.get("created_at")),
    )


def _state(node: dict[str, Any]) -> tuple[str, str | None]:
    """`(state, close_reason)` of an `Issue` or `PullRequest` node."""
    state = str(node.get("state") or "OPEN").lower()
    if node.get("__typename") == "PullRequest" or "merged" in node:
        if node.get("merged") or state == "merged":
            return "closed", "completed"
        return ("closed", "not_planned") if state == "closed" else ("open", None)
    if state != "closed":
        return "open", None
    raw = node.get("stateReason")
    return "closed", _REASONS.get(str(raw), None if raw is None else str(raw).lower())


def _repo(node: dict[str, Any]) -> str:
    return str((node.get("repository") or {}).get("nameWithOwner") or "")


def ref_from_graphql(node: dict[str, Any]) -> Ref:
    state, reason = _state(node)
    return Ref(_key(_repo(node), node["number"]), node.get("id"), state, reason)


def _refs(connection: dict[str, Any] | None) -> list[Ref]:
    return [ref_from_graphql(n) for n in (connection or {}).get("nodes") or [] if n]


def from_graphql(node: dict[str, Any]) -> Issue:
    """Parse an `Issue` (with its relations) or `PullRequest` node of the mirror's queries (`fact.api.mirror.graphql`)."""
    repo = _repo(node)
    state, reason = _state(node)
    is_pr = node.get("__typename") == "PullRequest"
    labels = [str(n["name"]) for n in (node.get("labels") or {}).get("nodes") or [] if n]
    parent = node.get("parent")
    body = str(node.get("body") or "").replace("\r\n", "\n")
    return Issue(
        key=_key(repo, node["number"]),
        repo=repo,
        node_id=node.get("id"),
        title=str(node.get("title") or ""),
        state=state,
        close_reason=reason,
        labels=labels,
        updated_at=_time(node.get("updatedAt")),
        depends_on=depends_on_lines(body, repo),
        is_pr=is_pr,
        closed_at=_time(node.get("closedAt")) if state == "closed" else None,
        parent=ref_from_graphql(parent) if parent else None,
        sub_issues=[] if is_pr else _refs(node.get("subIssues")),
        blockers=[] if is_pr else _refs(node.get("blockedBy")),
        relations=True,
        body=body,
        history=IssueHistory.parse(node) if not is_pr and "author" in node else None,
        created_at=_time(node.get("createdAt")),
    )
