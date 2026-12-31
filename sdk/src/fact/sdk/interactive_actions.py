"""
The person's actions on an `Interactive` step (the `send_message` update): which it takes now, and how.

One action at a time. A message sent before the agent's first reply joins the first turn (`Session.early`,
`fact.sdk.interactive_early`). While a later turn runs (or a message waits to start the next one), a message is held as
the next turn's (`Session.queued`, one at most: another replaces it, and `SessionAck` says so) and Cancel drops it;
everything else is refused, but what the person answered to a request of the agent's (`ANSWERED`), which is held for a
turn of its own (`Session.answered`) (`fact.sdk.interactive_session.action_refusal`). While only the last turn's save runs, the
session waits for the person: a message is taken as sent, and its turn starts once the save ended
(`fact.sdk.interactive`).
"""

from temporalio import workflow
from temporalio.exceptions import ApplicationError

with workflow.unsafe.imports_passed_through():
    from fact.core.attached_files import with_attached
    from fact.core.conversation import AuthorType
    from fact.core.gates import QueuedMessage, SessionAck, SessionAction, SessionActionType, SessionState
    from fact.sdk.interactive_session import Session, action_refusal
    from fact.sdk.interactive_turn_steps import InteractiveTurnSteps


class InteractiveActionSteps(InteractiveTurnSteps):
    """The `send_message` update's validator and handler, on the interactive step the run is in."""

    async def _first_messages(self, session: Session) -> None:
        """Record the message that started the run, then take those sent before the step opened, in order."""
        if (saved := self.run.input.resumed_session) is not None:
            session.attached.restore(saved.files)
        if (message := self.run.input.resume_message) is not None:
            author = message.author or "person"
            await self._message(
                session, AuthorType.PERSON, author, message.text, answers=message.answers, files=message.files
            )
        ahead, self._ahead = self._ahead or [], None
        for action in ahead:
            refused = self._refusal(action) is not None  # its pick, unchecked until now: it runs on the current one
            self.act(action.model_copy(update={"choice": None}) if refused else action)

    def validate(self, action: SessionAction) -> None:
        """Refuse an action the step cannot take now (the `send_message` validator)."""
        if (problem := self._refusal(action)) is not None:
            raise ValueError(problem)

    def act(self, action: SessionAction) -> SessionAck:
        """
        Take a validated action; one that another got ahead of is refused.

        A message before the first reply joins the first turn. Another while a turn runs (or right after another
        message, before its turn starts) is held as the next turn's (`Session.queued`), replacing one held already;
        Cancel drops it. Workflow state: a worker that restarts replays the update, so the message is still held.
        """
        if (problem := self._refusal(action)) is not None:
            raise ApplicationError(problem)
        session = self._session
        if self._ahead is not None and action.action == SessionActionType.SEND:
            queues = self.run.input.resumed_session is not None  # as once its step opened: one at most is held
            replaced = queues and bool(self._ahead)
            self._ahead = [action] if queues else [*self._ahead, action]
            return SessionAck(queued=queues, replaced=replaced)
        if session is None:  # refused by `_refusal`
            return SessionAck()
        if action.action in {SessionActionType.CANCEL, SessionActionType.ANSWERED}:
            self._beside(session, action)
            return SessionAck()
        if action.action == SessionActionType.SEND and session.early is not None:
            session.choice = action.choice or session.choice
            session.access.user_id = action.user_id
            session.early.texts.append(with_attached(action.text, action.files))
            author = action.author or "person"
            session.early.recorded.append(
                self._record_soon(
                    session, AuthorType.PERSON, author, action.text, answers=action.answers, files=action.files
                )
            )
            return SessionAck()
        if action.action == SessionActionType.SEND and self._busy(session):
            replaced = session.queued is not None
            session.queued = QueuedMessage(
                text=action.text,
                author=action.author,
                user_id=action.user_id,
                at=workflow.now(),
                choice=action.choice,
                answers=action.answers,
                files=action.files,
            )
            return SessionAck(queued=True, replaced=replaced)
        self._actions.append(action)
        return SessionAck()

    def _beside(self, session: Session, action: SessionAction) -> None:
        """Take an action no turn refuses: Cancel, or the person's answer to a request, held behind what runs."""
        if action.action == SessionActionType.CANCEL:
            session.queued = None
        elif session.state == SessionState.WAITING and not self._actions:
            self._actions.append(action)
        else:
            session.answered.append(action)

    def _busy(self, session: Session) -> bool:
        """Say whether a turn runs or a message waits to start the next one: a message now is queued behind it."""
        starts = {SessionActionType.SEND, SessionActionType.ANSWERED}
        pending = bool(self._actions) and self._actions[0].action in starts
        return session.state == SessionState.THINKING or pending

    def _refusal(self, action: SessionAction) -> str | None:
        session = self._session
        typed = action.action == SessionActionType.SEND and not action.label  # an ending's never waits behind a turn
        if self._ahead is not None and self.run.chat and typed:
            return None if action.text.strip() or action.files else "the message is blank"
        if session is None:
            return "no interactive step is waiting for you"
        held = action.action in {SessionActionType.CANCEL, SessionActionType.ANSWERED}
        queues = held or (typed and self._busy(session))
        if self._actions and not queues:
            return "wait for the last action to finish"
        return action_refusal(session, action, self.run.input)
