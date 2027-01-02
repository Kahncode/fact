"""
Whether a planning proposal fits what it says of its session's own tracker task (`docs/spec/planning-sessions.md`, A plan).

Checked before anything lands (`fact.sdk.planning`), and again before the first task is written
(`fact.core.proposal_apply.apply`). What fact's own runs decide, such as a started task, is `fact.core.started_tasks`'.
"""

from fact.core.plan_closes import close_refusal
from fact.core.plan_subjects import AnswerAction, SubjectFate
from fact.core.proposal import Proposal
from fact.core.tasks.base import is_internal


def subject_refusal(  # noqa: PLR0913 - what the session's task is, each a keyword
    proposal: Proposal,
    task_key: str,
    *,
    idea: bool = False,
    human: bool = False,
    gate: bool = False,
    closed: bool = False,
) -> str | None:
    """
    Say why committing `proposal` in a session on `task_key` does not fit what it says of that task; None when it fits.

    An internal task (a session task) is not in the tracker and needs nothing. A tracker task needs `subject`; only
    `updated` edits it, and must mark it planned or ready; `goes_on` needs the `answer`, `waits` and `replaced` a task
    created; an `answer` goes with `goes_on`, or as a Reschedule's instructions with `waits`. An `idea` is never left
    one: it is updated or replaced. A `human` task has no next run: it takes no Reschedule but to wait, and no
    instructions, as its card (`_human_refusal`). In a `gate`'s chat, `task_key` is the gated run's
    task (`_gate_refusal`). A `closed` task is left as it is (`_closed_refusal`). Whatever the task, the tasks the proposal closes are checked first (`close_refusal`).
    """
    if (problem := close_refusal(proposal.close, task_key)) is not None:
        return problem
    if gate:
        return _gate_refusal(proposal, task_key)
    if is_internal(task_key):
        return None
    if closed:
        return _closed_refusal(proposal, task_key)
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
            f"the proposal edits {task_key} but the subject is {subject}: only updated edits it",
        ),
        (
            subject == SubjectFate.UPDATED and not any(edit.ready is not None for edit in edits),
            f"the proposal updates {task_key} but leaves it an idea: the edit must mark it planned or ready",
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
            f"the proposal answers {task_key} but the subject is {subject}: an answer goes with goes_on",
        ),
        (
            subject == SubjectFate.WAITS and answer is not None and answer.action != AnswerAction.RESCHEDULE,
            f"{task_key} waits for the new tasks: the answer can only be reschedule, with the instructions",
        ),
    ]
    problem = next((problem for failed, problem in checks if failed), None)
    return problem or (_human_refusal(proposal, task_key) if human else None)


def _closed_refusal(proposal: Proposal, task_key: str) -> str | None:
    """Say why a plan made after its session's task closed does not leave that task as it is; None when it does."""
    if proposal.subject not in {None, SubjectFate.STAYS}:
        return f"{task_key} is closed and stays so, but the subject is {proposal.subject}: set subject to stays"
    if any(edit.key == task_key for edit in proposal.edit):
        return f"{task_key} is closed: the plan cannot edit it, create a task for what is left"
    if proposal.answer is not None:
        return f"{task_key} is closed: nothing waits for an answer on it, leave answer out"
    return None


def _gate_refusal(proposal: Proposal, task_key: str) -> str | None:
    """
    Say why a gate's chat's plan does not fit what it says of the task whose run waits at the gate; None when it fits.

    A run started the task, so nothing updates it. `goes_on` answers the gate with the `gate_answer`; `waits` may carry
    a Reschedule's instructions for the task's next run. An internal task (a scheduled one) is not in the tracker: it
    only stays or goes on.
    """
    subject, answer = proposal.subject, proposal.answer
    if subject is None:
        return f"the proposal does not say what becomes of {task_key}: set subject"
    ends = subject in {SubjectFate.WAITS, SubjectFate.REPLACED}
    checks = [
        (
            subject == SubjectFate.UPDATED or any(edit.key == task_key for edit in proposal.edit),
            f"{task_key} is started, the run waits at the gate: it cannot be updated, replace it or make it wait",
        ),
        (ends and is_internal(task_key), f"{task_key} is not in the tracker: it can only stay or go on"),
        (ends and not proposal.create, f"{task_key} {subject} with no task created: create the tasks it is for"),
        (
            subject == SubjectFate.GOES_ON and proposal.gate_answer is None,
            f"{task_key} goes on, but the proposal gives the gate no answer: set gate_answer",
        ),
        (
            subject != SubjectFate.GOES_ON and proposal.gate_answer is not None,
            f"the proposal answers the gate but the subject is {subject}: a gate_answer goes with goes_on",
        ),
        (
            answer is not None and (subject != SubjectFate.WAITS or answer.action != AnswerAction.RESCHEDULE),
            "a gate is answered with gate_answer: answer only gives a task that waits the instructions (reschedule)",
        ),
    ]
    return next((problem for failed, problem in checks if failed), None)


def _human_refusal(proposal: Proposal, task_key: str) -> str | None:
    """Say why a human task cannot be given the proposal's answer: fact never runs it, so nothing would follow."""
    answer = proposal.answer
    if answer is None:
        return None
    if proposal.subject == SubjectFate.GOES_ON and answer.action == AnswerAction.RESCHEDULE:
        return f"{task_key} is a task for a person (type:human), fact never runs it: the answer is done or drop"
    if answer.instructions.strip():
        return f"{task_key} is a task for a person (type:human), fact never runs it: the answer takes no instructions"
    return None
