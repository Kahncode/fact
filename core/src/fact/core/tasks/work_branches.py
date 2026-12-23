"""
A chat session's work branch: a planning session's is its own, never the branch of the task it talks about.

`docs/spec/planning-sessions.md`, Spec and backlog edits stay in the session until its commit.
"""

from fact.core.tasks.base import branch_name, is_edit_task

PLANNING_PREFIX = "fact/plan/"


def planning_branch(key: str) -> str:
    """
    Return a planning session's work branch on task `key`: `gh:owner/repo#12` plans on `fact/plan/gh-12`.

    Distinct from the task's branch (`branch_name`, `fact/gh-12`), which holds a run's code once a run worked on the
    task: a plan committed from there would carry that code with it. Every planning run of the task shares it, so a
    draft resumes on it; Commit plan merges and deletes it, and Discard deletes it.
    """
    return PLANNING_PREFIX + branch_name(key).removeprefix("fact/")


def draft_branch(key: str) -> str:
    """Return the work branch of a draft on task `key`: an AI edit's is its own session task's, a planning one's its own."""
    return branch_name(key) if is_edit_task(key) else planning_branch(key)
