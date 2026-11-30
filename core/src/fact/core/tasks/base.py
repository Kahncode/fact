"""
The task source interface: how fact reads work from a tracker and reports back to it.

Every caller (the scheduler, a person's Run now, the worker's activities) goes through `TaskSource` and `source_for`, so it
does not care whether a task is a file or an issue. Keys carry their source: `task:M1-02` is a file task,
`gh:owner/repo#12` a GitHub issue (`GitHubIssuesSource`), and `fact:<project>/<name>` an internal task, whose source is
the factory itself (`fact.core.tasks.internal`), such as a scheduled task.
"""

import re
from collections.abc import Collection
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Protocol

from fact.core.tasks.views import TaskView
from fact.core.types import PRRef, Task

if TYPE_CHECKING:
    from fact.core.github.app import GitHubApp
    from fact.core.project_config import ProjectConfig
    from fact.core.settings import Settings

FILE_PREFIX = "task:"
GITHUB_PREFIX = "gh:"
INTERNAL_PREFIX = "fact:"
_FILE_KEY_RE = re.compile(r"^task:([A-Za-z0-9][A-Za-z0-9._-]*)$")
_GITHUB_KEY_RE = re.compile(r"^gh:([A-Za-z0-9-]+/(?!\.{1,2}#)[A-Za-z0-9._-]+)#([1-9]\d*)$")
_INTERNAL_KEY_RE = re.compile(r"^fact:([A-Za-z0-9][A-Za-z0-9._-]*)/([A-Za-z0-9][A-Za-z0-9._-]*)$")
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")

SourceKind = Literal["task", "gh", "fact"]


class TaskStatus(StrEnum):
    """
    Where a task stands in its tracker's workflow, in order (`05-domain-model.md`); only shown to people.

    fact moves a task forward to `in_progress` and `in_review` and never reads the status to decide anything. The
    last three are where closing the task leaves it, all equally far on.
    """

    backlog = "backlog"
    todo = "todo"
    in_progress = "in_progress"
    in_review = "in_review"
    done = "done"
    not_planned = "not_planned"
    duplicate = "duplicate"

    @property
    def rank(self) -> int:
        """Position in the workflow: a task only moves to a higher rank."""
        return min(list(TaskStatus).index(self), list(TaskStatus).index(TaskStatus.done))


@dataclass(frozen=True)
class TaskKey:
    """A parsed task key: `kind` is its prefix, `id` the task id (`M1-02`), issue number (`12`) or internal name."""

    kind: SourceKind
    id: str
    repo: str | None = None  # for `gh`: the repository holding the issue, "owner/repo"
    project: str | None = None  # for `fact`: the project the internal task belongs to

    @property
    def number(self) -> int | None:
        return int(self.id) if self.kind == "gh" else None


@dataclass(frozen=True)
class ReadyItem:
    """
    A file task marked ready, with its dependency depth (shallower tasks start first) and what it waits on, if anything.

    What the task sync mirrors of a `files` source (`FileTaskSource.ready_items`); `start_next` starts it only when
    `waiting_on` is empty and `gated_by` is None.
    """

    task: Task
    depth: int = 0
    waiting_on: tuple[str, ...] = ()  # keys of the dependencies not done
    gated_by: str | None = None  # key of the nearest ancestor (parent issue) not marked ready


def parse_key(key: str) -> TaskKey:
    """Parse `task:M1-02`, `gh:owner/repo#12` or `fact:<project>/<name>`; anything else raises ValueError."""
    if m := _FILE_KEY_RE.fullmatch(key):
        return TaskKey(kind="task", id=m.group(1))
    if m := _GITHUB_KEY_RE.fullmatch(key):
        return TaskKey(kind="gh", id=m.group(2), repo=m.group(1))
    if m := _INTERNAL_KEY_RE.fullmatch(key):
        return TaskKey(kind="fact", id=m.group(2), project=m.group(1))
    msg = f"invalid task key {key!r}: use task:<id>, gh:<owner>/<repo>#<number> or fact:<project>/<name>"
    raise ValueError(msg)


def internal_key(project: str, name: str) -> str:
    """Return the key of the project's internal task `name`, such as a scheduled task's (`fact:<project>/<name>`)."""
    return f"{INTERNAL_PREFIX}{project}/{name}"


def is_issue(key: str) -> bool:
    """Whether `key` names a GitHub issue, which carries labels in its tracker (a file task has none)."""
    return key.startswith(GITHUB_PREFIX)


def is_internal(key: str) -> bool:
    """Whether `key` names an internal task: its source is the factory, its labels are on its mirror row."""
    return key.startswith(INTERNAL_PREFIX)


