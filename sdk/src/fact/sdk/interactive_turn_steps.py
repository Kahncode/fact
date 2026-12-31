"""
An `Interactive` step's turns (`fact.sdk.interactive`): run one, take its reply and output, then save it.

`InteractiveSteps` builds on `InteractiveTurnSteps`: the person's actions there, each turn and what it says here, its
save (checkpoint and check, in the background after the reply) in `fact.sdk.interactive_saves`.
"""

import asyncio

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.chat_files import not_shown_note
    from fact.core.conversation import AuthorType, MessageSource
    from fact.core.enums import StepOutcome
    from fact.core.gates import SessionAction, SessionPhase, SessionState
    from fact.core.harness_protocol import SESSION_END_OUTPUT
    from fact.core.harness_spec import INSTRUCTIONS
    from fact.core.types import StepResult
    from fact.sdk import interactive_turns as turns
    from fact.sdk.chat_files import store_files
    from fact.sdk.interactive_early import STARTED_OVER, StartOver
    from fact.sdk.interactive_fact import limit_turn, missing_texts
    from fact.sdk.interactive_harness import anew, turn_harness
    from fact.sdk.interactive_prompts import early_heading, turn_message
    from fact.sdk.interactive_saves import FIXES, InteractiveSaveSteps
    from fact.sdk.interactive_session import Session
    from fact.sdk.session_calls import Turn
    from fact.sdk.turn_clock import TurnClock
    from pydantic import ValidationError


