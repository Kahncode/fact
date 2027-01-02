"""
Applying a planning proposal (`fact.core.proposal`) through the task source: what a commit has fact write.

Tasks to create go in dependency order (`Proposal.ordered`): each one after its parent and its blockers, so it is
created with its labels, then made its parent's sub-issue, linked to its blockers and given its status (Backlog for
`fact:planned`, Todo for `fact:ready` and for a human task, `type:human` and `fact:needs-human`; an idea, `fact:idea`
alone, gets none); then the edits to existing tasks. It is idempotent: each created task's body
ends with a marker naming the planning run and its ref, so a retry after a partial failure (or applying it again in
the same run) finds the task rather than creating it twice, brings its title, body and labels in line with the proposal,
and writes each link and status only if still missing. Then come the tasks the proposal closes (`fact.core.plan_closes`),
each after one comment with its reason, found by its marker; one already closed is left as it is. Last comes the session's own task: one the proposal replaces
closes as not planned, after a comment linking the tasks created (once, by its own marker); one that waits is blocked
by each task created. What else its subject asks (its hold released, a gated run ended, an answer) is the API's
(`fact.api.routers.plan_endings`).

The labels a proposal may give a task are fact's to decide, not the agent's (GitHub creates any label it is given):
a `type:*` naming a work type fact defines (or `type:epic`), a `complexity:*` naming a complexity, and any label
outside the `fact:*`, `type:*`, `complexity:*` and `priority:*` namespaces. The others are dropped and named in the
result's `dropped_labels`, never silently: `type:human` too, which only the task's `human` field writes.
"""

import re
from typing import Protocol, runtime_checkable

from fact.core.holds import NEEDS_HUMAN
from fact.core.plan_closes import CloseAction, close_refusal, closed_comment, closed_marker
from fact.core.plan_subjects import SubjectFate
from fact.core.proposal import Proposal, ProposedTask, TaskEdit
from fact.core.proposal_writes import ApplyResult
from fact.core.subject_refusal import subject_refusal
from fact.core.tasks.base import TaskStatus, is_internal
from fact.core.tasks.github_fields import HUMAN_LABEL, STATE_LABELS, state_labels
from fact.core.types import COMPLEXITIES, EPIC_TYPE, PRIORITIES, WORK_TYPES, Priority

# the namespaces only fact writes, from a proposal's fields (`ready`, `idea`, `priority`) or on its own (`fact:needs-human`):
# a proposal's edit never adds or removes one of their labels by name
_OWN_NAMESPACES = ("fact:", "priority:")
# the labels of fact's namespaces a proposal may give a task; any other `fact:*`, `type:*`, `complexity:*` or
# `priority:*` is dropped
_ALLOWED = {f"type:{t}" for t in (*WORK_TYPES, EPIC_TYPE)} | {f"complexity:{c}" for c in COMPLEXITIES}
_NAMESPACES = ("fact:", "type:", "complexity:", "priority:")
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$")
CRITERIA_HEADING = "## Acceptance criteria"


@runtime_checkable
class TaskWriter(Protocol):
    """What applying a proposal needs of a task source beyond `TaskSource`'s write-backs (`GitHubIssuesSource`)."""

    async def find_marked(self, markers: list[str]) -> dict[str, str]: ...

    async def create(self, title: str, body: str, labels: list[str]) -> str: ...

    async def read_body(self, key: str) -> str: ...

    async def edit(self, key: str, *, title: str | None = None, body: str | None = None) -> None: ...

    async def set_parent(self, key: str, parent: str) -> None: ...

    async def add_blocker(self, key: str, blocker: str) -> None: ...

    async def set_labels(self, key: str, add: list[str], remove: list[str]) -> None: ...

    async def advance_status(self, key: str, status: TaskStatus) -> None: ...

    async def tracks(self, key: str) -> bool: ...

    async def close_with(self, key: str, comment: str, marker: str, *, completed: bool = False) -> None: ...


def marker(run_id: str, ref: str) -> str:
    """Return the line ending the body of the task `ref` that planning run `run_id` created."""
    return f"<!-- fact:proposed {run_id}/{ref} -->"


def superseded_marker(run_id: str) -> str:
    """Return the line ending the comment with which planning run `run_id` superseded its session's task."""
    return f"<!-- fact:superseded {run_id} -->"


def superseded_comment(run_id: str, created: list[str]) -> str:
    """Return the comment closing a superseded task: the tasks that replace it, then its marker."""
    lines = "\n".join(f"- {key}" for key in created)
    return f"Replaced by the tasks the planning session created:\n\n{lines}\n\n{superseded_marker(run_id)}\n"


