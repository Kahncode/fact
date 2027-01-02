"""
Which chats are open and which ended, as SQL (`docs/spec/ui-chats.md`, Chats; `docs/spec/chat-history.md`).

The one rule both lists read: `open_chat` is the Chats list's (`fact.api.chats`, whose docstring says what settles a
chat), `ended_chat` its History's (`fact.api.chat_history`). Each is a condition on a run, so a query selects, orders
and limits on it and reads no other chat.

A chat may take several session runs, as a message to a draft starts the next one: they are one chat, which ended as its
last run did, whatever work run went between them. Discard marks that last run alone, so a draft that a later, discarded run went on with is discarded too.
"""

from fact.api.counted_runs import open_or_started
from fact.core.conversation_models import TaskMessage
from fact.core.enums import OPEN_RUN_STATUSES, ChangeSetState, RunOutcome, RunStatus, RunTrigger
from fact.core.models import MirroredTask, Run, RunOutputRow
from fact.core.run_output_keys import ANSWERED, CHANGE_SET_KEY, DISCARDED, ENDED, PROPOSAL_KEY, SETTLED_PROPOSALS
from fact.core.tasks import GATE_CHAT_TASK_KEY, RESULTS_CHAT_KEY
from sqlalchemy import ColumnElement, and_, exists, func, or_
from sqlalchemy.orm import aliased


def same_task(one: type[Run], other: type[Run]) -> ColumnElement[bool]:
    """Match the runs of one task, whatever the case of its key."""
    return and_(one.project_id == other.project_id, func.lower(one.task_key) == func.lower(other.task_key))


def said_in_chat() -> ColumnElement[bool]:
    """Match the messages of a chat's sessions, not those its task's work runs recorded beside it in the conversation."""
    of_work = aliased(Run)
    return ~exists().where(of_work.id == TaskMessage.run_id, of_work.trigger != RunTrigger.PLAN)


def _newer(one: type[Run], other: type[Run]) -> ColumnElement[bool]:
    return or_(one.created_at > other.created_at, and_(one.created_at == other.created_at, one.id > other.id))


def _proposal_is(run: type[Run], *states: str) -> ColumnElement[bool]:
    query = exists().where(RunOutputRow.run_id == run.id, RunOutputRow.key == PROPOSAL_KEY)
    return query.where(RunOutputRow.state.in_(states)).correlate(run)


def _pr_open(run: type[Run]) -> ColumnElement[bool]:
    """Match the committed sessions whose `.fact/` PR is open: their change set, which only its PR's end settles."""
    query = exists().where(RunOutputRow.run_id == run.id, RunOutputRow.key == CHANGE_SET_KEY)
    is_open = query.where(RunOutputRow.state == ChangeSetState.OPEN).correlate(run)
    return and_(run.status == RunStatus.FINISHED, run.outcome == RunOutcome.SUCCEEDED, is_open)


def _task_closed(run: type[Run]) -> ColumnElement[bool]:
    """
    Match the chats settled by their task's closing, once their run ended: those that started before it.

    One a message went on with after the closing is settled by itself alone. A gate's chat and one on results are
    settled once their task is closed, even while their run still ends.
    """
    # correlated to the run alone: a query may join the task itself
    task = exists().where(func.lower(MirroredTask.key) == func.lower(run.task_key)).correlate(run)
    is_open = task.where(MirroredTask.state == "open")
    went_on = task.where(MirroredTask.closed_at < run.created_at)  # never of a task whose closing time is not known
    ends_with_task = or_(*(run.task_key.regexp_match(key.pattern) for key in (GATE_CHAT_TASK_KEY, RESULTS_CHAT_KEY)))
    return and_(~is_open, or_(ends_with_task, and_(run.status == RunStatus.FINISHED, task, ~went_on)))


def _newer_session(run: type[Run]) -> ColumnElement[bool]:
    """Match the runs a newer session of their task followed; a work run goes beside a chat and changes nothing of it."""
    later = aliased(Run)
    return exists().where(
        same_task(later, run), _newer(later, run), open_or_started(later), later.trigger == RunTrigger.PLAN
    )


def open_chat(run: type[Run] = Run) -> ColumnElement[bool]:
    """
    Match the last run of each chat not settled: its task's newest session run that is open or started.

    A committed chat whose `.fact/` PR is open stays whatever its plan did to its task, closed included: only the PR's
    end, or a newer session, settles it.
    """
    pr_open = _pr_open(run)
    uncommitted = or_(run.status.in_(OPEN_RUN_STATUSES), run.outcome.is_(None), run.outcome != RunOutcome.SUCCEEDED)
    return and_(
        run.trigger == RunTrigger.PLAN,
        open_or_started(run),
        or_(uncommitted, pr_open),
        ~_proposal_is(run, *SETTLED_PROPOSALS),
        ~_newer_session(run),
        or_(pr_open, ~_task_closed(run)),
    )


def _kept_chat(run: type[Run]) -> ColumnElement[bool]:
    """Match the last session run of each chat that was not discarded, open or not."""
    settled = or_(run.outcome == RunOutcome.SUCCEEDED, _proposal_is(run, ANSWERED, ENDED))
    return and_(
        run.trigger == RunTrigger.PLAN,
        open_or_started(run),
        or_(settled, ~_newer_session(run)),  # else the next session went on with it
        ~_proposal_is(run, DISCARDED),
    )


def ended_chat(run: type[Run] = Run) -> ColumnElement[bool]:
    """Match one run per task whose chats all ended: the last session run of its newest chat not discarded."""
    later = aliased(Run)
    return and_(
        _kept_chat(run),
        run.ended_at.is_not(None),
        ~exists().where(same_task(later, run), _newer(later, run), _kept_chat(later)),
        ~open_chat(run),
    )
