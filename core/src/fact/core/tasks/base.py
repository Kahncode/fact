"""
The task source interface: how fact reads work from a tracker and reports back to it.

Every caller (the scheduler, a person's Run now, the worker's activities) goes through `TaskSource` and `source_for`, so it
does not care which tracker a task lives in. Keys carry their source: `gh:owner/repo#12` is a GitHub issue
(`GitHubIssuesSource`), and `fact:<project>/<name>` an internal task, whose source is the factory itself
(`fact.core.tasks.internal`): a scheduled task, or one fact created.
"""

import re
from collections.abc import Collection
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Literal, Protocol

from fact.core.tasks.views import TaskView
from fact.core.types import PRRef, Task

if TYPE_CHECKING:
    from fact.core.github.access import GitHubAccess
    from fact.core.project_config import ProjectConfig
    from fact.core.settings import Settings
    from fact.core.tasks.issue_trust import Distrust

GITHUB_PREFIX = "gh:"
INTERNAL_PREFIX = "fact:"
_GITHUB_KEY_RE = re.compile(r"^gh:([A-Za-z0-9-]+/(?!\.{1,2}#)[A-Za-z0-9._-]+)#([1-9]\d*)$")
_INTERNAL_KEY_RE = re.compile(r"^fact:([A-Za-z0-9_][A-Za-z0-9._-]*)/([A-Za-z0-9][A-Za-z0-9._-]*)$")
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")
SESSION_TASK_PREFIX = "plan-"  # a planning session task's name: `plan-<n>`
EDIT_TASK_PREFIX = "edit-"  # an AI edit's session task's name, in the factory project: `edit-<n>`
_SESSION_TASK_RE = re.compile(r"^fact:[^/]+/(?:plan|edit)-([1-9]\d*)$")
_EDIT_TASK_RE = re.compile(r"^fact:[^/]+/edit-[1-9]\d*$")
# an experiment's analysis task's name, in the factory project: `analyze-<project>.<experiment>` (`analyze_task_name`)
ANALYZE_TASK_PREFIX = "analyze-"
GATE_CHAT_TASK_PREFIX = "gate-"  # a gate's chat's task, in the factory project: `gate-<run id>.<gate id>`
# a gate's id is `<stage>-<attempt>` (`fact.sdk.human`), its stage an id (`fact.core.types.STAGE_NAME`)
_GATE_CHAT_TASK_RE = re.compile(r"^fact:_factory/gate-([A-Za-z0-9]+)\.([a-z][a-z0-9_]*-\d+)$")
_ANALYZE_TASK_RE = re.compile(r"^fact:_factory/analyze-[A-Za-z0-9_][A-Za-z0-9._-]*\.[a-z0-9][a-z0-9_-]*$")

TaskKeyPrefix = Literal["gh", "fact"]


class TaskStatus(StrEnum):
    """
    Where a task stands in its tracker's workflow, in order (`docs/spec/glossary.md`); only shown to people.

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
    """A parsed task key: `prefix` is its source (`gh` or `fact`), `id` the issue number (`12`) or internal name."""

    prefix: TaskKeyPrefix
    id: str
    repo: str | None = None  # for `gh`: the repository holding the issue, "owner/repo"
    project: str | None = None  # for `fact`: the project the internal task belongs to

    @property
    def number(self) -> int | None:
        return int(self.id) if self.prefix == "gh" else None


def parse_key(key: str) -> TaskKey:
    """Parse `gh:owner/repo#12` or `fact:<project>/<name>`; anything else raises ValueError."""
    if m := _GITHUB_KEY_RE.fullmatch(key):
        return TaskKey(prefix="gh", id=m.group(2), repo=m.group(1))
    if m := _INTERNAL_KEY_RE.fullmatch(key):
        return TaskKey(prefix="fact", id=m.group(2), project=m.group(1))
    msg = f"invalid task key {key!r}: use gh:<owner>/<repo>#<number> or fact:<project>/<name>"
    raise ValueError(msg)


def internal_key(project: str, name: str) -> str:
    """Return the key of the project's internal task `name`, such as a scheduled task's (`fact:<project>/<name>`)."""
    return f"{INTERNAL_PREFIX}{project}/{name}"


def session_task_number(key: str) -> int | None:
    """
    Return the `n` of session task `fact:<project>/plan-<n>` (or `edit-<n>`), or None when `key` names no session task.

    A session task is the internal task of a planning session started from scratch (New task), created with the
    person's first message and kept, closed, as the record of what it created (`docs/spec/planning-sessions.md`, The
    planner). An AI edit's is one too, `fact:_factory/edit-<n>`, its subject the project it edits
    (`docs/spec/ui-chats.md`, AI edit).
    """
    m = _SESSION_TASK_RE.fullmatch(key)
    return int(m.group(1)) if m else None


def is_session_task(key: str) -> bool:
    """Whether `key` names a planning session task (`session_task_number`): it runs only its planning, never queues."""
    return session_task_number(key) is not None


def is_edit_task(key: str) -> bool:
    """Whether `key` names an AI edit's session task (`fact:<project>/edit-<n>`), a session task of the factory's."""
    return _EDIT_TASK_RE.fullmatch(key) is not None


def analyze_task_name(project: str, experiment: str) -> str:
    """
    Return the name of the factory's analysis task of `project`'s experiment `experiment`; its subject is the project.

    The two are joined by `.`, which an experiment's name never holds (`fact.core.experiments.NAME_PATTERN`): the last
    `.` splits them, so no two pairs share a name even when a project's name holds `-` or `.`.
    """
    return f"{ANALYZE_TASK_PREFIX}{project}.{experiment}"


def is_analyze_task(key: str) -> bool:
    """Whether `key` names an experiment's analysis task (`fact:_factory/analyze-<project>.<experiment>`), only in the factory project."""
    return _ANALYZE_TASK_RE.fullmatch(key) is not None


