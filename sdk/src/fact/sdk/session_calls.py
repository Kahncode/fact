"""
What an agent session is started or resumed with, and the waits it goes on after (`fact.sdk.agents`).

`waited` waits out what stopped a session without being a failure of it: a usage limit until its reset
(`fact.sdk.pool_holds`), a machine not set up for it until a person fixed it (`fact.sdk.runner_configuration`).
`past_limit` gives the call of a session its step's limit paused, its work committed (`fact.sdk.session_limits`).
"""

from dataclasses import dataclass, replace
from datetime import datetime
from typing import TYPE_CHECKING, Any

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.harness_spec import INSTRUCTIONS, RESUME, Harness
    from fact.core.step_limits import limit_of
    from fact.core.types import StepResult, WorkspaceHandle
    from fact.sdk.attached_files import AttachedFiles
    from fact.sdk.chat_access import ChatAccess
    from fact.sdk.interactive_early import EarlyMessages
    from fact.sdk.pool_holds import CONFIGURED_RESUMED, LIMIT_RESUMED, limit_refused
    from fact.sdk.run_machine import HarnessChooser
    from fact.sdk.runner_configuration import configuration_error
    from fact.sdk.session_limits import commit_at_limit
    from fact.sdk.sessions import HandBack

if TYPE_CHECKING:
    from fact.sdk.run import Run


@dataclass(frozen=True)
class Turn:
    """An interactive step's turn: the answer schema its `reply` and `output` add, and whether it checkpoints."""

    output_schema: dict[str, Any]
    writes: bool = True
    message_at: datetime | None = None  # when the person's message was taken: the turn is timed from it
    early: EarlyMessages | None = None  # the first turn's: a message sent before its reply starts it over
    attached: AttachedFiles | None = None  # the files of the chat's messages
    access: ChatAccess | None = None  # whose token it reads fact with

    async def begin(self, run: Run, handle: WorkspaceHandle) -> str | None:
        """
        Put the messages' files and the person's token in the workspace right before the agent step; return what its prompt adds about them.

        A message sent meanwhile, or while the session got ready, joins the first turn's prompt first (`StartOver`).
        """
        if self.access is not None:
            await self.access.place(run, handle)
        note = None if self.attached is None else await self.attached.place(run, handle)
        if self.early is not None:
            self.early.check()
        return note


@dataclass(frozen=True)
class Options:
    writes: bool = True
    turn: Turn | None = None
    message: bool = False  # `context` is the person's message to the resumed session
    # the step's own (`Agent(harness=...)`), or its chooser; None: its workflow's, else the SDK's
    harness: Harness | HarnessChooser | None = None
    set_up: bool = True  # False: the checkout without the repositories' setup (`Run.checkout`)
    hand_back: HandBack | None = None  # takes a blocked result back before it is resumed or asked (`fact.sdk.sessions`)
    limits_reached: tuple[str, ...] = ()  # the limits that stopped its earlier stretches (`fact.sdk.session_limits`)
    instructions: str | None = None  # an interactive turn's step context, as the harness's instructions on every turn
    # an interactive turn's whole prompt for a new session: its harness cannot go on with the chat's, or takes no
    # `instructions` (`fact.sdk.interactive_harness`)
    anew: str | None = None


@dataclass(frozen=True)
class Call:
    """What a session is started or resumed with."""

    resume: str | None
    context: str
    options: Options


def call_on(harness: Harness, call: Call, ran_on: Harness | None, over: str) -> Call:
    """
    Return `call` as `harness` can run it: a resume of a session it cannot go on with starts over, with `over`.

    It can when it is the harness that ran the session (`ran_on`), and resumes. A session of another run whose harness is
    not known is taken as its own. An interactive turn starts over with its `anew`, as does one whose instructions the
    harness does not take.
    """
    options = call.options
    goes_on = ran_on is None or (harness.same_harness(ran_on) and harness.can(RESUME))
    if goes_on and (options.instructions is None or harness.can(INSTRUCTIONS)):
        return call
    context = over if options.anew is None else options.anew
    return Call(None, context, replace(options, message=False, instructions=None))


def whole_context(options: Options, first_context: str) -> str:
    """Return what a new session gets when this one cannot be resumed: a turn without instructions needs its `anew`."""
    return options.anew if options.anew is not None and options.instructions is None else first_context


async def waited(  # noqa: PLR0913, PLR0917 - the session's parts
    run: Run, stage_id: str, harness: Harness, result: StepResult, first_context: str, call: Call
) -> Call | None:
    """
    Wait out what stopped the session, on `harness`, but is no failure of it, and return the call it goes on with; None: nothing did.

    A usage limit waits for its reset, a machine not set up for it for a person's fix; a chat never waits for the
    latter (None: its failed turn tells its person).
    """
    resume, options = call.resume, call.options
    session = result.session_id if harness.can(RESUME) else None
    if limit_refused(result):
        await run.pool_holds.wait_for_reset(stage_id, result, session)
        again = session is not None and options.message  # a person's message, maybe never read: sent again
        context = call.context if again else LIMIT_RESUMED if session else first_context
        return Call(session, context, replace(options, message=again))
    error = configuration_error(result, harness.name)
    if error is None:
        return None
    kept = session or resume
    if not await run.pool_holds.wait_until_configured(error, stage_id, kept):
        return None
    if kept is not None and kept not in run.long_waits.saved:  # nothing to resume: started over
        return Call(None, first_context, replace(options, message=False))
    if session is None:  # nothing ran: the same call again
        return call
    return Call(session, call.context if options.message else CONFIGURED_RESUMED, options)


async def past_limit(run: Run, stage_id: str, result: StepResult, options: Options) -> Call | None:
    """Commit the work of a session its step's limit paused and return the call it goes on with; None: none did."""
    limit = limit_of(result.outputs)
    if limit is None or not limit.resumes:
        return None
    note = await commit_at_limit(run, stage_id, result, limit, writes=options.writes)
    reached = (*options.limits_reached, limit.value)
    return Call(result.session_id, note, replace(options, message=False, limits_reached=reached))
