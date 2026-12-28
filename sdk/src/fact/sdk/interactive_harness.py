"""
The harness of an `Interactive` step that lists several (`harness=first_usable([...])`), and what a move between them sends.

A chat's turns resume one session, so each turn takes first the harness that ran the session, and another of the list only
when the machine cannot use it: a draft resumed, or a usage limit waited out, on a pool that has the other provider alone.
No harness goes on with another's session, so the chat then starts a new one, on the step's context, where the chat stands
and the message (`Options.anew`). Before the first turn the harness is not known, as only the machine says it: that turn
is written for a harness taking `instructions`, with the whole prompt beside it for one that takes none.
"""

from typing import TYPE_CHECKING

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.harness_spec import INSTRUCTIONS, Harness
    from fact.sdk.interactive_session import Session
    from fact.sdk.interactive_turns import with_message
    from fact.sdk.run_machine import FirstUsable

if TYPE_CHECKING:
    from fact.sdk.run import Run

MOVED = (
    "## The chat so far\n\nThis chat is under way. The agent it ran on is not available on this machine, so you take over "
    "from it without its session. What it committed is on the work branch (`git log`)."
)


def turn_harness(run: Run, session: Session) -> Harness | FirstUsable:
    """Return the harness of the chat's next turn, or its list with the one that ran its session first."""
    declared, ran_on = run.harness(session.harness), run.agents.harness_of(session.session_id)
    return declared.starting_with(ran_on) if isinstance(declared, FirstUsable) and ran_on is not None else declared


def takes_instructions(run: Run, session: Session) -> bool:
    """Whether the next turn is written for a harness taking `instructions`: the session's, else any the step lists."""
    declared, ran_on = run.harness(session.harness), run.agents.harness_of(session.session_id)
    if not isinstance(declared, FirstUsable):
        return declared.can(INSTRUCTIONS)
    return any(each.can(INSTRUCTIONS) for each in ([ran_on] if ran_on is not None else declared.harnesses))


def note_draft(run: Run, session: Session, session_id: str, name: str | None) -> None:
    """Note which harness of the step's list, by name, ran the restored session of a draft."""
    declared = run.harness(session.harness)
    listed = declared.harnesses if isinstance(declared, FirstUsable) else ()
    if (ran_on := next((each for each in listed if each.name == name), None)) is not None:
        run.agents.note_harness(session_id, ran_on)


def anew(session: Session, message: str, rules: str | None) -> str:
    """Return the whole prompt of a chat under way for a new session: its context, where it stands and the `message`."""
    parts = [rules or session.context]
    if session.session_id is not None:
        parts.append(MOVED)
    if session.reply:
        parts.append(f"The last reply the person read:\n\n{session.reply}")
    if session.output is not None:
        shown = session.output.model_dump_json(indent=2, exclude_defaults=True)
        parts.append(f"The current output:\n\n```json\n{shown}\n```")
    return with_message("\n\n".join(parts), message)
