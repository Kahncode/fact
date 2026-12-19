"""
An `Interactive` step's turns (`fact.sdk.interactive`): run one, take its reply and output, checkpoint, check.

The check (`Interactive(check=...)`) runs after a turn unless the turn changed nothing: a step limited to paths whose
planning checkpoint left every clone at its head of the turn's start (`CheckpointResult.heads`), nothing uncommitted,
keeps the last check's result, and Open PR stays as it was. The first turn's check always runs.

`InteractiveSteps` builds on `InteractiveTurnSteps`: the person's actions there, each turn and what it says here. Every
message is recorded through `record_message`, best effort.
"""

from datetime import datetime
from typing import TYPE_CHECKING

from pydantic import ValidationError
from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import (
        AGENT_STEP,
        PREPARE_WORKSPACE,
        RECORD_MESSAGE,
        RECORD_STEP_OUTCOME,
        RESTORE_SESSION,
        SHELL_STEP,
    )
    from fact.core.conversation import AuthorType, MessageSource, RecordMessageInput
    from fact.core.enums import StepOutcome
    from fact.core.gates import SessionAction, SessionPhase, SessionState
    from fact.core.harness_protocol import SESSION_END_OUTPUT
    from fact.core.step_inputs import StepOutcomeInput
    from fact.core.turn_timings import TIMINGS_KEY, TurnTimings
    from fact.core.types import StepResult
    from fact.sdk import interactive_turns as turns
    from fact.sdk.agents import Turn
    from fact.sdk.component import Component
    from fact.sdk.interactive_session import Session
    from fact.sdk.turn_clock import TurnClock

if TYPE_CHECKING:
    from fact.sdk.run import Run

# what a turn waits on while the run runs these activities (`Run.activity`); the agent step's heartbeat says the rest
_PHASES = {
    PREPARE_WORKSPACE: SessionPhase.PREPARING_WORKSPACE,
    SHELL_STEP: SessionPhase.PREPARING_WORKSPACE,  # the fresh workspace's setup
    RESTORE_SESSION: SessionPhase.RESTORING_SESSION,
    AGENT_STEP: SessionPhase.STARTING_AGENT,
}
_AFTER_AGENT = {SessionPhase.ANSWERING, SessionPhase.CHECKPOINTING}  # the turn has its reply: no activity goes back


