"""
A task held for a person: the `fact:needs-human` label, and the words that say why and how to release it.

An issue the scheduler will not start for a reason only a person can lift carries `fact:needs-human` (kept with
`fact:ready`). Run ends that hold the task add it (`fact.core.tasks.events`), and so does the run end at which a
task reaches `concurrency.max_failed_runs` failed runs in a row (`fact.api.failure_cap`); each also sends one
`task_held` notification. A person releases it with Reschedule (or Done, for a task only a person can do) on its Needs
you card in the UI, or by removing the label (an internal task's is on its mirror row: Reschedule only).

Plain strings only, so workflow code (`fact.sdk`) can import this module.
"""

NEEDS_HUMAN = "fact:needs-human"
HIDDEN_BLOCKER = "a blocker fact cannot see"  # what a task waits on when GitHub shows no more of it
# how a person releases a held task, in the UI's words
RELEASE_HINT = "Reschedule the task from its Needs you card in fact (your inbox, or the task's page)"

# why each run end the scheduler does not retry holds its task
HELD_ENDS: dict[str, str] = {
    "stopped": "the run was stopped",
    "needs_human": "the run needs you",
    "pr_opened": "the run ended with a PR open for review",
    "closed": "the PR was closed without merging",
}


def failure_cap_reason(failed: int) -> str:
    return f"the last {failed} runs failed in a row"


def held_text(task_key: str, reason: str) -> str:
    """Say why the task is held and what a person does about it: the comment and the notification body."""
    text = (
        f"**Needs you.** {reason[:1].upper()}{reason[1:]}. fact will not start this task again until you act: open the last run, then choose"
        f" **Reschedule** on the task's Needs you card in fact (your inbox, or the task's page)."
    )
    if task_key.startswith("fact:"):  # an internal task's label is on its row, which no person edits
        return text
    return f"{text} Removing the `{NEEDS_HUMAN}` label does the same."


def held_title(name: str, reason: str) -> str:
    """Title a hold's notification, the task by its name (`fact.core.notification_titles.task_name`)."""
    return f"{name} is held: {reason}"