def with_criteria(body: str, criteria: list[str]) -> str:
    """
    Return `body` with its `Acceptance criteria` section holding `criteria`, else appended.

    The section runs to the next heading or HTML comment line (a proposal's marker), so
    what follows it is kept.
    """
    checklist = "\n".join(f"- [ ] {c}" for c in criteria)
    lines = body.split("\n")
    start = next((i for i, line in enumerate(lines) if _is_criteria_heading(line)), None)
    if start is None:
        separator = "" if not body.strip() else "\n\n"
        return f"{body.rstrip()}{separator}{CRITERIA_HEADING}\n\n{checklist}\n"
    end = next((i for i in range(start + 1, len(lines)) if _ends_section(lines[i])), len(lines))
    section = [lines[start], "", checklist, *([""] if end < len(lines) else [])]
    return "\n".join([*lines[:start], *section, *lines[end:]])


def _ends_section(line: str) -> bool:
    return bool(_HEADING_RE.match(line)) or line.lstrip().startswith("<!--")


def _is_criteria_heading(line: str) -> bool:
    return bool((m := _HEADING_RE.match(line)) and m.group(1).strip().rstrip(":").lower() == "acceptance criteria")


def _status(ready: bool) -> TaskStatus:  # noqa: FBT001 - the proposal's flag
    return TaskStatus.todo if ready else TaskStatus.backlog


def _created_labels(task: ProposedTask) -> tuple[list[str], list[str]]:
    """
    Return the labels a task to create carries for its state, and those it must not.

    An idea is `fact:idea` alone; a human task `type:human` and `fact:needs-human`, never `fact:ready`.
    """
    if task.human:
        return [HUMAN_LABEL, NEEDS_HUMAN], list(STATE_LABELS.values())
    if task.idea:
        return state_labels("idea")
    return state_labels("ready" if task.ready else "planned")


def _own_labels(labels: list[str]) -> tuple[list[str], list[str]]:
    """Split the labels a proposal gives a task into those fact writes and those it drops (`_ALLOWED`)."""
    kept: list[str] = []
    dropped: list[str] = []
    for name in labels:
        lower = name.strip().lower()
        allowed = lower in _ALLOWED or not lower.startswith(_NAMESPACES)
        (kept if allowed else dropped).append(name)
    return kept, dropped


def _removable(labels: list[str]) -> tuple[list[str], list[str]]:
    """Split the labels an edit removes into those fact removes and those it refuses: any `fact:*` or `priority:*`."""
    kept: list[str] = []
    refused: list[str] = []
    for name in labels:
        (refused if name.strip().lower().startswith(_OWN_NAMESPACES) else kept).append(name)
    return kept, refused


def _priority_labels(priority: Priority) -> tuple[list[str], list[str]]:
    return [f"priority:{priority}"], [f"priority:{p}" for p in PRIORITIES if p != priority]


def _created_body(task: ProposedTask, run_id: str) -> str:
    body = with_criteria(task.body, task.acceptance_criteria) if task.acceptance_criteria else task.body
    return f"{body.rstrip()}\n\n{marker(run_id, task.ref)}\n"


async def _update_found(writer: TaskWriter, key: str, task: ProposedTask, run_id: str) -> list[str]:
    """Bring a task an earlier try created in line with the proposal: title, body, labels."""
    current = await writer.read_body(key)
    body = _created_body(task, run_id)
    await writer.edit(key, title=task.title, body=body if body != current else None)
    add, remove = _created_labels(task)
    if task.priority is not None:
        priority_add, priority_remove = _priority_labels(task.priority)
    else:
        priority_add, priority_remove = [], [f"priority:{p}" for p in PRIORITIES]
    own, dropped = _own_labels(task.labels)
    await writer.set_labels(key, add=[*own, *add, *priority_add], remove=[*remove, *priority_remove])
    return dropped


async def _create(
    writer: TaskWriter, task: ProposedTask, run_id: str, keys: dict[str, str], found: dict[str, str]
) -> tuple[str, list[str]]:
    """
    Create the task (or update the one an earlier try created), then its parent link, blockers and status.

    Return its key and the labels of the proposal it was not given.
    """
    key = found.get(marker(run_id, task.ref))
    if key is None:
        own, dropped = _own_labels(task.labels)
        labels = [*own, *_created_labels(task)[0]]
        if task.priority is not None:
            labels.append(f"priority:{task.priority}")
        key = await writer.create(task.title, _created_body(task, run_id), labels)
    else:
        dropped = await _update_found(writer, key, task, run_id)
    if task.parent is not None:
        await writer.set_parent(key, keys.get(task.parent, task.parent))
    for dep in task.depends_on:
        await writer.add_blocker(key, keys.get(dep, dep))
    if not task.idea:  # an idea is outside the backlog: no status; a human task is Todo, as a ready one
        await writer.advance_status(key, _status(task.ready or task.human))
    return key, dropped


