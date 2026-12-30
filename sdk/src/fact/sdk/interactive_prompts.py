"""
What an interactive step's turn sends (`docs/spec/harnesses.md`, Instructions): its prompt, and its instructions.

On a harness declaring `instructions`, the step's context (its prompt's `$context`, a continued session's proposal
included) is the session's instructions on every turn, in its agent's system prompt, and each turn's prompt is the
person's message exactly as they wrote it, so a message starting with `/<name>` runs that command
(`docs/spec/planning-sessions.md`, Skills). The opening turn's message is the one that resumed a draft, else a new
session task's first message (its body), else `OPENING`. Notes fact has for the agent (an edit, a failed commit) come
before the next message, as on any harness, but before a command they go into that turn's instructions instead: a
message must start with the command for it to run.

On any other harness the opening turn's prompt is the context, then the person's message that started the run (a
draft's, or a gate's chat's first), and each later one the notes then the message, as before.
"""

from collections.abc import Sequence

from fact.core.attached_files import with_attached
from fact.core.harness_commands import command_name
from fact.core.tasks import is_session_task
from fact.core.types import RunInput
from fact.sdk.interactive_turns import MESSAGE, RESUMED_SESSION, with_message
from fact.sdk.run_instructions import with_run_instructions

OPENING = "Start on this session's task, as your instructions say."  # a session opened on a task without a message
NOTES = "## Since your last turn"  # the notes, in a command turn's instructions
TASK_CODE = "## The task's code"  # a planning session's section on the branch a run of its task worked on


def opening_prompt(run_input: RunInput, context: str, *, takes: bool, restored: bool) -> str:
    """
    Return the opening turn's prompt: `takes`, the harness takes the context as its instructions.

    `restored`: a planning draft's own session resumes, which never got the run's instructions (they are in a new
    session's context, and in instructions). A new session's message follows its context.
    """
    said = run_input.resume_message
    message = None if said is None else with_attached(said.text, said.files)
    if takes:
        if message is not None:
            return message
        return RESUMED_SESSION if restored else _opening_message(run_input)
    if restored:
        opening = message if message is not None else RESUMED_SESSION
        return with_run_instructions(opening, run_input.instructions)
    return with_message(context, message) if message is not None else context


def early_heading(run_input: RunInput, *, takes: bool) -> str:
    """
    Return the heading of the messages that join the opening turn's prompt (`fact.sdk.interactive_early`).

    None when the prompt already ends with the person's words, or is only them.
    """
    return "" if takes or run_input.resume_message is not None else MESSAGE


def _opening_message(run_input: RunInput) -> str:
    """Return a new session task's first message (its body), on its first run; else `OPENING`."""
    task = run_input.task
    first = is_session_task(task.key) and run_input.proposal is None and not run_input.opening_context
    return task.body if first and task.body.strip() else OPENING


def with_task_branch(run_input: RunInput, context: str) -> str:
    """
    Return a planning session's context naming the branch a run of its task worked on (`RunInput.task_branch`).

    The session works on its own branch and only reads that one; the run's handoff note is in the task block. In a
    gate's chat (`RunInput.plan_task`) it is the gated run's, and what its code needs goes to the gate's answer.
    """
    branch = run_input.task_branch
    if branch is None:
        return context
    if run_input.plan_task is not None:
        whose, note = "The run waiting at the gate works on this task.", ""
        where = "the instructions of the gate's answer."
    else:
        whose = "A run already worked on this task."
        note = "; the handoff note it left, if any, is in the task block"
        where = "the instructions for its next run: say it in your reply, for the person to send to the task in fact."
    section = (
        f"{TASK_CODE}\n\n{whose} Its code is on the branch `{branch}`, fetched in each "
        f"repository it pushed to as `origin/{branch}` (`git log`, `git diff` and `git show` against it){note}. "
        "You only read that branch: never check it out, merge it, commit "
        "to it or push it. You work on the session's own branch, started from the default branch. A change the task's "
        f"code needs (a fix, or a spec change its run must make with the code) goes into {where}"
    )
    return f"{context}\n\n{section}".strip()


def turn_message(notes: Sequence[str], text: str, instructions: str | None) -> tuple[str, str | None]:
    """Return a later turn's prompt and its instructions (None: the harness takes none): notes, then the message."""
    if instructions is not None and notes and command_name(text) is not None:
        return text, f"{instructions}\n\n{NOTES}\n\n" + "\n\n".join(notes)
    return "\n\n".join([*notes, text]), instructions
