"""
A planning session's draft (`planning-sessions.md`, Drafts): its run's stop, and the agent session a resume restores.

`stop_draft` ends the run `stopped`, after `interactive.idle_stop` without a message (reason `idle`) or on Pause
(`paused`), keeping the draft: the proposal, the conversation, the work branch and the agent's saved session file.
`restore_draft` picks that file up in the next run (`RunInput.resumed_session`), which a message sent to the draft starts.
`fact.sdk.interactive` calls both.
"""

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, NoReturn

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.conversation import AuthorType
    from fact.core.enums import OutputType
    from fact.core.gates import SessionState
    from fact.core.run_output_keys import SESSION_KEY
    from fact.core.saved_sessions import SavedSession
    from fact.core.types import RunOutput
    from fact.sdk import interactive_turns as turns
    from fact.sdk.interactive_harness import note_draft
    from fact.sdk.interactive_session import Session
    from fact.sdk.outcomes import RunEnded

if TYPE_CHECKING:
    from fact.sdk.run import Run

IDLE = "idle"  # the stop reason of a planning run no message reached for `idle_stop`
PAUSED = "paused"  # the stop reason of a planning run its person paused
Say = Callable[[Session, AuthorType, str, str], Awaitable[None]]  # records a message in the conversation


async def stop_draft(run: Run, session: Session, reason: str, say: Say) -> NoReturn:
    """
    End the planning run `stopped` with `reason`, keeping its draft, which a message resumes.

    It checkpoints and saves the agent's session file (its run's `session` output), says so in the conversation
    (`say`), then writes the handoff note and tears the workspace down (`StopSteps.wind_down`). It notifies no one: the
    draft waits in Chats. The `stopped` end reports nothing to the task (`fact.sdk.lifecycle`).
    """
    session.state = SessionState.STOPPING  # no action is taken meanwhile
    if await run.long_waits.keep(session.step.id, session.session_id) and session.session_id is not None:
        ran_on = run.agents.harness_of(session.session_id)
        saved = SavedSession(
            run_id=run.input.run_id,
            stage_id=session.step.id,
            session_id=session.session_id,
            choice=session.choice,
            harness=ran_on.name if ran_on is not None else None,
        )
        await run.lifecycle.record_output(
            RunOutput(output_type=OutputType.SESSION, key=SESSION_KEY, data=saved.model_dump(mode="json"))
        )
    text = turns.stopped_text(idle=reason == IDLE, after=run.input.idle_stop)
    await say(session, AuthorType.FACT, "fact", text)
    raise RunEnded(await run.stops.wind_down(reason))


async def restore_draft(run: Run, session: Session) -> bool:
    """
    Restore the agent session the task's last planning run saved (`RunInput.resumed_session`); whether it did.

    Only a session this step ran. A file that is missing leaves the step to open a new session.
    """
    saved = run.input.resumed_session
    if saved is None or saved.stage_id != session.step.id:
        return False
    if not await run.long_waits.restore_from(saved.run_id, saved.stage_id, saved.session_id):
        return False
    session.session_id = saved.session_id
    note_draft(run, session, saved.session_id, saved.harness)
    return True
