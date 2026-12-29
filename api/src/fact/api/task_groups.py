"""
Where a task stands, as SQL over its mirror row and `ProjectFacts`: its group in the Queue view and the state it shows.

`queue_group` gives the groups of `docs/spec/ui-tasks.md`, Queue, in the order the scheduler reads what holds a task
(`fact.api.candidates`): a person, its parent, its dependencies, the failure cap, an open chat, then what holds its whole
project. It is NULL for a task not in the queue. `shown_state` is the UI's one state of a task (Task state), which the
UI writes for each row from the row's fields (`web/src/lib/task-status.ts`): both change together.
"""

from collections.abc import Collection

from fact.api.mirror.compute import labels_name
from fact.api.mirror.conditions import (
    Condition,
    blocked,
    idea,
    marked_ready,
    needs_human,
    offered,
    running,
    waits,
)
from fact.api.task_facts import ProjectFacts
from fact.api.task_filter import QueueGroup, ShownState
from fact.core.enums import ChangeSetState, OutputType
from fact.core.holds import NEEDS_HUMAN
from fact.core.models import Run, RunOutputRow
from fact.core.scheduler import Hold
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks.github_fields import PLANNED_LABEL
from sqlalchemy import ColumnElement, and_, case, exists, false, func, literal, not_, null, or_, select

# a paused project's tasks keep their order, as its queue goes on once it resumes
_PROJECT_GROUPS = {
    Hold.BUDGET: QueueGroup.budget,
    Hold.INCOMPATIBLE: QueueGroup.incompatible,
    Hold.FACTORY: QueueGroup.factory,
    Hold.POOL_PAUSED: QueueGroup.not_started,
}
_DROPPED = ("not_planned", "duplicate", "dropped")  # close reasons of a task closed without being done


def among(keys: Collection[str]) -> Condition:
    """Whether the row's key is one of `keys`, lower-cased."""
    return func.lower(MirroredTask.key).in_(sorted(keys)) if keys else false()


def queue_group(facts: ProjectFacts, joined: Collection[str] = ()) -> ColumnElement[str | None]:
    """Return the row's group in the Queue view; `joined`: the held tasks that join Next up optimistically."""
    startable = QueueGroup.not_started if facts.member is None else QueueGroup.next
    if facts.hold is not None:
        startable = _PROJECT_GROUPS.get(facts.hold, startable)
    return case(
        (MirroredTask.state != "open", null()),
        (and_(running(), among(facts.gate)), QueueGroup.asking.value),
        (and_(running(), among(facts.paused)), QueueGroup.paused.value),
        (running(), QueueGroup.running.value),
        (not_(marked_ready()), null()),
        (among(joined), QueueGroup.next.value),
        (labels_name(NEEDS_HUMAN), QueueGroup.needs_you.value),
        (not_(offered()), QueueGroup.not_started.value),
        (MirroredTask.gated_by.is_not(None), QueueGroup.parent_not_ready.value),
        (and_(waits(), MirroredTask.waits_on_sub_issues.is_(True)), QueueGroup.open_sub_issues.value),
        (waits(), QueueGroup.waiting.value),
        (among(facts.capped), QueueGroup.needs_you.value),
        (among(facts.chats), QueueGroup.chat_open.value),
        else_=literal(startable.value),
    )


def startable(capped: Collection[str], chats: Collection[str]) -> Condition:
    """Whether nothing of an offered row's own holds it: the scheduler starts it once its project and pools allow."""
    return and_(not_(labels_name(NEEDS_HUMAN)), not_(blocked()), not_(among(capped)), not_(among(chats)))


def _merged() -> Condition:
    """Whether a change set of one of the task's runs merged."""
    outputs = select(RunOutputRow.id).join(Run, Run.id == RunOutputRow.run_id)
    merged = and_(RunOutputRow.output_type == OutputType.CHANGE_SET, RunOutputRow.state == ChangeSetState.MERGED)
    return exists(outputs.where(Run.task_key == MirroredTask.key, merged))


def closed_state() -> ColumnElement[str]:
    """Return which closed state the UI shows a closed row in: done, dropped or closed."""
    reason = func.coalesce(MirroredTask.close_reason, "")
    return case(
        (reason.in_(_DROPPED), ShownState.dropped.value),
        (or_(reason == "completed", and_(reason == "", _merged())), ShownState.done.value),
        else_=ShownState.closed.value,
    )


def shown_state(facts: ProjectFacts) -> ColumnElement[str]:
    """Return the one state the UI shows the row in."""
    planning, held = among(facts.planning), needs_human()
    capped = and_(offered(), not_(blocked()), among(facts.capped))
    schedule_on = and_(MirroredTask.cron.is_not(None), not_(labels_name(PLANNED_LABEL)))
    return case(
        (MirroredTask.state == "closed", closed_state()),
        (and_(running(), planning, not_(held)), ShownState.planning.value),  # a chat never releases a hold
        (and_(running(), not_(planning), among(facts.gate)), ShownState.needs_you.value),
        (and_(running(), not_(planning), among(facts.review)), ShownState.in_review.value),
        (and_(running(), not_(planning), among(facts.paused)), ShownState.paused.value),
        (and_(running(), not_(planning)), ShownState.running.value),
        (held, ShownState.needs_you.value),
        (idea(), ShownState.idea.value),
        (capped, ShownState.needs_you.value),
        (or_(marked_ready(), schedule_on), ShownState.ready.value),
        else_=ShownState.planned.value,
    )
