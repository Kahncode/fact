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
  session (`AgentSteps.turn`). A reply is its structured answer's required `reply` (streamed to the person as it is
  written where the harness can), with its optional `output`, validated against the step's `output` model; the
  last valid one is the step's current output.
- **Edit**: the person's whole new output (validated against the step's `output` model) replaces the current one; the
  agent hears of it with the next message, as it heard of its own.
- **Pause**: a planning session's run ends at once, as after `idle_stop` (below), with the reason `paused`; any other
  step releases its slot and workspace (the long wait) and waits, and the next message resumes the session on a fresh
  workspace.

A step called with `commit` is a planning session (`docs/spec/planning-sessions.md`, Proposal and commit): its current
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
checkpoint pushes, and the state stays `thinking` until it is done), an Apply or a commit runs, the update is refused,
but a message: one sent while a turn runs is held (`SessionStatus.queued`, one at most: another replaces it, and the
update's `SessionAck` says so) and is the next turn's as soon as the turn's checkpoint ends; Cancel drops it. A running
turn says where it is (`SessionStatus.phase`: the slot, the workspace, the restored session, the agent starting, the
checkpoint, set here through `Run.activity`; the agent step's heartbeat says when it requests and answers). A turn that
fails is said in the conversation and the step waits again. The wait holds no activity. The step keeps the run's slot and workspace during a
turn and for `interactive.idle_stop` (`RunInput.idle_stop`, 30 minutes) after the last reply. Then a planning session's
run ends (`docs/spec/planning-sessions.md`, Drafts): it checkpoints, saves the agent's session file (recorded as the
run's `session` output, `SavedSession`) and ends `stopped` with the reason `idle` (or `paused`), keeping its draft: the
proposal, the conversation, the work branch and that file; it notifies no one (the draft waits in Chats). A message sent
to the draft starts the next run with `RunInput.resumed_session` and the message (`RunInput.resume_message`): the step
records the message in the conversation, restores the file and resumes that session with the message as its first
turn's prompt (else, the file missing, it opens a new one from the stored proposal and the handoff, the message after
that context); the run's instructions (`RunInput.instructions`) go into that resumed opening turn, as a new session
gets them in its context. Any other step takes the long
wait instead (`fact.sdk.long_waits`); the next message asks for a slot again, prepares a fresh workspace and restores
the session. Each turn records how long each of its phases took, from the person's message (the opening turn's from
the run's start), on its agent step (`outputs.timings`, `fact.sdk.turn_clock`). A planning checkpoint finding
a commit's merge still stopped is said, and every message is recorded through `record_message`, best effort; the
session's state is `fact.sdk.interactive_session`, its draft's stop and restore `fact.sdk.interactive_drafts`.
On a harness declaring `instructions`, the context is the session's instructions on every turn and each prompt the
person's message as written, so `/<name>` runs a command; a turn that ran one of the agent's own (`/compact`) is a
notice, leaving the output and `plan_complete` as they were (`fact.sdk.interactive_prompts`).
"""

from pydantic import BaseModel
from temporalio import workflow
from temporalio.exceptions import ActivityError, ApplicationError

with workflow.unsafe.imports_passed_through():
    from fact.core.conversation import AuthorType
    from fact.core.gates import (
        QueuedMessage,
        SessionAck,
        SessionAction,
        SessionActionType,
        SessionState,
        SessionStatus,
    )
    from fact.core.harness_spec import INSTRUCTIONS
    from fact.sdk import interactive_turns as turns
    from fact.sdk.commit_error import CommitError
    from fact.sdk.interactive_choices import opening_choice
    from fact.sdk.interactive_drafts import IDLE, PAUSED, restore_draft, stop_draft
    from fact.sdk.interactive_prompts import opening_prompt, turn_message
    from fact.sdk.interactive_session import Apply, Commit, Interactive, Session, action_refusal
    from fact.sdk.interactive_turn_steps import InteractiveTurnSteps
    from fact.sdk.turn_clock import TurnClock


class InteractiveSteps(InteractiveTurnSteps):
    async def converse[O: BaseModel](
        self, step: Interactive[O], context: str, apply: Apply[O] | None, commit: Commit[O] | None = None
    ) -> O | None:
        """Run the opening turn, then each action of the person's until Finish or a commit; return the last output."""
        session = Session(step=step, apply=apply, commit=commit, choice=opening_choice(step, self.run.input))
        self._session = session
        message = self.run.input.resume_message  # the person's message that resumed a draft, if any
        # the opening turn answers the request that started the run: its draft's restore counts in it
        opening = TurnClock(workflow.info().workflow_start_time)
        self._clock = opening
        context = await self._opening(session, context)
        try:
            if message is not None:
                await self._message(session, AuthorType.PERSON, message.author or "person", message.text)
            await self._turn(session, context, opening)
            while True:
                action = await self._next(session)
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
                # a new message: the agent says again whether the plan is complete (a command turn puts it back)
                session.complete_before, session.plan_complete = session.plan_complete, False
                session.choice = action.choice or session.choice  # its pick runs from its own turn on
                clock = TurnClock(workflow.now())  # the turn is timed from here (`fact.sdk.turn_clock`)
                await self._message(session, AuthorType.PERSON, action.author or "person", action.text)
                prompt, rules = turn_message(session.notes, action.text, session.instructions)
                await self._turn(session, prompt, clock, rules)
        finally:
            self._session = None
            self._clock = None

    async def _opening(self, session: Session, context: str) -> str:
        """
        Return the opening turn's prompt (`fact.sdk.interactive_prompts`); a planning session starts from its proposal.

        A restored draft resumes the agent's own session. A harness declaring `instructions` takes the context as them,
        on every turn (`Session.instructions`).
        """
        run = self.run
        restored = False
        if session.commit is not None:  # a continued planning session starts from its stored proposal
            session.output, context = turns.resumed_proposal(run.input.proposal, session.step.output, context)
            restored = await restore_draft(run, session)  # a draft resumed: the agent picks up its own session
        takes = run.harness(session.harness).can(INSTRUCTIONS)
        session.instructions = context if takes else None
        planning = session.commit is not None
        return opening_prompt(run.input, context, takes=takes, restored=restored, planning=planning)

    def status(self) -> SessionStatus | None:
        if self._session is None:
            return None
        status = self._session.status(self.run.input.task.key)
        return status.model_copy(update={"conflict": self.run.checkpoints.conflict, "action": self.run.actions.current})

    async def _wait(self, session: Session) -> None:
        """
        Wait for the person's next action; idle past `idle_stop`, a planning session's run ends (`stop_draft`).

        Any other step releases its slot and workspace instead (the long wait), then waits without a timer: the next
        turn asks for a slot again, in a fresh workspace with the session restored.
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

    def act(self, action: SessionAction) -> SessionAck:
        """
        Take a validated action; one that another got ahead of is refused.

        A message while a turn runs (or right after another message, before its turn starts) is held as the next
        turn's (`Session.queued`), replacing one held already; Cancel drops it. Workflow state: a worker that restarts
        replays the update, so the message is still held.
        """
        if (problem := self._refusal(action)) is not None:
            raise ApplicationError(problem)
        session = self._session
        if session is None:  # refused by `_refusal`
            return SessionAck()
        if action.action == SessionActionType.CANCEL:
            session.queued = None
            return SessionAck()
        if action.action == SessionActionType.SEND and self._busy(session):
            replaced = session.queued is not None
            session.queued = QueuedMessage(
                text=action.text, author=action.author, at=workflow.now(), choice=action.choice
            )
            return SessionAck(queued=True, replaced=replaced)
        self._actions.append(action)
        return SessionAck()

    def _busy(self, session: Session) -> bool:
        """Say whether a turn runs or a message waits to start the next one: a message now is queued behind it."""
        pending = bool(self._actions) and self._actions[0].action == SessionActionType.SEND
        return session.state == SessionState.THINKING or pending

    def _refusal(self, action: SessionAction) -> str | None:
        session = self._session
        if session is None:
            return "no interactive step is waiting for you"
        queues = action.action == SessionActionType.CANCEL or (
            action.action == SessionActionType.SEND and self._busy(session)
        )
        if self._actions and not queues:
            return "wait for the last action to finish"
        return action_refusal(session, action, self.run.input)

    async def _next(self, session: Session) -> SessionAction:
        """Return the person's next action: the message queued during the last turn at once, else the next one sent."""
        queued, session.queued = session.queued, None
        if queued is not None:
            return SessionAction(
                action=SessionActionType.SEND, text=queued.text, author=queued.author, choice=queued.choice
            )
        session.state = SessionState.WAITING
        await self._wait(session)
        return self._actions.pop(0)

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
