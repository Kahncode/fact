"""
The demo snapshot's moment (`docs/spec/demo.md`, The demo: one moment): the project as it was at `--at`.

Whatever was created after it is cut: runs and their steps, outputs, notifications, messages and instructions, tasks
no run kept names, and what the Improve tab reads (benchmark tasks and points, comparisons, exposures, scores and scorers); a
benchmark task or a scorer deleted later is there again. What was still open then is open again: a run, a step, a notification resolved or read later, a
task closed later, a change set merged or closed later; a step that started later is cut, and a run that started later
is queued. Old task labels were not recorded, so the queue is rebuilt: a task whose first run started after the moment
is ready. Trust is kept only while a task is open, so a ready task opened again is trusted again: a run of it started
later, or it ran before. Each run's totals are summed again over its steps left (`recompute_totals`), as the API does.
"""

from collections.abc import Iterable
from datetime import datetime
from typing import Any

from fact.api.mirror.issue import TRUSTED
from fact.api.run_predicates import MergedBy, merged_by
from fact.api.unknown_costs import has_unknown_cost
from fact.core.benchmarks import BenchmarkPoint, BenchmarkRun, BenchmarkTask
from fact.core.comparisons import Comparison, ComparisonTask
from fact.core.conversation_models import PendingInstruction, TaskMessage
from fact.core.enums import ChangeSetState, MergeReview, OutputType, RunOutcome, RunStatus, StepStatus
from fact.core.exposures import RunExposure
from fact.core.models import Notification, Run, Step
from fact.core.models import RunOutputRow as RunOutput
from fact.core.run_output_keys import MERGE_REVIEW_FIELD
from fact.core.score_models import RunScore
from fact.core.scorers import ScorerRow
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks.github_fields import PLANNED_LABEL, READY_LABEL
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

NEEDS_HUMAN_LABEL = "fact:needs-human"
OLD_RETRY = ". Approve to try again, reject to end the run."  # checks out of fixes, before fact 0.24.2
OLD_GATE_LINE = "\n\nApprove or reject it in the inbox."  # a gate's notification, before 13 Dec 2026
WAITING_EXECUTORS = frozenset({"gate", "human"})  # a step at a gate waits on a person


def _after(value: datetime | None, at: datetime) -> bool:
    return value is not None and value > at


def delete_runs(session: Session, ids: Iterable[str]) -> None:
    """Delete these runs and every row naming them (a score they wrote too); an instruction they took is pending again."""
    ids = list(ids)
    if not ids:
        return
    for model in (Step, RunOutput, Notification, TaskMessage, BenchmarkRun, RunExposure, RunScore):
        session.execute(delete(model).where(model.run_id.in_(ids)))
    session.execute(delete(RunScore).where(RunScore.scoring_run_id.in_(ids)))
    for instruction in session.scalars(select(PendingInstruction).where(PendingInstruction.run_id.in_(ids))):
        instruction.run_id = None
    session.execute(delete(Run).where(Run.id.in_(ids)))


def apply_moment(session: Session, at: datetime) -> dict[str, int]:
    """Put the project's rows as they were at `at`; return what changed, counted."""
    runs = list(session.scalars(select(Run)))
    first_start = _first_starts(runs)
    cut = [r.id for r in runs if r.created_at > at]
    delete_runs(session, cut)
    session.flush()
    kept = [r for r in runs if r.id not in set(cut)]
    reopened = sum(_reopen_run(session, run, at) for run in kept)
    counts = {"runs cut": len(cut), "runs open again": reopened}
    counts |= _events(session, at)
    counts |= _improve(session, at)
    counts |= _tasks(session, at, first_start, {r.task_key for r in kept})
    return counts


def _first_starts(runs: list[Run]) -> dict[str, datetime]:
    first: dict[str, datetime] = {}
    for run in runs:
        start = run.started_at or run.created_at
        if run.task_key not in first or start < first[run.task_key]:
            first[run.task_key] = start
    return first


