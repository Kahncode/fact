"""
Started tasks: a planning commit never edits a task a run has started (`docs/spec/planning-sessions.md`, Commit plan).

A task is started once a run that is not a planning run was started on it, whatever became of that run: its agent
works from the text it was given at its start, so an edit would never reach it and would leave the task saying
something other than what is being built. fact reads it from its own runs (`GET /api/v1/projects/{project}/started-tasks`,
the `read_started_tasks` control activity), never from the issue's status, which fact only writes.

`started_refusal` says why a proposal may not be written: an edit of a started task, the session's own included, or
the supersede of a session task one of whose runs (not the committing run itself) is still open. A started task whose
runs all ended may be superseded, and a new task may name a started one as its parent or blocker. Commit plan checks it
before the spec lands, and `apply_proposal` again before its first write, since a task may start in between.

Once a commit began writing tasks, a run created since never counts (`before`): the commit's own writes may have
started it (the scheduler starts the session's own task once an edit marks it ready), so a retry, or committing again
after a write failed halfway, finishes the rest rather than refusing what it wrote itself.
"""

from datetime import datetime

from fact.core.proposal import Proposal, SubjectFate
from fact.core.tasks.base import is_internal
from pydantic import BaseModel, ConfigDict, Field

STARTED_TASK_ERROR = "TaskStarted"  # the `ApplicationError` type of `apply_proposal`'s refusal


class StartedRun(BaseModel):
    """A run that is not a planning run, on `task_key`: `url` its run page (empty without `ui.url`), `open` not ended."""

    model_config = ConfigDict(frozen=True)

    task_key: str
    run_id: str
    url: str = ""
    open: bool
    created_at: datetime


class StartedTasks(BaseModel):
    """The runs that started the tasks asked about, oldest first; a task with none is not started."""

    model_config = ConfigDict(frozen=True)

    runs: list[StartedRun] = Field(default_factory=list)


class StartedTasksInput(BaseModel):
    """Read which of `keys` a run has started; `run_id` is the run asking, `project` the one whose tasks they are."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    project: str
    keys: list[str]


def checked_keys(proposal: Proposal, task_key: str | None) -> list[str]:
    """Return the tasks committing `proposal` would edit or supersede: what `started_refusal` needs the runs of."""
    keys = [edit.key for edit in proposal.edit]
    if _supersedes(proposal, task_key):
        keys.append(task_key)  # type: ignore[arg-type] - `_supersedes` checked it
    return list(dict.fromkeys(keys))


def started_refusal(
    proposal: Proposal, task_key: str | None, started: StartedTasks, own_run: str, before: datetime | None = None
) -> str | None:
    """
    Say why `proposal` may not be written, given the runs `started` on its tasks; None when it may.

    `task_key` is the session's own task, `own_run` the run committing it, which never counts; nor does a run created
    at or after `before`, when the commit began writing tasks (module docstring).
    """
    runs: dict[str, list[StartedRun]] = {}
    for run in started.runs:
        if run.run_id != own_run and (before is None or run.created_at < before):
            runs.setdefault(run.task_key, []).append(run)
    problems: list[str] = []
    edited = [key for key in dict.fromkeys(edit.key for edit in proposal.edit) if key in runs]
    if edited:
        named = "; ".join(_named(key, runs[key]) for key in edited)
        problems.append(
            f"fact never edits a task a run has started, and the proposal edits {named}. Remove these edits: propose "
            "a new task for new or different work (it may name a started task as its parent or blocker), or send the "
            "run an instruction for a correction"
        )
        if task_key in edited and not any(run.open for run in runs[task_key]):
            problems.append(f"{task_key}'s run ended: supersede it rather than edit it")
    if _supersedes(proposal, task_key) and (open_run := next((r for r in runs.get(task_key, []) if r.open), None)):
        problems.append(
            f"{task_key} cannot be superseded while its run {_run_label(open_run)} is open: send the run an "
            "instruction, or stop it before committing again"
        )
    return ". ".join(problems) + "." if problems else None


def _supersedes(proposal: Proposal, task_key: str | None) -> bool:
    return task_key is not None and not is_internal(task_key) and proposal.subject == SubjectFate.SUPERSEDE


def _named(key: str, runs: list[StartedRun]) -> str:
    """Name the task with the run that holds it: its open run, else the one that started it."""
    run = next((r for r in runs if r.open), runs[0])
    state = "still open" if run.open else "ended"
    return f"{key} (run {_run_label(run)}, {state})"


def _run_label(run: StartedRun) -> str:
    return run.url or run.run_id
