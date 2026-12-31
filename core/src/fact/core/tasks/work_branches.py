"""
A chat session's work branch: a planning session's is its own, never the branch of the task it talks about.

`docs/spec/planning-sessions.md`, Spec and backlog edits stay in the session until its commit.
"""

from fact.core.tasks.base import branch_name, is_edit_task
from fact.core.tasks.results_keys import is_results_chat_task

PLANNING_PREFIX = "fact/plan/"
SPEC_PREFIX = "fact/plan-spec/"


def planning_branch(key: str) -> str:
    """
    Return a planning session's work branch on task `key`: `gh:owner/repo#12` plans on `fact/plan/gh-12`.

    Distinct from the task's branch (`branch_name`, `fact/gh-12`), which holds a run's code once a run worked on the
    task: a plan committed from there would carry that code with it. Every planning run of the task shares it, so a
    draft resumes on it; Commit plan merges and deletes it (or leaves it as a `.fact/` PR's, until that
    ends), and Discard deletes it.
    """
    return PLANNING_PREFIX + branch_name(key).removeprefix("fact/")


def spec_branch(work_branch: str) -> str:
    """
    Return the branch a plan's spec lands from when its work branch also changes `.fact/`: `fact/plan-spec/gh-12`.

    The commit builds it from the work branch without `.fact/`, merges its PR and deletes it; the work branch goes on as
    the PR of the `.fact/` change.
    """
    return SPEC_PREFIX + work_branch.removeprefix(PLANNING_PREFIX)


def pushed_branches(work_branch: str) -> list[str]:
    """Return the branches a draft on `work_branch` may have pushed: it, and a planning one's spec (`spec_branch`)."""
    return [work_branch, *([spec_branch(work_branch)] if work_branch.startswith(PLANNING_PREFIX) else [])]


def opens_own_pr(key: str) -> bool:
    """Whether `key` names a chat that changes `.fact/` on its own task's branch and opens it as a PR: an AI edit, a results chat."""
    return is_edit_task(key) or is_results_chat_task(key)


def draft_branch(key: str) -> str:
    """Return the work branch of a draft on task `key`: its own task's for a chat that opens its PR, a planning one's its own."""
    return branch_name(key) if opens_own_pr(key) else planning_branch(key)
