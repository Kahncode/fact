"""
A task held for a person: the `fact:needs-human` label, and the words that say why and how to release it.

An issue the scheduler will not start for a reason only a person can lift carries `fact:needs-human` (kept with
`fact:ready`). Run ends that hold the task add it (`fact.core.tasks.events`), and so does the run end at which a
task reaches `concurrency.max_failed_runs` failed runs in a row (`fact.api.failure_cap`); each also sends one
`task_held` notification. A person releases it with Reschedule (or Done, for a task only a person can do) on its Needs
you card in the UI, or by removing the label (an internal task's is on its mirror row: Reschedule only); a file task
has no label, and Run now on its page starts it again.

Plain strings only, so workflow code (`fact.sdk`) can import this module.
"""

NEEDS_HUMAN = "fact:needs-human"

# why each run end the scheduler does not retry holds its task
HELD_ENDS: dict[str, str] = {
    "stopped": "its run was stopped",
    "needs_human": "its run needs a person",
    "pr_opened": "its run ended with a PR open for review",
    "closed": "its PR was closed without merging",
    "nothing_to_do": "its run found nothing to do",
}


def failure_cap_reason(failed: int) -> str:
    return f"its last {failed} runs failed in a row"


def _labelled(task_key: str) -> bool:
    """Tell whether the task carries the label: an issue or internal task (`fact:<project>/<name>`), not a file task."""
    return task_key.startswith(("gh:", "fact:"))


def release_hint(task_key: str) -> str:
    """How a person releases the task, in the UI's words: Reschedule on its Needs you card (labelled), else Run now."""
    if _labelled(task_key):
        return "Reschedule it from its Needs you card in fact (your inbox, or the task's page)"
    return f"start it with Run now on its page in the Tasks tab ({task_key})"


def held_text(task_key: str, reason: str) -> str:
    """Say why the task is held and what a person does about it: the comment and the notification body."""
    if not _labelled(task_key):
        return f"**Needs you:** {reason}. fact will not start this task again: {release_hint(task_key)}."
    text = (
        f"**Needs you:** {reason}. fact will not start this task again until you act: open its last run, then choose"
        f" **Reschedule** on its Needs you card in fact (your inbox, or the task's page)."
    )
    if task_key.startswith("fact:"):  # an internal task's label is on its row, which no person edits
        return text
    return f"{text} Removing the `{NEEDS_HUMAN}` label does the same."


def held_title(task_key: str, reason: str) -> str:
    return f"{task_key} is held: {reason}"
