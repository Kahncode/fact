"""
A chat that may change its home's `.fact/` (`Interactive(chat_paths=True)`; `docs/as-built/planning.md`, A `.fact/` change).

Its turns may change the project's planning paths and `.fact/**` of its home, nothing else (`limit_turn`). Each checkpoint
says what the chat changes of `.fact/` (`Checkpoints.fact_tree`); the step's check runs once that differs from what it last
ran on (`note_change`), so a turn that left it alone runs none. A plan is committed once its agent called it complete,
the last check of `.fact/` passed, and what the change needs is worded: the spec's commit subject, the PR's text
(`chat_refusal`, `missing_texts`).
"""

from typing import TYPE_CHECKING

from fact.core.harness_commands import command_name
from fact.core.proposal import Proposal
from fact.core.subject_refusal import subject_refusal
from fact.core.types import RepoCheckout, RunInput
from fact.sdk.interactive_turns import (
    ASK_COMMIT_TITLE,
    INCOMPLETE,
    NO_COMMIT_TITLE,
    NO_PROPOSAL,
    check_refusal,
    missing_commit_title,
)

if TYPE_CHECKING:
    from fact.sdk.interactive_session import Session
    from fact.sdk.run import Run

NO_FACT_PR = "the proposal has no title and description for the `.fact/` PR (fact_pr): the agent is asked for them"
ASK_FACT_PR = (
    "You changed `.fact/`, but your proposal has no `fact_pr`, so it cannot be committed. Answer again with the whole "
    "proposal and its `fact_pr`: the PR's `title`, a conventional commit subject, and its `body`, what changed and why. "
    "Change nothing else."
)
PLAN_WRITTEN = (
    "The plan was committed: its spec landed and its tasks are written. Only the PR of your `.fact/` change is left to "
    "open. Your proposal now holds that alone: never propose again what was written."
)

ONLY_PR_LEFT = (
    "Your current proposal holds the PR of your `.fact/` change alone. Any plan you proposed before was committed and "
    "its tasks are written: never propose them again."
)


def resumed_prompt(session: Session, prompt: str) -> str:
    """
    Return a resumed draft's opening prompt, saying first when only its `.fact/` PR is left to commit.

    A new run would write the tasks its restored agent remembers a second time. A command stays as written, to run.
    """
    output = session.output
    only_pr = isinstance(output, Proposal) and output.fact_pr is not None and not output.has_plan
    return f"{ONLY_PR_LEFT}\n\n{prompt}" if only_pr and command_name(prompt) is None else prompt


def home_of(run: RunInput) -> RepoCheckout:
    """Return the repository that holds the project's `.fact/` (`RunInput.home_repo`), else the run's first."""
    return next((r for r in run.repos if r.full_name == run.home_repo), run.repos[0])


async def limit_turn(run: Run, session: Session) -> bool:
    """Limit the turn's checkpoint to what its step may change; whether it is limited."""
    checkpoints, step = run.checkpoints, session.step
    if session.discussing:
        await checkpoints.limit_to((), read_only=True, planning=True)
    elif step.chat_paths:
        checkpoints.fact_home = home_of(run.input).full_name
        await checkpoints.limit_to(tuple(run.input.planning_paths), chat=True)
    elif step.paths:
        await checkpoints.limit_to(step.paths)
    else:
        return False
    return True


def allowed(run: RunInput, session: Session) -> str:
    """Name what a turn may change, for the person and the agent."""
    if not session.step.chat_paths:
        return ", ".join(session.step.paths)
    return ", ".join([*run.planning_paths, f".fact/** of {home_of(run).full_name}"])


def note_change(session: Session, tree: str | None, *, undone: bool) -> bool:
    """
    Take what the last checkpoint read of the chat's `.fact/`; whether its check is due.

    `undone`: the turn's changes were, so the agent is told again of a check that still fails.
    """
    session.fact_tree = tree or ""
    if not session.fact_tree:  # nothing changed there, or put back: there is nothing to check
        session.check_passed, session.check_summary, session.fix_due = None, None, False
        session.checked_tree = ""
        return False
    failing = undone and session.check_passed is False
    return failing or session.fact_tree != session.checked_tree


def missing_texts(session: Session) -> list[tuple[str, str]]:
    """Return what the proposal lacks for what the session changed: why it is refused, and what the agent is asked."""
    output = session.output
    missing = []
    if missing_commit_title(output, spec_changed=session.spec_changed):
        missing.append((NO_COMMIT_TITLE, ASK_COMMIT_TITLE))
    if session.fact_tree and isinstance(output, Proposal) and output.fact_pr is None:
        missing.append((NO_FACT_PR, ASK_FACT_PR))
    return missing


def chat_refusal(session: Session, run: RunInput) -> str | None:
    """Say why the chat's commit cannot run now; None when it can."""
    output, check = session.output, session.step.check
    if not isinstance(output, Proposal):
        return NO_PROPOSAL
    if not session.plan_complete:
        return INCOMPLETE
    if session.fact_tree and check is not None:
        problem = check_refusal(check.label, session.check_summary or "", passed=session.check_passed)
        if problem is not None:
            return problem
    if missing := missing_texts(session):
        return missing[0][0]
    if session.fact_tree and not output.has_plan and not session.spec_changed:
        return None  # its PR alone: nothing is said of the task
    return subject_refusal(output, run.plan_task or run.task.key, gate=run.plan_task is not None)