async def _edited_body(writer: TaskWriter, edit: TaskEdit) -> str | None:
    """Return the body an edit writes, the new body as given; None when it leaves the body."""
    if edit.body is None and edit.acceptance_criteria is None:
        return None
    current = await writer.read_body(edit.key)
    body = current if edit.body is None else edit.body
    if edit.acceptance_criteria is not None:
        body = with_criteria(body, edit.acceptance_criteria)
    return body if body != current else None


async def _edit(writer: TaskWriter, edit: TaskEdit, keys: dict[str, str]) -> list[str]:
    """Write the edit; return the labels it adds or removes that fact did not write."""
    await writer.edit(edit.key, title=edit.title, body=await _edited_body(writer, edit))
    (add, dropped), (remove, refused) = _own_labels(edit.add_labels), _removable(edit.remove_labels)
    dropped = list(dict.fromkeys([*dropped, *refused]))
    if edit.ready is not None:
        state_add, state_remove = state_labels("ready" if edit.ready else "planned")
        add, remove = [*add, *state_add], [*remove, *state_remove]
    if edit.priority is not None:
        priority_add, priority_remove = _priority_labels(edit.priority)
        add, remove = [*add, *priority_add], [*remove, *priority_remove]
    if add or remove:
        await writer.set_labels(edit.key, add=add, remove=remove)
    if edit.parent is not None:
        await writer.set_parent(edit.key, keys.get(edit.parent, edit.parent))
    for dep in edit.depends_on:
        await writer.add_blocker(edit.key, keys.get(dep, dep))
    if edit.ready is not None:
        await writer.advance_status(edit.key, _status(edit.ready))
    return dropped


async def _end_subject(writer: TaskWriter, proposal: Proposal, run_id: str, key: str, created: list[str]) -> str | None:
    """Write what the proposal's subject says of the session's tracker task `key`; return it when it was replaced."""
    if proposal.subject == SubjectFate.WAITS:
        for blocker in created:
            await writer.add_blocker(key, blocker)
    if proposal.subject != SubjectFate.REPLACED:
        return None
    await writer.close_with(key, superseded_comment(run_id, created), superseded_marker(run_id))
    return key


async def apply(  # noqa: PLR0913 - the session's task and what it is, who committed
    writer: TaskWriter,
    proposal: Proposal,
    run_id: str,
    task_key: str | None = None,
    *,
    idea: bool = False,
    human: bool = False,
    gate: bool = False,
    closed: bool = False,
    author: str = "",
    session_url: str = "",
) -> ApplyResult:
    """
    Write `proposal` through `writer`: the tasks to create in dependency order, the edits, the closes, then its subject.

    `task_key` is the planning session's own task (`idea`, `human`, `closed`: it is one; `gate`: a gate's chat's,
    the gated run's): a proposal whose subject does not fit it is refused (`ValueError`, `subject_refusal`) before
    anything is written; one that replaces it closes it last, one that makes it wait links it to each task created.
    `author` and `session_url` are who committed it and where, for the comment on each task it closes.
    """
    if task_key is None:
        problem = close_refusal(proposal.close, None)
    else:
        problem = subject_refusal(proposal, task_key, idea=idea, human=human, gate=gate, closed=closed)
    if problem is not None:
        raise ValueError(problem)
    keys: dict[str, str] = {}
    dropped: dict[str, list[str]] = {}
    ordered = proposal.ordered()
    found = await writer.find_marked([marker(run_id, task.ref) for task in ordered]) if ordered else {}
    for task in ordered:
        keys[task.ref], labels = await _create(writer, task, run_id, keys, found)
        if labels:
            dropped[keys[task.ref]] = labels
    for edit in proposal.edit:
        if labels := await _edit(writer, edit, keys):
            dropped[edit.key] = list(dict.fromkeys([*dropped.get(edit.key, []), *labels]))
    for close in proposal.close:
        comment = closed_comment(close, run_id, author, session_url)
        completed = close.action == CloseAction.DONE
        await writer.close_with(close.key, comment, closed_marker(run_id, close.key), completed=completed)
    replaced = None
    if task_key is not None and not is_internal(task_key):
        replaced = await _end_subject(writer, proposal, run_id, task_key, list(dict.fromkeys(keys.values())))
    return ApplyResult(
        created=keys,
        edited=[edit.key for edit in proposal.edit],
        closed=[close.key for close in proposal.close],
        dropped_labels=dropped,
        replaced=replaced,
    )
