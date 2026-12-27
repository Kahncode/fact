"""What a delivery names: the issues an issue event touches, and the PRs or issues a run may be waiting on."""

from typing import Any

from fact.core.project_config import FACT_DIR
from fact.core.tasks.github_fields import issue_key, unique_keys

# GitHub's issue events (issue-dependencies is `issue_dependencies`, sent since August 2025)
ISSUE_EVENTS = frozenset({"issues", "label", "sub_issues", "issue_dependencies"})
# a push: the head of a project's home default branch, or of its repository base's ref (`pushes`)
PUSH_EVENT = "push"
# the events a waiting run is woken by: reviews, comments, a check suite done, a PR pushed to, merged or closed
WAKE_EVENTS = frozenset(
    {
        "pull_request_review",
        "pull_request_review_comment",
        "pull_request_review_thread",
        "issue_comment",
        "check_suite",
        "pull_request",
    }
)
# the fields of an issue event's payload holding an issue: `issues`' own, `sub_issues`' two, `issue_dependencies`' two
ISSUE_FIELDS = ("issue", "parent_issue", "sub_issue", "blocked_issue", "blocking_issue")

type Payload = dict[str, Any]

# the most commits a push delivery lists: one listing as many may have left some out
PUSH_COMMITS_LIMIT = 2048
_FILE_LISTS = ("added", "modified", "removed")


def repository(payload: Payload) -> str | None:
    """Return the delivery's repository (`owner/name`), None when it names none."""
    repo = payload.get("repository")
    return str(repo["full_name"]) if isinstance(repo, dict) and repo.get("full_name") else None


def _key(issue: object, payload: Payload) -> str | None:
    """Return an issue object's key, from its own `repository_url` (a sub-issue may be in another repository)."""
    if not isinstance(issue, dict) or not isinstance(issue.get("number"), int):
        return None
    repo = repository(payload)
    if repo is None and not issue.get("repository_url"):
        return None
    return issue_key(issue, repo or "")


def named_issues(payload: Payload) -> list[str]:
    """Return the keys of the issues an issue event names, in order, each once."""
    issues = [payload.get(name) for name in ISSUE_FIELDS]
    issues.append((payload.get("changes") or {}).get("new_issue"))  # `transferred`: where the issue went
    keys = [key for issue in issues if (key := _key(issue, payload)) is not None]
    return unique_keys(keys)


def transferred_away(event: str, payload: Payload) -> str | None:
    """Return the key an `issues` `transferred` delivery's issue had: it is no longer there."""
    if event != "issues" or payload.get("action") != "transferred":
        return None
    return _key(payload.get("issue"), payload)


def label_names(payload: Payload) -> list[str]:
    """Return the label names a `label` event changes (deleted, or renamed from): the issues carrying it change."""
    if payload.get("action") not in {"deleted", "edited"}:
        return []
    names = [str((payload.get("label") or {}).get("name") or "")]
    names.append(str(((payload.get("changes") or {}).get("name") or {}).get("from") or ""))
    return [n for n in dict.fromkeys(names) if n]


def wake_targets(event: str, payload: Payload) -> list[int]:
    """Return the PR or issue numbers, in the delivery's repository, whose waiting runs a wake event is about."""
    action = payload.get("action")
    if event == "check_suite":
        if action != "completed":
            return []
        prs = (payload.get("check_suite") or {}).get("pull_requests") or []
        return [int(pr["number"]) for pr in prs if isinstance(pr, dict) and isinstance(pr.get("number"), int)]
    if event == "pull_request" and action not in {"closed", "synchronize"}:  # `synchronize`: a push to the PR's branch
        return []
    found = payload.get("issue") if event == "issue_comment" else payload.get("pull_request")
    number = found.get("number") if isinstance(found, dict) else None
    return [number] if isinstance(number, int) else []


def _paths(commit: object) -> list[str] | None:
    """Return the files a pushed commit added, changed or removed; None when the commit does not say."""
    if not isinstance(commit, dict):
        return None
    lists = [paths for name in _FILE_LISTS if isinstance(paths := commit.get(name), list)]
    if len(lists) < len(_FILE_LISTS):
        return None
    return [str(path) for paths in lists for path in paths]


def touches_fact(payload: Payload) -> bool:
    """
    Return whether a push may have added, changed or removed a file under `.fact/`.

    True when a pushed commit lists one, and when the payload cannot tell: a forced push or a new ref (its commits
    are not the change), no commit listed, a list at GitHub's limit or a commit without its file lists.
    """
    commits = payload.get("commits")
    if payload.get("forced") or payload.get("created") or not isinstance(commits, list):
        return True
    if not commits or len(commits) >= PUSH_COMMITS_LIMIT:
        return True
    for commit in commits:
        paths = _paths(commit)
        if paths is None or any(path.startswith(f"{FACT_DIR}/") for path in paths):
            return True
    return False