class InteractiveTurnSteps(Component):
    """An `Interactive` step's session and its turns, which `InteractiveSteps` takes the person's actions for."""

    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self._session: Session | None = None
        self._actions: list[SessionAction] = []
        self._messages = 0  # recorded in this run: each message's key
        self._clock: TurnClock | None = None  # the running turn's, from the person's message

    def note_phase(self, phase: SessionPhase) -> None:
        """Say where the running turn is (`SessionStatus.phase`): nothing when no turn runs."""
        session = self._session
        if session is not None and session.state == SessionState.THINKING:
            session.phase = phase

    def note_activity(self, name: str) -> None:
        """Take the phase activity `name` puts a running turn in (`Run.activity`, once it holds its slot)."""
        session = self._session
        if (phase := _PHASES.get(name)) is not None and session is not None and session.phase not in _AFTER_AGENT:
            self.note_phase(phase)

    def note_ran(self, name: str, since: datetime) -> None:
        """Count activity `name`, run from `since` until now, in the running turn's timings (`Run.activity`)."""
        if self._clock is not None:
            self._clock.ran(name, since)

    def note_slot_wait(self, since: datetime) -> None:
        """Count the wait for a slot, from `since` until now, in the running turn's timings (`SlotSteps.acquire`)."""
        if self._clock is not None:
            self._clock.waited_for_slot(since)

    def note_container_start(self, ms: int | None) -> None:
        """Count the prepared workspace's container start in the running turn's timings."""
        if self._clock is not None:
            self._clock.container_started(ms)

    async def _store_proposal(self, session: Session) -> None:
        """Record a planning session's current output as the run's `proposal` output (unchanged, nothing is sent)."""
        if session.commit is not None and session.output is not None:
            await self.run.lifecycle.record_output(turns.proposal_output(session.output))

    async def _turn(
        self, session: Session, message: str, clock: TurnClock | None = None, rules: str | None = None
    ) -> None:
        """
        Run one turn (the opening one without a session), take its reply and output, then checkpoint.

        The reply is recorded before the checkpoint (a commit and a push behind the secret scan), so the person reads
        it without waiting for git. The state stays `thinking` until the checkpoint is done: no Send or Commit plan
        runs against an unpushed work branch. A failed or stopped turn checkpoints too (shielded, in the `finally`).
        A turn with a person's message (`clock`, from it) records its phase timings on its agent step once it ended.
        A planning turn that called its plan complete with spec changes and no commit subject is followed by one that
        asks the planner for it, without the person (`interactive_turns.missing_commit_title`).
        `rules` replaces the session's instructions for this turn (`fact.sdk.interactive_prompts.turn_message`).
        """
        self._clock = clock
        try:
            result = await self._turn_steps(session, message, clock, rules or session.instructions)
            if clock is not None and result is not None:
                await self._record_timings(clock, result)
        finally:
            self._clock = None
        if session.plan_complete and turns.missing_commit_title(session.output, spec_changed=session.spec_changed):
            await self._turn_steps(
                session, "\n\n".join([*session.notes, turns.ASK_COMMIT_TITLE]), None, session.instructions
            )

    async def _turn_steps(
        self, session: Session, message: str, clock: TurnClock | None, rules: str | None
    ) -> StepResult | None:
        """Run the turn, its checkpoint and its check; return the agent step's result (None if it never returned)."""
        step, run, notes = session.step, self.run, session.notes
        session.state, session.notes, session.phase = SessionState.THINKING, [], SessionPhase.STARTING_AGENT
        prompt = run.stage(step.id).prompt or step.prompt  # the workflow file's prompt over the code's
        message_at = None if clock is None else clock.message_at
        turn = Turn(output_schema=turns.turn_schema(step.output), writes=step.writes, message_at=message_at)
        outside: dict[str, list[str]] = {}
        limited = False
        since: dict[str, str] = {}  # each clone's head at the turn's start, with a paths limit
        result: StepResult | None = None
        try:
            if step.paths:
                await run.checkpoints.limit_to(step.paths)
                limited = True
                since = dict(run.checkpoints.limit.since) if run.checkpoints.limit is not None else {}
            try:
                result = await run.agents.turn(
                    step.id, prompt, message, session.session_id, turn, harness=session.harness, instructions=rules
                )
            except ActivityError as exc:  # timed out, or interrupted twice: the person may try again
                run.raise_if_stopped()
                result = StepResult(outcome=StepOutcome.FAILED_ERROR, summary=f"the turn failed: {exc.cause or exc}")
            if clock is not None:
                clock.agent_done = True
            session.turns += 1
            session.session_id = result.session_id or session.session_id
            session.phase = SessionPhase.ANSWERING  # its reply is recorded
            await self._take(session, result, notes)
        finally:
            session.phase = SessionPhase.CHECKPOINTING
            checkpoint_at = workflow.now()
            try:
                if step.writes:
                    await run.checkpoints.checkpoint()
                    session.spec_changed = bool(run.checkpoints.work_files)
            finally:
                if limited:
                    outside = run.checkpoints.unlimit()
        if outside:
            await self._outside(session, outside)
        if step.writes:
            await self._checkpoint_problem(session)
        if step.check is not None and not (session.check_passed is not None and self._unchanged(step.writes, since)):
            await self._check(session)  # a turn that changed nothing keeps the last result
        if clock is not None and (step.writes or step.check is not None):  # a read-only turn has no checkpoint
            clock.checkpointed(checkpoint_at)
        return result

    def _unchanged(self, writes: bool, since: dict[str, str]) -> bool:  # noqa: FBT001 - the step's `writes`
        """
        Whether the turn's checkpoint left every clone at its head of the turn's start, with nothing uncommitted.

        Read only with a paths limit (`since`, AI edit's `.fact/**`) on a writing step; otherwise it may have changed.
        """
        checkpoints = self.run.checkpoints
        return bool(writes and since) and checkpoints.heads_after == since and checkpoints.dirty == []

    async def _record_timings(self, clock: TurnClock, result: StepResult) -> None:
        """Record the turn's timings on its agent step (`outputs.timings`), with the agent step's own part."""
        step_id, agent = result.outputs.get("step_id"), result.outputs.get(TIMINGS_KEY)
        if not isinstance(step_id, str) or not isinstance(agent, dict):  # no step row, or the harness never answered
            return
        run = self.run
        timings = clock.timings(TurnTimings.model_validate(agent))
        recorded = {k: v for k, v in result.outputs.items() if k not in {"step_id", TIMINGS_KEY}}
        spec = StepOutcomeInput(
            run_id=run.input.run_id, step_id=step_id, outputs=recorded, timings=timings, project=run.input.project
        )
        await run.record(RECORD_STEP_OUTCOME, spec)
        last = run.last_step
        if last is not None and last.outputs.get("step_id") == step_id:  # a later patch (an Apply's tasks) keeps them
            outputs = {**last.outputs, TIMINGS_KEY: timings.model_dump(mode="json", exclude_none=True)}
            run.last_step = last.model_copy(update={"outputs": outputs})

    async def _outside(self, session: Session, outside: dict[str, list[str]]) -> None:
        """Say a turn's changes outside the step's paths, restored and not pushed, to the person and the agent."""
        listed = "; ".join(f"{name}: {', '.join(paths)}" for name, paths in outside.items())
        allowed = ", ".join(session.step.paths)
        note = (
            f"Your turn changed paths outside {allowed}, so its changes were undone and nothing was pushed: {listed}. "
            f"Change only {allowed}, and make this turn's changes again."
        )
        session.notes.append(note)
        await self._message(session, AuthorType.FACT, "fact", note)

    async def _check(self, session: Session) -> None:
        """Run the step's check after a turn and record whether it passed; a failure is said to the person and agent."""
        check, run = session.step.check, self.run
        if check is None:
            return
        try:
            _, result = await check.step(run, {})
        except ActivityError as exc:
            run.raise_if_stopped()
            result = StepResult(outcome=StepOutcome.FAILED_ERROR, summary=f"{check.label} failed: {exc.cause or exc}")
        session.check_passed = result.outcome == StepOutcome.PASSED
        session.check_summary = result.summary
        if session.check_passed:
            return
        note = (
            f"{check.label} did not pass after your turn, so {session.step.commit_label} stays off until it does:\n\n"
            f"{result.summary}"
        )
        session.notes.append(note)
        await self._message(session, AuthorType.FACT, "fact", note)

    async def _checkpoint_problem(self, session: Session) -> None:
        """Say a planning checkpoint that pushed nothing, to the person and, with the next message, to the agent."""
        conflict = self.run.checkpoints.conflict
        if conflict is None:
            return
        note = f"Your checkpoint pushed nothing: the merge of the default branch into your work branch conflicts. {conflict}"
        session.notes.append(note)
        await self._message(session, AuthorType.FACT, "fact", note)

    async def _take(self, session: Session, result: StepResult, notes: list[str]) -> None:
        """
        Record a turn's reply (its answer's `reply`) and keep its output if valid; a failed turn is said.

        A turn in which the agent ran a command of its own (`/compact`) is a notice: the output, and whether the plan is
        complete, stay as they were. No model read that turn's `notes` (moved into its instructions), so they go with the
        next message again.
        """
        if result.outputs.get(SESSION_END_OUTPUT) == "command":
            session.notes = [*notes, *session.notes]
            session.plan_complete = session.complete_before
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
        await self._message(session, AuthorType.AGENT, session.step.label, reply)
        model = session.step.output
        if model is not None and outputs.get("output") is not None:
            try:
                session.output = model.model_validate(outputs["output"])
            except ValidationError as exc:
                note = f"Your last output did not match {model.__name__}, so the one before stands: {exc}"
                session.notes.append(note)
                await self._message(session, AuthorType.FACT, "fact", note)
        await self._store_proposal(session)

    async def _message(
        self,
        session: Session,
        author_type: AuthorType,
        author: str,
        body: str,
        source: MessageSource = MessageSource.SESSION,
    ) -> None:
        self._messages += 1
        message = RecordMessageInput(
            run_id=self.run.input.run_id,
            key=f"m{self._messages}",
            author_type=author_type,
            author=author,
            source=source,
            body=body,
            stage_id=session.step.id,
            at=workflow.now(),
        )
        await self.run.record(RECORD_MESSAGE, message)
