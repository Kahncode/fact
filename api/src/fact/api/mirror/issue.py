"""
An issue as the task mirror stores it, parsed from a GraphQL `Issue`/`PullRequest` node, its relations with it.

The read also carries the issue's history (author, label events, edits), from which `fact.api.mirror.trust.judge` decides
its `trust`. A PR (a `Depends on` may name one) is only ever a minimal row: closed as completed once merged, closed as
not planned when closed without merging.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from fact.core.tasks.base import GITHUB_PREFIX
from fact.core.tasks.github_fields import depends_on_lines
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
    sub_issues: list[Ref] = field(default_factory=list)
    blockers: list[Ref] = field(default_factory=list)
    hidden_blocker: bool = False  # GitHub shows it has a blocker, but not which
    hidden_sub_issue: bool = False  # the same of a sub-issue
    body: str = ""  # its body, with `\n` line endings; a PR's is not read
    history: IssueHistory | None = None  # read by GraphQL, for its trust
    created_at: datetime | None = None  # when it was opened in the tracker
    trust: Trust | None = None  # None: not judged (not `fact:ready`): the row's is not decided

    @property
    def ref(self) -> Ref:
        return Ref(self.key, self.node_id, self.state, self.close_reason)

    @property
    def fact_labelled(self) -> bool:
        return not self.is_pr and names_task(self.labels)


def names_task(labels: Iterable[str]) -> bool:
    """Whether one of an issue's `labels` makes it a task: a `fact:*` one."""
    return any(name.lower().startswith(FACT_LABEL_PREFIX) for name in labels)


def _time(value: object) -> datetime | None:
    return datetime.fromisoformat(str(value)) if value else None


def _key(repo: str, number: object) -> str:
    return f"{GITHUB_PREFIX}{repo}#{number}"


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


def _hides_one(connection: dict[str, Any] | None) -> bool:
    """Whether GitHub answered null for one of the links: an issue in a repository the token does not reach."""
    return any(n is None for n in (connection or {}).get("nodes") or [])


def _hides_blocker(node: dict[str, Any]) -> bool:
    """
    Whether the issue has a blocker GitHub does not show: a null node, or more of them counted than listed.

    The count says nothing of an issue with more blockers than the one page read.
    """
    listed = node.get("blockedBy") or {}
    if _hides_one(listed):
        return True
    if (listed.get("pageInfo") or {}).get("hasNextPage"):
        return False
    counted = (node.get("issueDependenciesSummary") or {}).get("totalBlockedBy") or 0
    return counted > len(listed.get("nodes") or [])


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
        hidden_blocker=not is_pr and _hides_blocker(node),
        hidden_sub_issue=not is_pr and _hides_one(node.get("subIssues")),
        body=body,
        history=IssueHistory.parse(node) if not is_pr and "author" in node else None,
        created_at=_time(node.get("createdAt")),
    )