def gate_chat_name(run_id: str, gate_id: str) -> str:
    """
    Return the name of the factory's task of the chat about gate `gate_id` of run `run_id` (`gate-<run>.<gate>`).

    Its key names the gate, so a gate has one chat: Chat opens it, or resumes it (`fact.api.gate_chats`). A run id
    holds no `.`, so the first `.` splits the two.
    """
    return f"{GATE_CHAT_TASK_PREFIX}{run_id}.{gate_id}"


def gate_of_chat(key: str) -> tuple[str, str] | None:
    """Return the run id and gate id a gate's chat's task is about (`gate_chat_name`); None for any other key."""
    m = _GATE_CHAT_TASK_RE.fullmatch(key)
    return (m.group(1), m.group(2)) if m else None


def is_gate_chat_task(key: str) -> bool:
    """Whether `key` names a gate's chat's task (`fact:_factory/gate-<run id>.<gate id>`), only in the factory project."""
    return gate_of_chat(key) is not None


def is_issue(key: str) -> bool:
    """Whether `key` names a GitHub issue, whose labels are in its tracker."""
    return key.startswith(GITHUB_PREFIX)


def is_internal(key: str) -> bool:
    """Whether `key` names an internal task: its source is the factory, its labels are on its mirror row."""
    return key.startswith(INTERNAL_PREFIX)


def safe_key(key: str) -> str:
    """`gh:owner/repo#12` becomes `gh-owner-repo-12`: only characters safe in a workflow id, a branch and a URL."""
    return _UNSAFE.sub("-", key).strip("-")


def branch_name(key: str, run_number: int | None = None) -> str:
    """
    Return the run's task branch: `gh:owner/repo#12` is `fact/gh-12`.

    A scheduled task's run cuts a fresh branch per run, `fact/<safe key>-<run number>` (`fact:app/nightly` run 3 is
    `fact/fact-app-nightly-3`): each run is new work, so its caller passes `run_number`. Every run of an internal task
    fact created shares the task's branch, `fact/<safe key>`, as an issue's runs do: `run_number` is None for it.
    """
    parsed = parse_key(key)
    if parsed.prefix == "fact":
        suffix = "" if run_number is None else f"-{run_number}"
        return f"fact/{safe_key(key).lower()}{suffix}"
    return f"fact/{parsed.prefix}-{parsed.id.lower()}"


def dependency_key(task: Task, dep: str) -> str:
    """Key of one of `task`'s dependencies: a bare number (`12` or `#12`) is an issue of the task's own repository."""
    if ":" in dep:
        return dep
    return f"{GITHUB_PREFIX}{parse_key(task.key).repo}#{dep.lstrip('#')}"


class TaskSource(Protocol):
    """
    Where a project's tasks live. Reading methods see the source's current state; write-back methods report a run.

    A source without a place for a write (an internal task has no comments) may only log it.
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

    async def untrusted(self, key: str) -> Distrust | None:
        """
        Why task `key`'s text may not reach an agent (`fact.core.tasks.issue_trust`); None when it may.

        A source whose text comes from the repository or from fact (an internal task) always answers None.
        """
        ...

    async def is_closed(self, key: str) -> bool:
        """Whether the task was closed in its source (done or dropped); an unknown task is closed too."""
        ...

    async def comment(self, key: str, text: str, marker: str | None = None) -> None:
        """
        Comment `text` on the task.

        With `marker` (a hidden `<!-- fact:... -->`), the comment ends with it and is posted only when no comment of
        the App's bot user already holds it, so a retried write never posts twice (`fact.core.github.authorship`).
        """
        ...

    async def set_labels(self, key: str, add: list[str], remove: list[str]) -> None: ...

    async def advance_status(self, key: str, status: TaskStatus) -> None:
        """
        Move the task's status forward to `status`, never back nor over one further on; best effort, never raises.

        A source without statuses only logs it.
        """
        ...

    async def link_prs(self, key: str, prs: list[PRRef], marker: str | None = None) -> None:
        """Comment the list of the run's PRs on the task; `marker` makes it idempotent, as for `comment`."""
        ...

    async def close(self, key: str) -> None:
        """Close the task as done; a source whose task is never closed (a scheduled task) only logs it."""
        ...

    async def drop(self, key: str, comment: str) -> None:
        """
        Close the task as not planned, a person's Drop (`drop_comment`); its labels stay as they were.

        A source with comments posts `comment` first; one without (an internal task) closes its row `dropped`.
        """
        ...


DROPPED = "dropped"  # an internal task's close reason when a person dropped it (an issue's is `not_planned`)


def drop_comment(author: str, note: str = "") -> str:
    """Write the comment a dropped task gets: who dropped it from fact, then the person's note when there is one."""
    said = f"Dropped by `{author}` from fact."
    return f"{said}\n\n{note.strip()}" if note.strip() else said


def source_for(config: ProjectConfig, settings: Settings, *, app: GitHubAccess | None = None) -> TaskSource | None:
    """
    Return the task source the project's `.fact/project.yaml` names; None when it names none (internal tasks only).

    A `github` source uses `app` (a project run's control activities pass their run-scoped access), else the process's shared App (`GitHubAppConfigError` while it is not configured).
    """
    source = config.task_source
    if source is None:
        return None
    from fact.core.github.app import shared_app  # noqa: PLC0415 - keep GitHub out of this module's imports
    from fact.core.tasks.github_issues import GitHubIssuesSource  # noqa: PLC0415 - it imports this module

    return GitHubIssuesSource(source.repo, app or shared_app(settings))
