"""Task sources: where fact reads its work from. Callers use `source_for` and the `TaskSource` protocol."""

from fact.core.tasks.base import (
    DRAFT_PREFIX,
    TaskKey,
    TaskSource,
    TaskStatus,
    branch_name,
    dependency_key,
    draft_number,
    internal_key,
    is_draft,
    is_internal,
    is_issue,
    parse_key,
    safe_key,
    source_for,
)
from fact.core.tasks.github_issues import GitHubIssuesSource
from fact.core.tasks.internal import InternalTask, InternalTasks, InternalTaskSource
from fact.core.tasks.views import TaskState, TaskView

__all__ = [
    "DRAFT_PREFIX",
    "GitHubIssuesSource",
    "InternalTask",
    "InternalTaskSource",
    "InternalTasks",
    "TaskKey",
    "TaskSource",
    "TaskState",
    "TaskStatus",
    "TaskView",
    "branch_name",
    "dependency_key",
    "draft_number",
    "internal_key",
    "is_draft",
    "is_internal",
    "is_issue",
    "parse_key",
    "safe_key",
    "source_for",
]