def _reopen_run(session: Session, run: Run, at: datetime) -> bool:
    """Cut the run's steps that started later, open those still going then, and the run; True when it was ended."""
    steps = list(session.scalars(select(Step).where(Step.run_id == run.id)))
    for step in steps:
        if _after(step.started_at or step.queued_at, at):
            session.delete(step)
        elif _after(step.ended_at, at):
            step.ended_at, step.outcome, step.outputs = None, None, _open_gate(step)
            step.status = StepStatus.WAITING if step.executor in WAITING_EXECUTORS else StepStatus.RUNNING
    for output in session.scalars(select(RunOutput).where(RunOutput.run_id == run.id)):
        if output.created_at > at:
            session.delete(output)
        elif _after(output.updated_at, at) and output.output_type == OutputType.CHANGE_SET:
            output.state, output.updated_at = ChangeSetState.OPEN, at
    session.flush()
    if _after(run.started_at, at):
        ended = run.ended_at is not None
        run.started_at, run.status, run.holds_slot = None, RunStatus.QUEUED, False
        run.ended_at, run.outcome, run.end = None, None, None
        return ended
    if not _after(run.ended_at, at):
        return False
    run.ended_at, run.outcome, run.end = None, None, None
    left = session.scalars(select(Step.status).where(Step.run_id == run.id)).all()
    run.status = RunStatus.WAITING if StepStatus.WAITING in left else RunStatus.RUNNING
    return True


def _open_gate(step: Step) -> dict[str, Any] | None:
    """Return the outputs of a gate still open, as it had them then: what it asks, without the answer given later."""
    asked = step.inputs or {}
    if step.executor != "gate" or "details" not in asked:
        return None
    return {"gate_id": f"{step.stage_id}-{step.attempt}", "stage": asked.get("stage"), "details": asked["details"]}


def word_gates(session: Session) -> int:
    """
    Word the gates older fact versions recorded as today's do, so their cards name today's buttons; return how many.

    Checks out of fixes asked to approve or reject and named no need, and every gate's notification ended with a line
    saying to approve or reject it.
    """
    worded = 0
    for step in session.scalars(select(Step).where(Step.executor == "gate")):
        for field in ("inputs", "outputs"):
            held = getattr(step, field) or {}
            details = held.get("details") or {}
            if OLD_RETRY in str(details.get("summary", "")):
                new = {**details, "summary": details["summary"].replace(OLD_RETRY, "."), "human_need": "retry"}
                setattr(step, field, {**held, "details": new})
                worded += field == "inputs"
    for item in session.scalars(select(Notification).where(Notification.notification_type == "gate_waiting")):
        item.body = item.body.removesuffix(OLD_GATE_LINE).replace(OLD_RETRY, ".")
    return worded


def _events(session: Session, at: datetime) -> dict[str, int]:
    """Cut the notifications, messages and instructions made later; open the notifications resolved or read later."""
    cut = 0
    for model, column in (
        (Notification, Notification.created_at),
        (TaskMessage, TaskMessage.at),
        (PendingInstruction, PendingInstruction.at),
    ):
        cut += session.execute(delete(model).where(column > at)).rowcount
    reopened = 0
    for notification in session.scalars(select(Notification)):
        if _after(notification.resolved_at, at):
            notification.resolved_at = None
            reopened += 1
        if _after(notification.read_at, at):
            notification.read_at = None
    later = select(Run.id).where(Run.started_at.is_(None))  # an instruction a queued run will take is still pending
    for instruction in session.scalars(select(PendingInstruction).where(PendingInstruction.run_id.in_(later))):
        instruction.run_id = None
    return {"notifications, messages and instructions cut": cut, "notifications open again": reopened}


