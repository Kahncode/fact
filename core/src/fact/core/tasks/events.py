"""
What each run event does to the task in its source: labels, comments, PR links, status and closing.

The `report_status` activity calls `report`; a source without a place for a write only logs it.
A run labels nothing while it goes: `run_started` comments the run link, and whether a run is in progress is read
from the runs in the database, never from a label.
A run end the scheduler does not retry (`HELD_ENDS`) holds the task: `hold` adds `fact:needs-human`, keeps
`fact:ready`, and comments why and how to release it. No event removes `fact:needs-human` but a gate's answer.
A run that failed with a gate open (`failed_asking`) keeps it, and comments that the answer is given in fact.
A run that succeeded with no change set, only the tasks it filed (`completed`: a design or an investigation whose
deliverable is its follow-ups), closes the task as completed and comments what it filed (`detail`), as `merged` does;
so does a run that ended `nothing_to_do` (the work was already there, or a person did it), its comment naming the run
and its reason (`detail`). A source whose task is never closed (a scheduled task) keeps it open for its next fire.
Only `run_started` (to in progress) and `prs_opened` (to in review) move the status, after the event's other writes.

The activity retries an event whole, so every comment of a run event carries its marker (`run_marker`,
`<!-- fact:run:<run id>:<event> -->`), and a retry finds the comment an earlier attempt posted instead of posting it
again. A run's events that may happen more than once (a second gate, a second change set) add what tells them apart.
"""

from fact.core.activity_inputs import ReportStatusInput
from fact.core.holds import HELD_ENDS, NEEDS_HUMAN, held_text
from fact.core.tasks.base import TaskSource, TaskStatus

__all__ = ["NEEDS_HUMAN", "hold", "report"]


def _run_link(spec: ReportStatusInput) -> str:
    return f"[{spec.run_id}]({spec.run_url})" if spec.run_url else spec.run_id


def run_marker(spec: ReportStatusInput) -> str:
    """
    Return the hidden marker of the run event's comment: `<!-- fact:run:<run id>:<event> -->`.

    A gate adds its id (`spec.event_key`) and `prs_opened` its PRs, since a run may open several gates or change sets.
    """
    discriminator = spec.event_key
    if spec.event == "prs_opened" and not discriminator:
        discriminator = ",".join(f"{pr.repo}#{pr.number}" for pr in spec.prs)
    suffix = f":{discriminator}" if discriminator else ""
    return f"<!-- fact:run:{spec.run_id}:{spec.event}{suffix} -->"


async def hold(source: TaskSource, key: str, comment: str, marker: str | None = None) -> None:
    """
    Hold the task for a person: add `fact:needs-human` (never removing `fact:ready`) and comment why.

    A run end passes its `marker`; a hold outside a run (the API's) is deduplicated by its caller and passes none.
    """
    await source.set_labels(key, add=[NEEDS_HUMAN], remove=[])
    await source.comment(key, comment, marker)


async def report(source: TaskSource, spec: ReportStatusInput) -> None:
    """Apply `spec.event` to task `spec.task_key` in `source`."""
    key = spec.task_key
    marker = run_marker(spec)
    match spec.event:
        case "run_started":
            await source.comment(key, f"fact started run {_run_link(spec)}.", marker)
            await source.advance_status(key, TaskStatus.in_progress)
        case "gate_opened":
            await source.set_labels(key, add=[NEEDS_HUMAN], remove=[])
            need = spec.detail or "a gate is open"
            await source.comment(key, f"Run {_run_link(spec)} is waiting for you: {need}.", marker)
        case "gate_answered":
            await source.set_labels(key, add=[], remove=[NEEDS_HUMAN])
        case (
            "failed_asking"
        ):  # added again: the gate's own report is best effort, and nothing may start before the answer
            where = f"[the Needs you card in fact]({spec.run_url})" if spec.run_url else "the Needs you card in fact"
            text = (
                f"Run {_run_link(spec)} failed while it waited for an answer. The question is still open: answer it on"
                f" {where}. No run reads the answers given here any more; the task's next run gets the one given in fact."
            )
            await hold(source, key, text, marker)
        case "prs_opened":
            await source.link_prs(key, spec.prs, marker)
            await source.advance_status(key, TaskStatus.in_review)
        case "merged":
            await source.close(key)
            await source.set_labels(key, add=[], remove=[NEEDS_HUMAN])
        case "completed":
            filed = spec.detail or "no task"
            await source.comment(key, f"Run {_run_link(spec)} succeeded with no change set; it filed {filed}.", marker)
            await source.close(key)
            await source.set_labels(key, add=[], remove=[NEEDS_HUMAN])
        case "nothing_to_do":
            reason = f": {spec.detail}" if spec.detail else "."
            await source.comment(key, f"Run {_run_link(spec)} found nothing to do{reason}", marker)
            await source.close(key)
            await source.set_labels(key, add=[], remove=[NEEDS_HUMAN])
        case "stopped" | "needs_human" | "pr_opened" | "closed":
            reason = f": {spec.detail}" if spec.detail else ""
            ended = f"Run {_run_link(spec)} ended {spec.event}{reason}."
            await hold(source, key, f"{ended}\n\n{held_text(key, HELD_ENDS[spec.event])}", marker)
