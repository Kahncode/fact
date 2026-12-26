"""
The titles of the notifications a run sends: the task by its title, then what happened or what it needs from a person.

`gate_need` says the same of a gate in the task's comment, with where to answer it.

A title is all a device's notification says of an item and the heading of the item in the Inbox, so it stands alone and
names nothing internal: no gate id, stage or outcome value.

Plain functions of data only, so workflow code (`fact.sdk`) can import this module.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from fact.core.enums import ChangeSetState, HumanNeed, RunOutcome
from fact.core.gates import APPROVE_LABEL, DECLINE_LABEL
from fact.core.types import PRRef

NAME_MAX_CHARS = 200  # of a task's title: a notification's title holds 300, and what is needed comes last

_GATE_NEEDS: dict[str | None, str] = {
    HumanNeed.ACTION: "needs you to do something",
    HumanNeed.INSTRUCTION: "needs your answer",
    HumanNeed.RETRY: "is stuck: the checks still fail",
}
_ENDS: dict[str, str] = {
    RunOutcome.SUCCEEDED: ": the run succeeded",
    RunOutcome.NOTHING_TO_DO: ": there was nothing to do",
    RunOutcome.FAILED: ": the run failed",
    RunOutcome.NEEDS_HUMAN: " stopped and needs you",
    RunOutcome.STOPPED: ": the run was stopped",
}
_CHANGE_SET_ENDS: dict[str, str] = {
    ChangeSetState.MERGED: ": the change was merged",
    ChangeSetState.CLOSED: ": the change was closed without merging",
}


def task_name(key: str, title: str | None) -> str:
    """Return what a notification calls a task: its title on one line, or its key when it has none."""
    name = " ".join((title or "").split()) or key
    return name if len(name) <= NAME_MAX_CHARS else f"{name[: NAME_MAX_CHARS - 1]}…"


def gate_title(name: str, details: Mapping[str, Any]) -> str:
    """Say what a gate needs, from its details' `human_need`; a gate with none is a choice (a project's own)."""
    return f"{name} {_GATE_NEEDS.get(details.get('human_need'), 'needs your decision')}"


def gate_need(details: Mapping[str, Any]) -> str:
    """Say what a gate no agent asked for needs, for the task's comment: its summary, and its Inbox buttons."""
    need = str(details.get("summary", "")) or "it needs your decision"
    buttons = [details.get(APPROVE_LABEL) or "Approve", details.get(DECLINE_LABEL) or "Decline"]
    if details.get("human_need") == HumanNeed.RETRY:  # checks out of fixes; `ask_person` words its own comment
        buttons = ["Try again", "Stop"]
    return f"{need} (choose **{buttons[0]}** or **{buttons[1]}** in fact's inbox)"


def prs_ready_title(name: str, prs: Sequence[PRRef]) -> str:
    if len(prs) == 1:
        return f"{name}: PR #{prs[0].number} is ready for your review"
    return f"{name}: {len(prs)} PRs are ready for your review" if prs else f"{name} is ready for your review"


def deployment_approval_title(name: str, pr: PRRef) -> str:
    return f"{name}: PR #{pr.number} waits for a deployment approval"


def merge_refused_title(name: str, pr: PRRef) -> str:
    return f"{name}: PR #{pr.number} is approved, but GitHub refused the merge"


def run_end_title(name: str, outcome: str, change_set: str | None) -> str:
    """Say how a run ended; `change_set` is the state of its change set, when it succeeded with one."""
    return f"{name}{_CHANGE_SET_ENDS.get(change_set or '') or _ENDS[outcome]}"
