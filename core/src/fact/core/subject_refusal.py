"""
Whether a planning proposal fits what it says of its session's own tracker task (`docs/spec/planning-sessions.md`, A plan).

Checked before anything lands (`fact.sdk.planning`), and again before the first task is written
(`fact.core.tasks.proposals.apply`). What fact's own runs decide, such as a started task, is `fact.core.started_tasks`'.
"""

from fact.core.plan_subjects import AnswerAction, SubjectFate
from fact.core.proposal import Proposal
from fact.core.tasks.base import is_internal


def subject_refusal(proposal: Proposal, task_key: str, *, idea: bool = False, human: bool = False) -> str | None:
    """
    Say why committing `proposal` in a session on `task_key` does not fit what it says of that task; None when it fits.

    An internal task (a session task) is not in the tracker and needs nothing. A tracker task needs `subject`; only
    `updated` edits it, and must mark it planned or ready; `goes_on` needs the `answer`, `waits` and `replaced` a task
    created; an `answer` goes with `goes_on`, or as a Reschedule's instructions with `waits`. An `idea` is never left
    one: it is updated or replaced. A `human` task has no next run: it takes no Reschedule but to wait, and no
    instructions, as its card (`_human_refusal`).
    """
    if is_internal(task_key):
        return None
    subject, answer = proposal.subject, proposal.answer
    if subject is None:
        return f"the proposal does not say what becomes of {task_key}: set subject"
    edits = [edit for edit in proposal.edit if edit.key == task_key]
    checks = [
        (
            idea and subject not in {SubjectFate.UPDATED, SubjectFate.REPLACED},
            f"{task_key} is an idea and never stays one: set subject to updated or replaced",
        ),
        (
            bool(edits) and subject != SubjectFate.UPDATED,
            f"the proposal edits {task_key} but its subject is {subject}: only updated edits it",
        ),
        (
            subject == SubjectFate.UPDATED and not any(edit.ready is not None for edit in edits),
            f"the proposal updates {task_key} but leaves it an idea: its edit must mark it planned or ready",
        ),
        (
            subject in {SubjectFate.WAITS, SubjectFate.REPLACED} and not proposal.create,
            f"{task_key} {subject} with no task created: create the tasks it is for",
        ),
        (
            subject == SubjectFate.GOES_ON and answer is None,
            f"{task_key} goes on, but the proposal gives no answer: set answer",
        ),
        (
            answer is not None and subject not in {SubjectFate.GOES_ON, SubjectFate.WAITS},
            f"the proposal answers {task_key} but its subject is {subject}: an answer goes with goes_on",
        ),
        (
            subject == SubjectFate.WAITS and answer is not None and answer.action != AnswerAction.RESCHEDULE,
            f"{task_key} waits for the new tasks: its answer can only be reschedule, with its instructions",
        ),
    ]
    problem = next((problem for failed, problem in checks if failed), None)
    return problem or (_human_refusal(proposal, task_key) if human else None)


def _human_refusal(proposal: Proposal, task_key: str) -> str | None:
    """Say why a human task cannot be given the proposal's answer: fact never runs it, so nothing would follow."""
    answer = proposal.answer
    if answer is None:
        return None
    if proposal.subject == SubjectFate.GOES_ON and answer.action == AnswerAction.RESCHEDULE:
        return f"{task_key} is a task for a person (type:human), fact never runs it: its answer is done or drop"
    if answer.instructions.strip():
        return f"{task_key} is a task for a person (type:human), fact never runs it: its answer takes no instructions"
    return None
