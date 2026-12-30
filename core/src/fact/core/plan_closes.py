"""
The tasks a planning commit closes (`docs/spec/planning-sessions.md`, Closing tasks): the proposal's `close`.

Each is closed in one of the two ways a person can: `drop` (not planned) or `done` (completed, which lets what depends
on it start), after one comment with its reason. `closes_problem` is what the proposal alone decides, checked when it is
read; `close_refusal` what the session decides (its own task, a task outside the tracker), checked before anything lands
and before the first write; `fact.core.started_tasks` what fact's runs decide. `fact.core.proposal_apply` writes them.
"""

from collections.abc import Collection, Iterable, Sequence
from enum import StrEnum

from fact.core.gates import NOTE_MAX_CHARS
from fact.core.tasks.base import is_internal, parse_key
from pydantic import BaseModel, ConfigDict, Field


class CloseAction(StrEnum):
    """How a plan closes a task."""

    DROP = "drop"  # it will not be done: closed as not planned
    DONE = "done"  # the work is there already: closed as completed


class TaskClose(BaseModel):
    """An existing task of the tracker to close, and why."""

    model_config = ConfigDict(frozen=True)

    key: str = Field(description="The key of an existing task of the tracker.")
    action: CloseAction = Field(
        description="drop: it will not be done (closed as not planned); done: its work is there already (completed)."
    )
    reason: str = Field(
        pattern=r"\S",
        max_length=NOTE_MAX_CHARS,
        description="Why, in a line or two: fact comments it on the task before closing it.",
    )


def closes_problem(closes: Sequence[TaskClose], edited: Iterable[str], needed: Iterable[tuple[str, str]]) -> str | None:
    """
    Say why a proposal may not close these tasks, whatever the session; None when it may.

    `edited` are the keys it edits; `needed` each parent and blocker its tasks name, with the task naming it.
    """
    edits = {key.lower() for key in edited}
    seen: set[str] = set()
    for close in closes:
        key = close.key.lower()
        parse_key(close.key)
        if key in seen:
            return f"the proposal closes {close.key} twice"
        if key in edits:
            return f"the proposal both closes and edits {close.key}: do one"
        seen.add(key)
    dropped = {close.key.lower() for close in closes if close.action == CloseAction.DROP}
    named = next(((name, by) for name, by in needed if name.lower() in dropped), None)
    if named is None:
        return None
    name, by = named
    return f"the proposal drops {name}, which {by} has as its parent or blocker"


def close_refusal(closes: Sequence[TaskClose], task_key: str | None) -> str | None:
    """
    Say why the session on `task_key` may not close these tasks, naming each; None when it may.

    Only a planning session's commit closes tasks: with no `task_key` (a run nobody watches), nobody agreed to it.
    """
    if not closes:
        return None
    if task_key is None:
        return f"only a planning session's commit closes tasks: this run may not close {_named(closes)}"
    own = [close for close in closes if close.key.lower() == task_key.lower()]
    if own:
        return f"the proposal closes {_named(own)}, the session's own task: say what becomes of it in subject instead"
    internal = [close for close in closes if is_internal(close.key)]
    return untracked_refusal([close.key for close in internal])


def untracked_refusal(keys: Collection[str]) -> str | None:
    """Say that the tasks `keys` are not in the tracker, so nothing closes them; None without one."""
    return f"the proposal closes {', '.join(keys)}, not in the task tracker: remove it" if keys else None


def _named(closes: Sequence[TaskClose]) -> str:
    return ", ".join(close.key for close in closes)


def closed_marker(run_id: str, key: str) -> str:
    """Return the line ending the comment with which planning run `run_id` closed the task `key`."""
    return f"<!-- fact:closed {run_id}/{key} -->"


def closed_comment(close: TaskClose, run_id: str, author: str, session_url: str) -> str:
    """Return the comment before the close: who committed it, in which session, why, then its marker."""
    how = "Dropped" if close.action == CloseAction.DROP else "Closed as done"
    by = f"`{author}`" if author else "a person"
    session = f"[a planning session]({session_url})" if session_url else "a planning session"
    return f"{how} by {by} from fact, in {session}.\n\n{close.reason.strip()}\n\n{closed_marker(run_id, close.key)}\n"
