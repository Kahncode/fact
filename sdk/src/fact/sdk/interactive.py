"""
The `Interactive` step type: a person and an agent converse, turn by turn, in the run's workspace.

```python
class Plan(Workflow):
    plan = Interactive("Plan", prompt="plan", output=Proposal)

    async def steps(self) -> None:
        proposal = await self.plan(apply=self.create_tasks)  # a Proposal, or None: the last output at Finish
```

The call runs the opening turn (the prompt, with the call's `context` as `$context`), then waits for the person, who
acts through the `send_message` update (`fact.core.gates.SessionAction`):

- **Send**: the message joins the task's conversation and the agent's next turn answers it. Every turn resumes the
  same harness session (`AgentSteps.turn`), as an `agent_step` activity streamed live through its step's transcript.
  A reply is text (`reply`) and an optional structured `output`, validated against the step's `output` model; the
  last valid one is the step's current output.
- **Apply**: the call's `apply` callable runs on the current output; its result joins the conversation, and the agent
  hears of it with the next message. What it did not write (a proposal's labels fact does not define: `ApplyResult`'s
  `dropped_labels`) is said in a message of its own. Apply can be used any number of times.
- **Finish**: the step ends and returns the last output (None if the agent never gave one).
- **Edit**: the person's whole new output (validated against the step's `output` model) replaces the current one, so
  Apply writes it; the agent hears of it with the next message, as it heard of its own.

One action at a time: while a turn or an Apply runs, the update is refused. A turn that fails is said in the
conversation and the step waits again; the next message resumes the session if it has one. The wait holds no
activity, so the step can be left and resumed at any time. While a person is engaged it keeps the run's slot and
workspace, so a turn costs only the model's time: during a turn and for `interactive.idle_release`
(`RunInput.idle_release`, 10 minutes) after the last reply. Then it takes the long wait (`fact.sdk.long_waits`:
checkpoint, the session saved, teardown, the slot given back), and the next message asks for a slot, which a light
workspace's run gets past its pool's cap, prepares a fresh workspace from the repository cache and restores the
session before its turn (`docs/spec/16-decisions.md`, Interactive sessions resume fast). Each turn's step logs how
long the person waited for its first answer (`Turn.message_at`).
A planning checkpoint after a turn that pushed nothing (`refused`, `conflict`: `fact.sdk.checkpoints`) is said in the
conversation, and the agent hears of it with the next message, so its next turn fixes it.
Every message (the person's, the agent's replies, what Apply did) is recorded with its author and source through the
`record_message` control activity, best effort. `InteractiveSteps` uses the run's `agents.turn`, `checkpoints`,
`stage`, `raise_if_stopped`, `record`, `handle`, `slots` and `long_waits`.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ValidationError
from temporalio import workflow
from temporalio.exceptions import ActivityError, ApplicationError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import RECORD_MESSAGE, RecordMessageInput
    from fact.core.conversation import AuthorType, MessageSource
    from fact.core.enums import StepExecutor, StepOutcome
    from fact.core.gates import SessionAction, SessionActionType, SessionState, SessionStatus
    from fact.core.types import StepResult
    from fact.sdk.agents import Turn
    from fact.sdk.component import Component
    from fact.sdk.interactive_turns import applied_problem, applied_text, turn_schema
    from fact.sdk.steps import Step

if TYPE_CHECKING:
    from fact.sdk.run import Run

type Apply[O: BaseModel] = Callable[[O], Awaitable[object]]


class Interactive[O: BaseModel](Step):
    """A conversation between a person and an agent on `.fact/prompts/<prompt>.md`, until the person finishes it."""

    needs_workspace = True

    def __init__(
        self, label: str, *, prompt: str | None = None, output: type[O] | None = None, writes: bool = True
    ) -> None:
        super().__init__(label, StepExecutor.AGENT)
        self._prompt = prompt
        self.output = output
        self.writes = writes  # each turn ends with a checkpoint, as an `Agent` session does

    @property
    def prompt(self) -> str:
        return self._prompt or self.id

    async def run_on(self, run: Run, context: str = "", *, apply: Apply[O] | None = None) -> O | None:
        """Converse until the person finishes; return the last output. `apply` is what Apply runs on it."""
        return await run.interactive.converse(self, context, apply)


@dataclass
class _Session:
    """The state of the interactive step the run is in."""

    step: Interactive[Any]
    apply: Apply[Any] | None
    state: SessionState = SessionState.THINKING
    turns: int = 0
    reply: str = ""
    output: BaseModel | None = None
    session_id: str | None = None
    applied: dict[str, Any] | None = None  # what the last Apply wrote, when its result is a model
    notes: list[str] = field(default_factory=list)  # for the agent, with the next message: Applies, bad outputs

    def status(self) -> SessionStatus:
        return SessionStatus(
            stage_id=self.step.id,
            state=self.state,
            turns=self.turns,
            reply=self.reply,
            output=None if self.output is None else self.output.model_dump(mode="json"),
            session_id=self.session_id,
            can_apply=self.apply is not None and self.output is not None,
            applied=self.applied,
        )


class InteractiveSteps(Component):
    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self._session: _Session | None = None
        self._actions: list[SessionAction] = []
        self._messages = 0  # recorded in this run: each message's key

    async def converse[O: BaseModel](self, step: Interactive[O], context: str, apply: Apply[O] | None) -> O | None:
        """Run the opening turn, then each action of the person's until Finish; return the last output."""
        session = _Session(step=step, apply=apply)
        self._session = session
        try:
            await self._turn(session, context)
            while True:
                session.state = SessionState.WAITING
                await self._wait(session)
                action = self._actions.pop(0)
                if action.action == SessionActionType.FINISH:
                    return session.output  # type: ignore[return-value] - always validated as `step.output`
                if action.action == SessionActionType.APPLY:
                    await self._apply(session)
                    continue
                if action.action == SessionActionType.EDIT:
                    self._edit(session, action)
                    continue
                session.state = SessionState.THINKING  # before recording it: no second action meanwhile
                taken_at = workflow.now()
                await self._message(session, AuthorType.PERSON, action.author or "person", action.text)
                await self._turn(session, "\n\n".join([*session.notes, action.text]), taken_at)
        finally:
            self._session = None

    def status(self) -> SessionStatus | None:
        if self._session is None:
            return None
        return self._session.status().model_copy(update={"conflict": self.run.checkpoints.conflict})

    async def _wait(self, session: _Session) -> None:
        """
        Wait for the person's next action; idle past `idle_release`, release the slot and workspace first.

        Released, the wait is without a timer: the next turn asks for a slot again. A workspace the long wait keeps
        (unpushed commits, uncommitted changes, a session not saved) stays as it is until then.
        """
        run = self.run
        if run.slots.holding:
            try:
                await workflow.wait_condition(lambda: bool(self._actions), timeout=run.input.idle_release)
            except TimeoutError:
                workflow.logger.info(
                    "%s: idle for %s, releasing its slot and workspace", session.step.id, run.input.idle_release
                )
                await run.long_waits.enter(session.step.id, session.session_id)
            else:
                return
        await workflow.wait_condition(lambda: bool(self._actions))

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
        if session is None:
            return "no interactive step is waiting for you"
        if session.state != SessionState.WAITING or self._actions:
            return f"the step is {session.state}: wait for it to finish"
        if action.action == SessionActionType.SEND and not action.text.strip():
            return "the message is blank"
        if action.action == SessionActionType.APPLY:
            return _apply_refusal(session)
        if action.action == SessionActionType.EDIT:
            return _edit_refusal(session.step, action.output)
        return None

    def _edit(self, session: _Session, action: SessionAction) -> None:
        """Take the person's edited output as the current one; the agent hears of it with the next message."""
        model = session.step.output
        if model is None or action.output is None:  # refused by `_refusal`
            return
        session.output = model.model_validate(action.output)
        edited = session.output.model_dump_json(indent=2, exclude_defaults=True)
        note = (
            f"## The person edited your output\n\nThis is the current one now; build on it.\n\n```json\n{edited}\n```"
        )
        session.notes = [n for n in session.notes if not n.startswith("## The person edited your output")]
        session.notes.append(note)

    async def _turn(self, session: _Session, message: str, taken_at: datetime | None = None) -> None:
        """Run one turn (the opening one without a session) and take its reply and output."""
        step, run = session.step, self.run
        session.state, session.notes = SessionState.THINKING, []
        prompt = run.stage(step.id).prompt or step.prompt  # the workflow file's prompt over the code's
        turn = Turn(output_schema=turn_schema(step.output), writes=step.writes, message_at=taken_at)
        try:
            result = await run.agents.turn(step.id, prompt, message, session.session_id, turn)
        except ActivityError as exc:  # timed out, or interrupted twice: the person may try again
            run.raise_if_stopped()
            result = StepResult(outcome=StepOutcome.FAILED_ERROR, summary=f"the turn failed: {exc.cause or exc}")
        finally:
            if step.writes:
                await run.checkpoints.checkpoint()
        session.turns += 1
        session.session_id = result.session_id or session.session_id
        await self._take(session, result)
        if step.writes:
            await self._checkpoint_problem(session)

    async def _checkpoint_problem(self, session: _Session) -> None:
        """Say a planning checkpoint that pushed nothing, to the person and, with the next message, to the agent."""
        checkpoints = self.run.checkpoints
        if checkpoints.refused is not None:
            note = f"Your checkpoint pushed nothing: commits outside the planning paths. {checkpoints.refused}"
        elif checkpoints.conflict is not None:
            note = f"Your checkpoint pushed nothing: the rebase on the default branch conflicts. {checkpoints.conflict}"
        else:
            return
        session.notes.append(note)
        await self._message(session, AuthorType.FACT, "fact", note)

    async def _take(self, session: _Session, result: StepResult) -> None:
        """Record a turn's reply and keep its output if it is valid; a failed turn is said in the conversation."""
        if result.outcome not in {StepOutcome.PASSED, StepOutcome.NEEDS_HUMAN}:
            await self._message(session, AuthorType.FACT, "fact", f"The turn ended {result.outcome}: {result.summary}")
            return
        outputs = result.outputs
        reply = str(outputs.get("reply") or outputs.get("question") or result.summary)
        session.reply = reply
        await self._message(session, AuthorType.AGENT, session.step.label, reply)
        model = session.step.output
        if model is None or outputs.get("output") is None:
            return
        try:
            session.output = model.model_validate(outputs["output"])
        except ValidationError as exc:
            note = f"Your last output did not match {model.__name__}, so the one before stands: {exc}"
            session.notes.append(note)
            await self._message(session, AuthorType.FACT, "fact", note)

    async def _apply(self, session: _Session) -> None:
        """Run the apply callable on the current output; say what it did, to the person and to the agent."""
        if session.apply is None or session.output is None:  # refused by `_refusal`
            return
        session.state = SessionState.APPLYING
        problem = None
        try:
            result = await session.apply(session.output)
            text, problem = applied_text(result), applied_problem(result)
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

    async def _message(self, session: _Session, author_type: AuthorType, author: str, body: str) -> None:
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


def _apply_refusal(session: _Session) -> str | None:
    """Say why Apply cannot run now: the step has no apply callable, or no output yet."""
    if session.apply is None:
        return f"{session.step.id} has nothing to apply"
    if session.output is None:
        return "there is no output to apply yet"
    return None


def _edit_refusal(step: Interactive[Any], output: dict[str, Any] | None) -> str | None:
    """Say why an edit cannot replace the step's output: no output model, none given, or one that does not match."""
    if step.output is None:
        return f"{step.id} has no output to edit"
    if output is None:
        return "the edit holds no output"
    try:
        step.output.model_validate(output)
    except ValidationError as exc:
        return f"the edited output does not match {step.output.__name__}: {exc}"
    return None
