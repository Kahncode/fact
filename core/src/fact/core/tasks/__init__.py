"""Task sources: where fact reads its work from. Callers use `source_for` and the `TaskSource` protocol."""

from fact.core.tasks.base import (
    DROPPED,
    EDIT_TASK_PREFIX,
    SESSION_TASK_PREFIX,
    TaskKey,
    TaskSource,
    TaskStatus,
    branch_name,
    dependency_key,
    drop_comment,
    internal_key,
    is_edit_task,
    is_internal,
    is_issue,
    is_session_task,
    parse_key,
    safe_key,
    session_task_number,
    source_for,
)
from fact.core.tasks.github_issues import GitHubIssuesSource
from fact.core.tasks.internal import InternalTask, InternalTasks, InternalTaskSource
from fact.core.tasks.views import TaskState, TaskView

__all__ = [
    "DROPPED",
    "EDIT_TASK_PREFIX",
    "SESSION_TASK_PREFIX",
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
    "drop_comment",
    "internal_key",
    "is_edit_task",
    "is_internal",
    "is_issue",
    "is_session_task",
    "parse_key",
    "safe_key",
    "session_task_number",
    "source_for",
]