def _improve(session: Session, at: datetime) -> dict[str, int]:
    """
    Cut the benchmark tasks and points, comparisons, exposures, scores and scorers made later.

    Bring back those deleted later; a comparison that ended later goes on.
    """
    later = select(BenchmarkPoint.id).where(BenchmarkPoint.created_at > at)
    session.execute(delete(BenchmarkRun).where(BenchmarkRun.point_id.in_(later)))
    later = select(Comparison.id).where(Comparison.started_at > at)
    session.execute(delete(ComparisonTask).where(ComparisonTask.comparison_id.in_(later)))
    for row in session.scalars(select(Comparison).where(Comparison.ended_at > at)):
        row.ended_at = row.ending = row.end_reason = None
    cut = 0
    for model, column in (
        (Comparison, Comparison.started_at),
        (BenchmarkTask, BenchmarkTask.created_at),
        (BenchmarkPoint, BenchmarkPoint.created_at),
        (RunExposure, RunExposure.recorded_at),
        (RunScore, RunScore.recorded_at),
        (ScorerRow, ScorerRow.created_at),
    ):
        cut += session.execute(delete(model).where(column > at)).rowcount
    back = 0
    for model in (BenchmarkTask, ScorerRow):
        for row in session.scalars(select(model).where(model.deleted_at > at)):
            row.deleted_at = None
            back += 1
    return {"benchmark tasks, points, comparisons, exposures, scores and scorers cut": cut, "deleted later, kept": back}


def _tasks(session: Session, at: datetime, first_start: dict[str, datetime], named: set[str]) -> dict[str, int]:
    """Cut the tasks made later that no run names, open those closed later, and mark ready those first run later."""
    cut = reopened = ready = 0
    for task in session.scalars(select(MirroredTask)):
        if task.created_at is not None and task.created_at > at and task.key not in named:
            session.delete(task)
            cut += 1
            continue
        if _after(task.closed_at, at):
            task.state, task.close_reason, task.closed_at = "open", None, None
            reopened += 1
        start = first_start.get(task.key)
        if start is not None and start > at and task.key not in named:
            labels = [n for n in task.labels or [] if n.lower() not in {PLANNED_LABEL, NEEDS_HUMAN_LABEL, READY_LABEL}]
            task.labels, task.held_for, task.state = [*labels, READY_LABEL], None, "open"
            ready += 1
        if task.state == "open" and task.trust is None and READY_LABEL in (task.labels or []):
            task.trust = TRUSTED
    return {"tasks cut": cut, "tasks open again": reopened, "tasks ready again": ready}


def record_merges(session: Session) -> int:
    """
    Record as auto merged each change set merged by a run no person acted on, where nothing says how; return how many.

    Runs older than the record of how a change set merged have none, and Insights counts those as human reviews. Only
    the run's own history fills it: it succeeded and Insights already counts its merge under "No human action" (no gate
    answered, no human touch, no wait for a review). Any other stays without a record.
    """
    merged = (
        select(RunOutput)
        .join(Run, Run.id == RunOutput.run_id)
        .where(
            RunOutput.output_type == OutputType.CHANGE_SET,
            RunOutput.state == ChangeSetState.MERGED,
            Run.outcome == RunOutcome.SUCCEEDED,
            merged_by(MergedBy.NO_PERSON),
        )
    )
    recorded = 0
    for output in session.scalars(merged):
        if not (output.data or {}).get(MERGE_REVIEW_FIELD):
            output.data = {**(output.data or {}), MERGE_REVIEW_FIELD: MergeReview.AUTO_MERGED.value}
            recorded += 1
    return recorded


def recompute_totals(session: Session) -> None:
    """Sum each run's totals over its finished steps, as `fact.api.run_totals.recompute_totals` does."""
    for run in session.scalars(select(Run)):
        finished = [
            s for s in session.scalars(select(Step).where(Step.run_id == run.id)) if s.status == StepStatus.FINISHED
        ]
        run.machine_seconds = sum(_machine_seconds(s) for s in finished)
        run.human_wait_seconds = sum(s.wait_seconds or 0.0 for s in finished)
        run.tokens_in = sum(s.tokens_in or 0 for s in finished)
        run.tokens_out = sum(s.tokens_out or 0 for s in finished)
        run.cache_read_tokens = sum(s.cache_read_tokens or 0 for s in finished)
        run.cache_write_tokens = sum(s.cache_write_tokens or 0 for s in finished)
        run.cost_usd = sum((s.cost_usd for s in finished if s.cost_usd is not None), start=0)
        run.cost_unknown_steps = sum(1 for s in finished if has_unknown_cost(s))


def _machine_seconds(step: Step) -> float:
    if step.started_at is None or step.ended_at is None:
        return 0.0
    return max((step.ended_at - step.started_at).total_seconds() - (step.wait_seconds or 0.0), 0.0)
