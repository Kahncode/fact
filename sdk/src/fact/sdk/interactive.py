"""
The `Interactive` step type: a person and an agent converse, turn by turn, in the run's workspace.

```python
class Plan(Workflow):
    plan = Interactive("Plan", prompt="plan", output=Proposal)

    async def steps(self) -> None:
        await self.plan(commit=self.commit_plan)  # a planning session: ends at its commit
```

The call runs the opening turn (the prompt, with the call's `context` as `$context`), then waits for the person, who
acts through the `send_message` update (`fact.core.gates.SessionAction`):

- **Send**: the message joins the task's conversation and the agent's next turn answers it, resuming the same harness
  session (`AgentSteps.turn`). A reply is the agent's final text (`StepResult.final_message`, streamed to the person
  as it is written) and its structured answer's optional `output`, validated against the step's `output` model; the
  last valid one is the step's current output.
- **Edit**: the person's whole new output (validated against the step's `output` model) replaces the current one; the
  agent hears of it with the next message, as it heard of its own.
- **Pause**: a planning session's run ends at once, as after `idle_stop` (below), with the reason `paused`; any other
  step releases its slot and workspace (the long wait) and waits, and the next message resumes the session on a fresh
  workspace.

A step called with `commit` is a planning session (`docs/spec/08-planning.md`, Proposal and commit): its current
output is the run's `proposal` output after every turn and every edit (a continued session starts from the stored one,
`RunInput.proposal`, which its opening turn reads), and the person ends it with **Commit**, which the step takes only
when the agent's last answer said `plan_complete` (any message clears it). The callable runs on the current output
(`FactWorkflow.commit_plan`: land the spec, write the tasks); done, the step returns the output. One that raises
`fact.sdk.planning.CommitError` (or whose activity fails) is said in the conversation and in the status
(`commit_error`), and the session stays open: committing again retries; a conflict of the merge of the default branch
into the work branch sends the agent a turn to resolve it. Such a step takes neither Apply nor Finish. Any other step:

- **Apply**, any number of times: the call's `apply` callable runs on the current output; its result (and what it did
  not write, `ApplyResult.dropped_labels`) joins the conversation, and the agent hears of it with the next message.
- **Finish**: the step ends and returns the last output (None if the agent never gave one).

One action at a time: while a turn (its checkpoint included: the reply is recorded first, then the turn's
checkpoint pushes, and the state stays `thinking` until it is done), an Apply or a commit runs, the update is refused. A turn that fails is said in the
conversation and the step waits again. The wait holds no activity. The step keeps the run's slot and workspace during a
turn and for `interactive.idle_stop` (`RunInput.idle_stop`, 30 minutes) after the last reply. Then a planning session's
run ends (`docs/spec/08-planning.md`, Drafts): it checkpoints, saves the agent's session file (recorded as the run's
`session` output, `SavedSession`), sends one `draft_saved` notification (not on Pause) and ends `stopped` with the
reason `idle` (or `paused`), keeping its draft: the proposal, the conversation, the work branch and that file. Resume
planning starts the next run with `RunInput.resumed_session`: the step restores the file and resumes that session
(else, the file missing, it opens a new one from the stored proposal and the handoff); the run's instructions
(`RunInput.instructions`, such as the message a person resumed it with) go into that resumed opening turn, as a new
session gets them in its context. Any other step takes the long
wait instead (`fact.sdk.long_waits`); the next message asks for a slot again, prepares a fresh workspace and restores
the session. Each turn's step logs how long the person waited for it (`Turn.message_at`). A planning checkpoint finding
a commit's merge still stopped is said, and every message is recorded through `record_message`, best effort; the
session's state is `fact.sdk.interactive_session`, its draft's stop and restore `fact.sdk.interactive_drafts`.
"""

from datetime import datetime
from typing import TYPE_CHECKING

from pydantic import BaseModel, ValidationError
from temporalio import workflow
from temporalio.exceptions import ActivityError, ApplicationError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import RECORD_MESSAGE
    from fact.core.conversation import AuthorType, MessageSource, RecordMessageInput
    from fact.core.enums import StepOutcome
    from fact.core.gates import SessionAction, SessionActionType, SessionState, SessionStatus
    from fact.core.types import StepResult
    from fact.sdk import interactive_turns as turns
    from fact.sdk.agents import Turn
    from fact.sdk.component import Component
    from fact.sdk.interactive_drafts import IDLE, PAUSED, restore_draft, stop_draft
    from fact.sdk.interactive_session import Apply, Commit, Interactive, Session, action_refusal
    from fact.sdk.planning import CommitError
    from fact.sdk.run_instructions import with_run_instructions

