"""
Why a person may not start a task now (`docs/spec/ui-tasks.md`, Run now): the one rule, and its words.

`POST /runs` refuses a person's start with these words (`fact.api.run_start_find`) and every task's answer carries them
(`TaskOut.run_now_refusal`), from which the web shows Run now. Pure: a list decides it from the rows it already read.
The factory's own starts and Run on a task have their own refusals, never this one.
"""

from collections.abc import Sequence

from fact.core.holds import HIDDEN_BLOCKER, NEEDS_HUMAN
from fact.core.tasks import gate_of_chat, is_issue, is_session_task, results_chat_of
from fact.core.tasks.github_fields import IDEA_LABEL, READY_LABEL, is_human_task
from fact.core.tasks.issue_trust import Distrust, describe


def closed_refusal(key: str) -> str:
    return f"{key} is closed: reopen it to run it again"


def never_run_refusal(key: str, labels: list[str] | tuple[str, ...]) -> str | None:
    """Why no start but a chat's ever runs the task: a planning session's, a gate's or results' chat's or a person's own."""
    if is_session_task(key):
        return f"{key} is a planning session: it only runs the planning (Plan on the task's page)"
    if gate_of_chat(key) is not None:
        return f"{key} is a gate's chat: Chat on the gate's card opens it"
    if results_chat_of(key) is not None:
        return f"{key} is a chat on results: the chat's page continues it"
    if is_human_task(labels):
        return f"{key} is a task for a person (type:human): fact never runs it, Done closes it"
    return None


def own_refusal(key: str, labels: list[str] | tuple[str, ...], *, closed: bool) -> str | None:
    """
    Why the task itself may not be started by hand: closed, never run by fact, held, an idea or not marked ready.

    An internal task is never an idea and needs no `fact:ready`: a scheduled one starts whether due or not, on or off.
    """
    if closed:
        return closed_refusal(key)
    if reason := never_run_refusal(key, labels):
        return reason
    have = {label.lower() for label in labels}
    if NEEDS_HUMAN in have:
        return f"{key} needs you: answer it on the Needs you card (your inbox, or the task's page)"
    if not is_issue(key) or READY_LABEL in have:
        return None
    if IDEA_LABEL.lower() in have:
        return f"{key} is an idea, which fact never runs: Plan it, or mark it ready"
    return f"{key} is not marked ready: mark it ready first"


def untrusted_refusal(key: str, distrust: Distrust) -> str:
    return f"fact will not run {key}: {describe(distrust)}"


def gated_refusal(key: str, ancestor: str) -> str:
    return f"{key} is under {ancestor}, which is not marked ready"


def waiting_refusal(key: str, waiting_on: Sequence[str], *, hidden: bool = False) -> str:
    return f"{key} waits on {', '.join([*waiting_on, *([HIDDEN_BLOCKER] if hidden else [])])}"


def run_now_refusal(  # noqa: PLR0913 - one argument per fact the rule reads
    key: str,
    labels: list[str] | tuple[str, ...],
    *,
    closed: bool,
    running: bool,
    gated_by: str | None,
    waiting_on: Sequence[str],
    waits_on_hidden: bool = False,
    distrust: Distrust | None = None,
) -> str | None:
    """Why a person may not start the task now; None when they may."""
    if reason := own_refusal(key, labels, closed=closed):
        return reason
    if distrust is not None:
        return untrusted_refusal(key, distrust)
    if gated_by is not None:
        return gated_refusal(key, gated_by)
    if waiting_on or waits_on_hidden:
        return waiting_refusal(key, waiting_on, hidden=waits_on_hidden)
    return f"{key} already has an active run" if running else None
