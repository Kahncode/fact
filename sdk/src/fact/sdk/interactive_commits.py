"""
What an `Interactive` step writes when the person says so (`fact.sdk.interactive`): its commit, or an Apply.

A failure of either is said in the conversation and leaves the session open, to try again.
"""

from pydantic import BaseModel
from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.conversation import AuthorType
    from fact.core.gates import SessionState
    from fact.sdk import interactive_turns as turns
    from fact.sdk.commit_error import CommitError
    from fact.sdk.interactive_actions import InteractiveActionSteps
    from fact.sdk.interactive_fact import PLAN_WRITTEN, home_of
    from fact.sdk.interactive_session import Commit, Session
    from fact.sdk.plan_fact_change import FactChange


class InteractiveCommitSteps(InteractiveActionSteps):
    """The commit and the Apply of the interactive step the run is in."""

    async def _commit(self, session: Session) -> bool:
        """Run the commit on the current output; whether it finished. A failure is said and leaves the session open."""
        if session.commit is None or session.output is None:  # refused by `_refusal`
            return False
        session.state = SessionState.COMMITTING
        label = session.step.commit_label
        try:
            result = await self._committed(session, session.commit, session.output)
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

    async def _committed[O: BaseModel](self, session: Session, commit: Commit[O], output: O) -> object:
        """Run the commit; one that wrote the plan but not its `.fact/` PR leaves the session what is left of it."""
        plan = self.run.plan_commit
        plan.fact = FactChange(home_of(self.run.input), session.checked_tree) if session.step.chat_paths else None
        try:
            return await commit(output)
        finally:
            if (left := plan.left) is not None:  # stored on a stop too: a resumed draft writes nothing twice
                plan.left, session.output, session.spec_changed = None, left, False
                session.notes.append(PLAN_WRITTEN)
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
