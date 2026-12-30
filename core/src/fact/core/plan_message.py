"""
What the commit that lands a planning session's spec says (`docs/spec/planning-sessions.md`, Landing the spec).

Its subject, the PR's title too, is the proposal's `commit_title`: there is no default, so a proposal with spec changes
and no subject is not complete (`fact.sdk.interactive_turns.commit_refusal`). Its body, the PR's too, is `plan_body`:
the decisions, one line each, then the links (the squash commit's: its PR; the PR's: the planning run), then the tasks
the commit creates, edits or closes, so the history says what was decided and what it led to.
"""

from collections.abc import Sequence

from fact.core.plan_closes import CloseAction
from fact.core.plan_subjects import SubjectFate
from fact.core.proposal import Proposal


def plan_tasks(proposal: Proposal, task_key: str) -> list[str]:
    """One line per task the commit writes: each created by its title, each edited or closed by its key, then the session's task."""
    lines = [f"- creates {task.title}" for task in proposal.create]
    lines += [f"- edits {edit.key}" + (f": {edit.title}" if edit.title else "") for edit in proposal.edit]
    for close in proposal.close:
        lines.append(f"- drops {close.key}" if close.action == CloseAction.DROP else f"- closes {close.key} as done")
    if proposal.subject == SubjectFate.REPLACED:
        lines.append(f"- closes {task_key} as not planned")
    elif proposal.subject == SubjectFate.WAITS:
        lines.append(f"- makes {task_key} wait for them")
    elif proposal.subject == SubjectFate.GOES_ON and proposal.answer is not None:
        lines.append(f"- answers {task_key}: {proposal.answer.action}")
    return lines


def plan_body(proposal: Proposal, task_key: str, links: Sequence[str]) -> str:
    """Return the commit's (or the PR's) body: the decisions, then `links`, one a line, then the tasks; parts left out empty."""
    parts = [
        "\n".join(f"- {decision}" for decision in proposal.decisions),
        "\n".join(links),
        "\n".join(["Tasks:", *tasks]) if (tasks := plan_tasks(proposal, task_key)) else "",
    ]
    return "\n\n".join(part for part in parts if part)
