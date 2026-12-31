"""
Which chats are open and which ended, as SQL (`docs/spec/ui-chats.md`, Chats; `docs/spec/chat-history.md`).

The one rule both lists read: `open_chat` is the Chats list's (`fact.api.chats`, whose docstring says what settles a
chat), `ended_chat` its History's (`fact.api.chat_history`). Each is a condition on a run, so a query selects, orders
and limits on it and reads no other chat.

A chat may take several session runs, as a message to a draft starts the next one: they are one chat, which ended as its
last run did. Discard marks that last run alone, so a draft that a later, discarded run went on with is discarded too.
"""

from fact.api.counted_runs import open_or_started
from fact.core.enums import OPEN_RUN_STATUSES, ChangeSetState, RunOutcome, RunStatus, RunTrigger
from fact.core.models import MirroredTask, Run, RunOutputRow
from fact.core.run_output_keys import ANSWERED, CHANGE_SET_KEY, DISCARDED, PROPOSAL_KEY, SETTLED_PROPOSALS
from fact.core.tasks import EDIT_TASK_KEY, GATE_CHAT_TASK_KEY, RESULTS_CHAT_KEY
from sqlalchemy import ColumnElement, and_, exists, func, or_, select
from sqlalchemy.orm import aliased


def same_task(one: type[Run], other: type[Run]) -> ColumnElement[bool]:
    """Match the runs of one task, whatever the case of its key."""
    return and_(one.project_id == other.project_id, func.lower(one.task_key) == func.lower(other.task_key))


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


def _task_closed(run: type[Run], own_pr: ColumnElement[bool]) -> ColumnElement[bool]:
    """
    Match the chats settled by their task: closed, once their run ended.

    A gate's chat and one on results are settled even while their run still ends, and so is a PR in review.
    """
    # correlated to the run alone: a query may join the task itself
    task = exists().where(func.lower(MirroredTask.key) == func.lower(run.task_key)).correlate(run)
    is_open = task.where(MirroredTask.state == "open")
    ends_with_task = or_(*(run.task_key.regexp_match(key.pattern) for key in (GATE_CHAT_TASK_KEY, RESULTS_CHAT_KEY)))
    finished = run.status == RunStatus.FINISHED
    in_review = and_(own_pr, finished, run.outcome == RunOutcome.SUCCEEDED)
    return and_(~is_open, or_(ends_with_task, in_review, and_(finished, task)))


def open_chat(run: type[Run] = Run) -> ColumnElement[bool]:
    """
    Match the last run of each chat not settled: its task's newest run that is open or started, a session's.

    A committed chat whose `.fact/` PR is open stays whatever its plan did to its task: closed, or started since. Only
    the PR's end, or a newer session, settles it.
    """
    later = aliased(Run)
    # a chat that opens its own PR stays once its run succeeded: an AI edit's, a results chat's
    own_pr = or_(*(run.task_key.regexp_match(key.pattern) for key in (EDIT_TASK_KEY, RESULTS_CHAT_KEY)))
    pr_open = and_(~own_pr, _pr_open(run))
    uncommitted = or_(run.status.in_(OPEN_RUN_STATUSES), run.outcome.is_(None), run.outcome != RunOutcome.SUCCEEDED)
    return and_(
        run.trigger == RunTrigger.PLAN,
        open_or_started(run),
        or_(uncommitted, own_pr, pr_open),
        ~_proposal_is(run, *SETTLED_PROPOSALS),
        ~exists().where(
            same_task(later, run),
            _newer(later, run),
            open_or_started(later),
            or_(~pr_open, later.trigger == RunTrigger.PLAN),
        ),
        or_(pr_open, ~_task_closed(run, own_pr)),
    )


def _kept_chat(run: type[Run]) -> ColumnElement[bool]:
    """Match the last session run of each chat that was not discarded, open or not."""
    after = aliased(Run)
    next_trigger = (
        select(after.trigger)
        .where(same_task(after, run), _newer(after, run), open_or_started(after))
        .order_by(after.created_at, after.id)
        .limit(1)
        .scalar_subquery()
    )
    settled = or_(run.outcome == RunOutcome.SUCCEEDED, _proposal_is(run, ANSWERED))
    return and_(
        run.trigger == RunTrigger.PLAN,
        open_or_started(run),
        or_(settled, func.coalesce(next_trigger, "") != RunTrigger.PLAN),  # else the next session went on with it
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