def is_labelled(key: str) -> bool:
    """Whether the task carries labels, so a run end can hold it with `fact:needs-human`: an issue or internal task."""
    return is_issue(key) or is_internal(key)


def safe_key(key: str) -> str:
    """`task:M1-02` becomes `task-M1-02`: only characters safe in a workflow id, a branch and a URL."""
    return _UNSAFE.sub("-", key).strip("-")


def branch_name(key: str, run_number: int | None = None) -> str:
    """
    Return the run's task branch: `task:M1-02` is `fact/task-m1-02`, `gh:owner/repo#12` is `fact/gh-12`.

    An internal task's run cuts a fresh branch per run, `fact/<safe key>-<run number>` (`fact:app/nightly` run 3 is
    `fact/fact-app-nightly-3`): each run is new work, so `run_number` is required for it.
    """
    parsed = parse_key(key)
    if parsed.kind == "fact":
        if run_number is None:
            msg = f"{key} is an internal task: its branch needs the run number"
            raise ValueError(msg)
        return f"fact/{safe_key(key).lower()}-{run_number}"
    return f"fact/{parsed.kind}-{parsed.id.lower()}"


def dependency_key(task: Task, dep: str) -> str:
    """Key of one of `task`'s dependencies: a bare id (`M1-01`) belongs to the task's own source."""
    if ":" in dep:
        return dep
    parsed = parse_key(task.key)
    return f"{FILE_PREFIX}{dep}" if parsed.kind == "task" else f"{GITHUB_PREFIX}{parsed.repo}#{dep.lstrip('#')}"


class TaskSource(Protocol):
    """
    Where a project's tasks live. Reading methods see the source's current state; write-back methods report a run.

    A source whose state lives elsewhere (a file task's lives in its file and in fact's DB) may only log the writes.
    """

    async def not_ready_ancestor(self, key: str) -> str | None:
        """Key of the nearest ancestor of task `key` not marked ready (its gate); None when there is none."""
        ...

    async def get(self, key: str) -> Task | None:
        """Return the task with this key, or None when the source has no such task."""
        ...

    async def deps_done(self, task: Task) -> bool:
        """Whether every task in `task.depends_on` is done."""
        ...

    async def list_open(self, running: Collection[str] = ()) -> list[TaskView]:
        """
        Return every open task with its state (`fact.core.tasks.views.open_state`).

        `running` holds the keys of the tasks fact has a run of in progress (queued, running or waiting).
        """
        ...

    async def view(self, key: str, running: Collection[str] = ()) -> TaskView | None:
        """Return task `key` as `list_open` shows it, open or closed; None when the source has no such task."""
        ...

    async def is_closed(self, key: str) -> bool:
        """Whether the task was closed in its source (done or dropped); an unknown task is closed too."""
        ...

    async def comment(self, key: str, text: str) -> None: ...

    async def set_labels(self, key: str, add: list[str], remove: list[str]) -> None: ...

    async def write_context(self, key: str, section: str) -> None:
        """Replace the factory's own section of the task (never the person's text) with `section`."""
        ...

    async def advance_status(self, key: str, status: TaskStatus) -> None:
        """
        Move the task's status forward to `status`, never back nor over one further on; best effort, never raises.

        A source without statuses only logs it.
        """
        ...

    async def link_prs(self, key: str, prs: list[PRRef]) -> None: ...

    async def close(self, key: str) -> None: ...

    def mark_done(self, worktree: Path, key: str) -> str | None:
        """
        Record the task's completion inside the change itself, in `worktree`; return the path it changed.

        None: this source records completion elsewhere (an issue is closed when its change set merges).
        """
        ...


def source_for(
    config: ProjectConfig, settings: Settings, root: Path | None = None, *, app: GitHubApp | None = None
) -> TaskSource:
    """
    Return the task source the project's `.fact/project.yaml` names.

    `root` is the checkout holding a `files` source's folder, such as a snapshot of the default branch. A `github`
    source uses `app`, else the process's shared App (`GitHubAppConfigError` while it is not configured).
    """
    source = config.task_source
    if source.kind == "files":
        if root is None:
            msg = "a files task source needs the checkout that holds its folder"
            raise ValueError(msg)
        from fact.core.tasks.files import FileTaskSource  # noqa: PLC0415 - files imports this module

        return FileTaskSource(root, source.path)
    from fact.core.github.app import shared_app  # noqa: PLC0415 - keep GitHub out of the files path
    from fact.core.tasks.github_issues import GitHubIssuesSource  # noqa: PLC0415 - it imports this module

    assert source.repo is not None  # noqa: S101 - TaskSourceConfig requires it for github
    return GitHubIssuesSource(source.repo, app or shared_app(settings))
