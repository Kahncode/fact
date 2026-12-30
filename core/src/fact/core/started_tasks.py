"""
Started tasks: a planning commit never edits a task a run has started (`docs/spec/planning-sessions.md`, Commit plan).

A task is started once a run that is not a planning run was started on it, whatever became of that run: its agent
works from the text it was given at its start, so an edit would never reach it and would leave the task saying
something other than what is being built. fact reads it from its own runs (`GET /api/v1/projects/{project}/started-tasks`,
the `read_started_tasks` control activity), never from the issue's status, which fact only writes.

`started_refusal` says why a proposal may not be written: an edit of a started task, the session's own included, or a
session task replaced or made to wait while one of its runs (not the committing run itself) is open and not waiting at
a gate, a task the plan closes (`fact.core.plan_closes`) or the session's own dropped (`goes_on` with Drop) while one is open or left its change set open, as the card's Drop refuses. A run waiting at a gate is ended by the commit (`fact.api.routers.plan_endings`), and a started task whose runs
all ended may be replaced or made to wait; a new task may name a started one as its parent or blocker. Commit plan checks it
before the spec lands, and `apply_proposal` again before its first write, since a task may start in between.

Closing also needs the task to be an issue of the tracker: `CheckedTasks.untracked` are those that are not.

Once a commit began writing tasks, a run created since never counts for an edit or the session's task (`before`): the commit's own writes may have
started it (the scheduler starts the session's own task once an edit marks it ready), so a retry, or committing again
after a write failed halfway, finishes the rest rather than refusing what it wrote itself. A task to close is refused all the same: nothing closes a
task under a run.
"""

from datetime import datetime

from fact.core.plan_closes import untracked_refusal
from fact.core.plan_subjects import AnswerAction, SubjectFate
from fact.core.proposal import Proposal
from fact.core.tasks.base import is_internal
from pydantic import BaseModel, ConfigDict, Field

# the `ApplicationError` type of `apply_proposal`'s refusal; its one detail is the attempt refused (1: nothing written)
STARTED_TASK_ERROR = "TaskStarted"
_ENDED = {SubjectFate.REPLACED: "replaced", SubjectFate.WAITS: "made to wait"}  # for a refusal's words


class StartedRun(BaseModel):
    """
    A run that is not a planning run, on `task_key`: `url` its run page (empty without `ui.url`), `open` not ended.

    `waiting`: it is open and waits at a gate for a person's answer; `in_review`: its change set is open, its PRs
    neither merged nor closed.
    """

    model_config = ConfigDict(frozen=True)

    task_key: str
    run_id: str
    url: str = ""
    open: bool
    waiting: bool = False
    in_review: bool = False
    created_at: datetime


class StartedTasks(BaseModel):
    """The runs that started the tasks asked about, oldest first; a task with none is not started."""

    model_config = ConfigDict(frozen=True)

    runs: list[StartedRun] = Field(default_factory=list)


class StartedTasksInput(BaseModel):
    """
    Read which of `keys` a run has started; `run_id` is the run asking, `project` the one whose tasks they are.

    `closes` are those the plan closes, each looked up in the task tracker too.
    """

    model_config = ConfigDict(frozen=True)

    run_id: str
    project: str
    keys: list[str]
    closes: list[str] = Field(default_factory=list)


class CheckedTasks(StartedTasks):
    """The started tasks as the commit's check reads them, with the tasks it closes that the tracker does not have."""

    untracked: list[str] = Field(default_factory=list)


def started_input(proposal: Proposal, task_key: str | None, run_id: str, project: str) -> StartedTasksInput:
    """Return what the check of `proposal` reads: `checked_keys`, and the tasks it closes."""
    closes = [close.key for close in proposal.close]
    return StartedTasksInput(run_id=run_id, project=project, keys=checked_keys(proposal, task_key), closes=closes)


def checked_keys(proposal: Proposal, task_key: str | None) -> list[str]:
    """Return the tasks committing `proposal` would edit, close, replace, make wait or drop: what `started_refusal` needs the runs of."""
    keys = [*(edit.key for edit in proposal.edit), *(close.key for close in proposal.close)]
    if task_key is not None and (_ends(proposal, task_key) or _drops(proposal, task_key)):
        keys.append(task_key)
    return list(dict.fromkeys(keys))


def started_refusal(
    proposal: Proposal, task_key: str | None, started: CheckedTasks, own_run: str, before: datetime | None = None
) -> str | None:
    """
    Say why `proposal` may not be written, given the runs `started` on its tasks; None when it may.

    `task_key` is the session's own task, `own_run` the run committing it, which never counts; nor does a run created
    at or after `before`, when the commit began writing tasks, but for a task to close (module docstring).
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
            problems.append(f"{task_key}'s run ended: replace it, or make it wait for new tasks, rather than update it")
    working = next((r for r in runs.get(task_key or "", []) if r.open and not r.waiting), None)
    if _ends(proposal, task_key) and proposal.subject is not None and working is not None:
        problems.append(
            f"{task_key} cannot be {_ENDED[proposal.subject]} while its run {_run_label(working)} is working: send the run "
            "an instruction, or stop it before committing again"
        )
    if _drops(proposal, task_key) and (dropped := _drop_refusal(runs.get(task_key or "", []))) is not None:
        problems.append(f"{task_key} cannot be dropped: {dropped}")
    problems += _close_refusals(proposal, started, own_run)
    return ". ".join(problems) + "." if problems else None


def _close_refusals(proposal: Proposal, started: CheckedTasks, own_run: str) -> list[str]:
    """Say why each task the proposal closes may not be: as Drop refuses it, or not in the tracker."""
    problems = [untracked] if (untracked := untracked_refusal(started.untracked)) is not None else []
    for close in proposal.close:
        runs = [r for r in started.runs if r.run_id != own_run and r.task_key.lower() == close.key.lower()]
        if (why := _drop_refusal(runs)) is not None:
            problems.append(f"{close.key} cannot be closed: {why}")
    return problems


def _ends(proposal: Proposal, task_key: str | None) -> bool:
    """Whether the commit replaces the session's tracker task or makes it wait: a run on it may then be ended."""
    ending = proposal.subject in {SubjectFate.REPLACED, SubjectFate.WAITS}
    return task_key is not None and not is_internal(task_key) and ending


def _drops(proposal: Proposal, task_key: str | None) -> bool:
    """Whether the commit answers the session's tracker task with Drop."""
    answer = proposal.answer if proposal.subject == SubjectFate.GOES_ON else None
    dropped = answer is not None and answer.action == AnswerAction.DROP
    return task_key is not None and not is_internal(task_key) and dropped


def _drop_refusal(runs: list[StartedRun]) -> str | None:
    """Say why a task with these runs may not be dropped, as its card's Drop does; None when it may."""
    if (going := next((r for r in runs if r.open), None)) is not None:
        return f"its run {_run_label(going)} is going: stop the run first"
    if (review := next((r for r in runs if r.in_review), None)) is not None:
        return f"the change set of its run {_run_label(review)} is open: close or merge its PR on GitHub"
    return None


def _named(key: str, runs: list[StartedRun]) -> str:
    """Name the task with the run that holds it: its open run, else the one that started it."""
    run = next((r for r in runs if r.open), runs[0])
    state = "still open" if run.open else "ended"
    return f"{key} (run {_run_label(run)}, {state})"


def _run_label(run: StartedRun) -> str:
    return run.url or run.run_id
