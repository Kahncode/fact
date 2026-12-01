"""Task sources: where fact reads its work from. Callers use `source_for` and the `TaskSource` protocol."""

from fact.core.tasks.base import (
    ReadyItem,
    TaskKey,
    TaskSource,
    TaskStatus,
    branch_name,
    dependency_key,
    internal_key,
    is_internal,
    is_issue,
    is_labelled,
    parse_key,
    safe_key,
    source_for,
)
from fact.core.tasks.files import FileTaskSource, file_criteria
from fact.core.tasks.front_matter import task_file_id
from fact.core.tasks.github_issues import GitHubIssuesSource
from fact.core.tasks.internal import InternalTask, InternalTasks, InternalTaskSource
from fact.core.tasks.views import TaskState, TaskView

__all__ = [
    "FileTaskSource",
    "GitHubIssuesSource",
    "InternalTask",
    "InternalTaskSource",
    "InternalTasks",
    "ReadyItem",
    "TaskKey",
    "TaskSource",
    "TaskState",
    "TaskStatus",
    "TaskView",
    "branch_name",
    "dependency_key",
    "file_criteria",
    "internal_key",
    "is_internal",
    "is_issue",
    "is_labelled",
    "parse_key",
    "safe_key",
    "source_for",
    "task_file_id",
]