class InteractiveTurnSteps(InteractiveSaveSteps):
    """An `Interactive` step's session and its turns, which `InteractiveSteps` takes the person's actions for."""

    async def _turn(
        self, session: Session, message: str, clock: TurnClock | None = None, rules: str | None = None
    ) -> None:
        """
        Run one turn (the opening one without a session), take its reply and output, then start its save.

        The turn ends with its reply recorded: the person has it back while its checkpoint (a commit and a push behind
        the secret scan) and its check run in the background (`_start_save`). A turn whose agent step failed saves so
        too; a stopped one checkpoints now, before the stop goes on (shielded). A turn with a person's message (`clock`,
        from it) records its phase timings on its agent step once its save ended. `rules` replaces the session's
        instructions for this turn (`fact.sdk.interactive_prompts.turn_message`).
        """
        limited = False  # the last turn's save ended: its caller waited for it (`_settle`), its notes in `message`
        self._clock = clock
        try:
            limited = await limit_turn(self.run, session)
            result = await self._answer(session, message, clock, rules or session.instructions)
        except BaseException:
            self._clock = None
            await self._checkpoint(session, limited=limited)
            raise
        self._clock = None
        self._start_save(session, clock, result, limited=limited)

    async def _answer(self, session: Session, message: str, clock: TurnClock | None, rules: str | None) -> StepResult:
        """Run the turn's agent step and take its reply; return its result."""
        step, run, notes = session.step, self.run, session.notes
        session.state, session.notes, session.phase = SessionState.THINKING, [], SessionPhase.STARTING_AGENT
        prompt = run.stage(step.id).prompt or step.prompt  # the workflow file's prompt over the code's
        message_at = None if clock is None else clock.message_at
        turn = Turn(
            turns.turn_schema(step.output), step.writes, message_at, session.early, session.attached, session.access
        )
        try:
            result = await self._agent_turn(session, prompt, message, turn, rules)
        except ActivityError as exc:  # timed out, or interrupted twice: the person may try again
            run.raise_if_stopped()
            result = StepResult(outcome=StepOutcome.FAILED_ERROR, summary=f"the turn failed: {exc.cause or exc}")
        session.attached.told()
        early, session.early = session.early, None  # the agent answered, or failed to: a message is the next turn's
        if early is not None:
            await asyncio.gather(*early.recorded)
        if clock is not None:
            clock.returned()
        session.turns += 1
        session.session_id, session.opening = result.session_id or session.session_id, None
        if (ran_on := run.agents.harness_of(session.session_id)) is not None:  # the next turns are written for it
            session.instructions = session.context if ran_on.can(INSTRUCTIONS) else None
        session.phase = SessionPhase.ANSWERING  # its reply is recorded
        await self._take(session, result, notes)
        if clock is not None:
            clock.replied()
        return result

    async def _agent_turn(
        self, session: Session, prompt: str, message: str, turn: Turn, rules: str | None
    ) -> StepResult:
        """Run the turn's agent step; the first turn starts over at each message sent before its reply."""
        run, early = self.run, session.early
        while True:
            text, given = message, rules
            whole = anew(session, message, rules) if session.opening is None else session.opening
            if early is not None:
                notes = [STARTED_OVER] if early.ran and session.step.writes else []
                whole = "\n\n".join([*notes, early.prompt(whole, early_heading(run.input, takes=False))])
                text, given = turn_message(notes, early.prompt(message), rules)
            try:
                return await run.agents.turn(
                    session.step.id,
                    prompt,
                    text,
                    session.session_id,
                    turn,
                    harness=turn_harness(run, session),
                    instructions=given,
                    anew=whole,
                )
            except StartOver:
                session.phase = SessionPhase.STARTING_AGENT
            except ActivityError:  # the workspace, say: a message it never read is worth another try
                run.raise_if_stopped()
                if early is None or not early.unread:
                    raise

    async def _own_turn(self, session: Session) -> None:
        """
        Start the agent's own turn: the fix of a failed check first, else the commit subject its plan lacks.

        A planning turn that called its plan complete with spec changes and no commit subject, or a `.fact/` change and
        no text for its PR, is followed by one that asks the planner for it, without the person, once per message
        (`interactive_fact.missing_texts`).
        """
        if session.fix_due:
            await self._fix(session)
            return
        session.title_asked = True
        asked = "\n\n".join(ask for _, ask in missing_texts(session))
        session.state = SessionState.THINKING
        prompt, rules = turn_message(session.notes, asked, session.instructions)
        await self._turn(session, prompt, None, rules)

    async def _answered(self, session: Session, action: SessionAction) -> None:
        """
        Start the agent's own turn on what the person allowed or denied, as that person (`docs/spec/chat-access.md`).

        No message is recorded: the chat shows the answer as a row of its own. What the agent asked before stays open.
        """
        session.state = SessionState.THINKING
        session.phase = SessionPhase.CHECKPOINTING if session.saving else SessionPhase.STARTING_AGENT
        session.access.user_id = action.user_id
        clock = TurnClock(workflow.now())
        await self._settle(clock)
        prompt, rules = turn_message(session.notes, action.text, session.instructions)
        await self._turn(session, prompt, clock, rules)

    async def _fix(self, session: Session) -> None:
        """Start the agent's own turn on the check that failed after its last one (its output in the notes)."""
        session.fixes += 1
        session.fix_due = False
        session.state = SessionState.THINKING
        prompt, rules = turn_message(
            session.notes, turns.fix_message(last=session.fixes == FIXES), session.instructions
        )
        await self._turn(session, prompt, TurnClock(workflow.now()), rules)

    async def _take(self, session: Session, result: StepResult, notes: list[str]) -> None:
        """
        Record a turn's reply (its answer's `reply`, the files it shows stored first) and keep its output if valid; a failed turn is said.

        A turn in which the agent ran a command of its own (`/compact`) is a notice: the output, whether the plan is
        complete, and the open questions stay as they were. No model read that turn's `notes` (moved into its instructions), so they go with the
        next message again.
        """
        if result.outputs.get(SESSION_END_OUTPUT) == "command":
            session.notes = [*notes, *session.notes]
            session.plan_complete, session.questions = session.complete_before, session.questions_before
            notice = result.final_message or result.summary
            await self._message(session, AuthorType.FACT, "fact", notice, MessageSource.COMMAND)
            return
        if result.outcome not in {StepOutcome.PASSED, StepOutcome.NEEDS_HUMAN}:
            session.plan_complete = False
            await self._message(session, AuthorType.FACT, "fact", f"The turn ended {result.outcome}: {result.summary}")
            return
        outputs = result.outputs
        reply = turns.turn_reply(result.final_message, outputs)
        session.reply = reply
        session.plan_complete = outputs.get("plan_complete") is True
        asked, refused = turns.turn_questions(outputs)
        session.questions = asked or session.questions  # a turn of the agent's own leaves what it asked before open
        files = await store_files(self.run, reply)
        await self._message(session, AuthorType.AGENT, session.step.label, reply, questions=asked, files=files)
        if (unseen := not_shown_note(files)) is not None:
            session.notes.append(unseen)  # the person reads it on the file's place in the reply
        if refused is not None:
            session.notes.append(refused)
            await self._message(session, AuthorType.FACT, "fact", refused)
        model = session.step.output
        if model is not None and outputs.get("output") is not None:
            try:
                session.output = model.model_validate(outputs["output"])
            except ValidationError as exc:
                note = f"Your last output did not match {model.__name__}, so the one before stands: {exc}"
                session.notes.append(note)
                await self._message(session, AuthorType.FACT, "fact", note)
        await self._store_proposal(session)