if TYPE_CHECKING:
    from fact.sdk.run import Run


class InteractiveSteps(Component):
    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self._session: Session | None = None
        self._actions: list[SessionAction] = []
        self._messages = 0  # recorded in this run: each message's key

    async def converse[O: BaseModel](
        self, step: Interactive[O], context: str, apply: Apply[O] | None, commit: Commit[O] | None = None
    ) -> O | None:
        """Run the opening turn, then each action of the person's until Finish or a commit; return the last output."""
        session = Session(step=step, apply=apply, commit=commit)
        self._session = session
        if commit is not None:  # a continued planning session starts from its stored proposal
            session.output, context = turns.resumed_proposal(self.run.input.proposal, step.output, context)
            if await restore_draft(self.run, session):  # Resume planning: the agent picks up its own session
                # what people said for this run reaches it here: a resumed session never gets the run's instructions
                context = with_run_instructions(turns.RESUMED_SESSION, self.run.input.instructions)
        try:
            await self._turn(session, context)
            while True:
                session.state = SessionState.WAITING
                await self._wait(session)
                action = self._actions.pop(0)
                session.commit_error = None
                if action.action == SessionActionType.FINISH:
                    return session.output  # type: ignore[return-value] - always validated as `step.output`
                if action.action == SessionActionType.COMMIT:
                    if await self._commit(session):
                        return session.output  # type: ignore[return-value] - always validated as `step.output`
                    continue
                if action.action == SessionActionType.APPLY:
                    await self._apply(session)
                    continue
                if action.action == SessionActionType.EDIT:
                    await self._edit(session, action)
                    continue
                if action.action == SessionActionType.PAUSE:
                    await self._pause(session)
                    continue
                session.state = SessionState.THINKING  # before recording it: no second action meanwhile
                session.plan_complete = False  # a new message: the agent says again whether the plan is complete
                taken_at = workflow.now()
                await self._message(session, AuthorType.PERSON, action.author or "person", action.text)
                await self._turn(session, "\n\n".join([*session.notes, action.text]), taken_at)
        finally:
            self._session = None

    def status(self) -> SessionStatus | None:
        if self._session is None:
            return None
        status = self._session.status(self.run.input.task.key)
        return status.model_copy(update={"conflict": self.run.checkpoints.conflict})

    async def _wait(self, session: Session) -> None:
        """
        Wait for the person's next action; idle past `idle_stop`, a planning session's run ends (`stop_draft`).

        Any other step releases its slot and workspace instead (the long wait), then waits without a timer: the next
        turn asks for a slot again. A workspace the long wait keeps (unpushed commits, uncommitted changes, a session
        not saved) stays as it is until then.
        """
        run = self.run
        if session.commit is not None or run.slots.holding:
            try:
                await workflow.wait_condition(lambda: bool(self._actions), timeout=run.input.idle_stop)
            except TimeoutError:
                workflow.logger.info("%s: idle for %s", session.step.id, run.input.idle_stop)
                if session.commit is not None:
                    await stop_draft(self.run, session, IDLE, self._message)
                await run.long_waits.enter(session.step.id, session.session_id)
            else:
                return
        await workflow.wait_condition(lambda: bool(self._actions))

    async def _pause(self, session: Session) -> None:
        """End a planning session's run now, keeping its draft; any other step takes the long wait at once."""
        if session.commit is not None:
            await stop_draft(self.run, session, PAUSED, self._message)
        if self.run.slots.holding:
            await self.run.long_waits.enter(session.step.id, session.session_id)

    def validate(self, action: SessionAction) -> None:
        """Refuse an action the step cannot take now (the `send_message` validator)."""
        if (problem := self._refusal(action)) is not None:
            raise ValueError(problem)

    def act(self, action: SessionAction) -> None:
        """Queue a validated action; one that another got ahead of is refused."""
        if (problem := self._refusal(action)) is not None:
            raise ApplicationError(problem)
        self._actions.append(action)

    def _refusal(self, action: SessionAction) -> str | None:
        session = self._session
        if session is None or self._actions:
            return "no interactive step is waiting for you" if session is None else "wait for the last action to finish"
        return action_refusal(session, action, self.run.input.task.key)

    async def _edit(self, session: Session, action: SessionAction) -> None:
        """Take the person's edited output as the current one; the agent hears of it with the next message."""
        model = session.step.output
        if model is None or action.output is None:  # refused by `_refusal`
            return
        session.output = model.model_validate(action.output)
        session.notes = [
            *(n for n in session.notes if not n.startswith(turns.EDITED)),
            turns.edited_note(session.output),
        ]
        await self._store_proposal(session)

    async def _store_proposal(self, session: Session) -> None:
        """Record a planning session's current output as the run's `proposal` output (unchanged, nothing is sent)."""
        if session.commit is not None and session.output is not None:
            await self.run.lifecycle.record_output(turns.proposal_output(session.output))

    async def _commit(self, session: Session) -> bool:
        """Run the commit on the current output; whether it finished. A failure is said and leaves the session open."""
        if session.commit is None or session.output is None:  # refused by `_refusal`
            return False
        session.state = SessionState.COMMITTING
        label = session.step.commit_label
        try:
            result = await session.commit(session.output)
        except (CommitError, ActivityError) as exc:
            self.run.raise_if_stopped()
            cause = exc.cause if isinstance(exc, ActivityError) and exc.cause is not None else exc
            session.commit_error = f"{label} failed: {cause}"
            session.notes.append(session.commit_error)
            await self._message(session, AuthorType.FACT, "fact", session.commit_error)
            if isinstance(exc, CommitError) and exc.conflict:  # the agent resolves it now, as a checkpoint's
                await self._turn(session, "\n\n".join(session.notes))
            return False
        text = result if isinstance(result, str) else f"Committed the plan.\n\n{turns.applied_text(result)}"
        await self._message(session, AuthorType.FACT, "fact", text)
        if (problem := turns.applied_problem(result)) is not None:
            await self._message(session, AuthorType.FACT, "fact", problem)
        return True

    async def _turn(self, session: Session, message: str, taken_at: datetime | None = None) -> None:
        """
        Run one turn (the opening one without a session), take its reply and output, then checkpoint.

        The reply is recorded before the checkpoint (a commit and a push behind the secret scan), so the person reads
        it without waiting for git. The state stays `thinking` until the checkpoint is done: no Send or Commit plan
        runs against an unpushed work branch. A failed or stopped turn checkpoints too (shielded, in the `finally`).
        """
        step, run = session.step, self.run
        session.state, session.notes = SessionState.THINKING, []
        prompt = run.stage(step.id).prompt or step.prompt  # the workflow file's prompt over the code's
        turn = Turn(output_schema=turns.turn_schema(step.output), writes=step.writes, message_at=taken_at)
        outside: dict[str, list[str]] = {}
        limited = False
        try:
            if step.paths:
                await run.checkpoints.limit_to(step.paths)
                limited = True
            try:
                result = await run.agents.turn(step.id, prompt, message, session.session_id, turn, harness=step.harness)
            except ActivityError as exc:  # timed out, or interrupted twice: the person may try again
                run.raise_if_stopped()
                result = StepResult(outcome=StepOutcome.FAILED_ERROR, summary=f"the turn failed: {exc.cause or exc}")
            session.turns += 1
            session.session_id = result.session_id or session.session_id
            await self._take(session, result)
        finally:
            try:
                if step.writes:
                    await run.checkpoints.checkpoint()
            finally:
                if limited:
                    outside = run.checkpoints.unlimit()
        if outside:
            await self._outside(session, outside)
        if step.writes:
            await self._checkpoint_problem(session)
        if step.check is not None:
            await self._check(session)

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

    async def _take(self, session: Session, result: StepResult) -> None:
        """Record a turn's reply and keep its output if it is valid; a failed turn is said in the conversation."""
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

    async def _apply(self, session: Session) -> None:
        """Run the apply callable on the current output; say what it did, to the person and to the agent."""
        if session.apply is None or session.output is None:  # refused by `_refusal`
            return
        session.state = SessionState.APPLYING
        problem = None
        try:
            result = await session.apply(session.output)
            text, problem = turns.applied_text(result), turns.applied_problem(result)
            if isinstance(result, BaseModel):
                session.applied = result.model_dump(mode="json")
        except ActivityError as exc:
            self.run.raise_if_stopped()
            text = f"Apply failed: {exc.cause or exc}"
        session.notes.append(f"## The person applied your output\n\n{text}")
        await self._message(session, AuthorType.FACT, "fact", text)
        if problem is not None:  # such as labels fact does not define: said as a checkpoint that pushed nothing is
            session.notes.append(problem)
            await self._message(session, AuthorType.FACT, "fact", problem)

    async def _message(self, session: Session, author_type: AuthorType, author: str, body: str) -> None:
        self._messages += 1
        message = RecordMessageInput(
            run_id=self.run.input.run_id,
            key=f"m{self._messages}",
            author_type=author_type,
            author=author,
            source=MessageSource.SESSION,
            body=body,
            stage_id=session.step.id,
            at=workflow.now(),
        )
        await self.run.record(RECORD_MESSAGE, message)
