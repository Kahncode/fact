"""
The steps of a session's running action, a component of the run (`docs/spec/ui-chats.md`, Actions in the conversation).

Commit plan and Open PR (`fact.sdk.planning`) `start` their action with every step to come, `pending`, then run each
in a `step` block: running from its start, passed at its end with what it did (`done`) and a link, failed with the
error that left the block, which goes on as it was. The action is kept in workflow state, so a worker restart replays
it, given in the session's status (`SessionStatus.action`) until the next one starts, and recorded as the run's
`action` output at each change, so a reload and a run that ended read it too (`fact.core.action_steps`). Its `prs`
are the PRs it opened: a webhook about one wakes the run (`fact.api.webhooks.wake`).
"""

from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.action_steps import ACTION_KEY, ActionProgress, ActionStep, ActionStepState
    from fact.core.enums import OutputType
    from fact.core.types import PRRef, RunOutput
    from fact.sdk.component import Component

if TYPE_CHECKING:
    from fact.sdk.run import Run


class ActionSteps(Component):
    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self.current: ActionProgress | None = None  # the running action, or the last one until the next starts

    async def start(self, label: str, steps: Sequence[tuple[str, str]]) -> None:
        """Start the action `label` with its steps to come, each `(step_id, label)`, all pending."""
        listed = [ActionStep(step_id=step_id, label=text) for step_id, text in steps]
        self.current = ActionProgress(label=label, started_at=workflow.now(), steps=listed)
        await self._record()

    async def end(self) -> None:
        """End the action, done or failed: the steps it never reached stay pending."""
        if self.current is not None:
            self.current = self.current.model_copy(update={"ended_at": workflow.now()})
            await self._record()

    @asynccontextmanager
    async def step(self, step_id: str) -> AsyncGenerator[None]:
        """
        Run the step `step_id`: running now, passed at the end of the block unless `done` or `skip` said otherwise.

        An exception leaving the block fails the step with its message and goes on; a cancellation (the run stopped)
        records nothing.
        """
        await self.update(step_id, state=ActionStepState.RUNNING, started_at=workflow.now(), error=None)
        try:
            yield
        except Exception as exc:
            cause = exc.cause if isinstance(exc, ActivityError) and exc.cause is not None else exc
            await self.update(step_id, state=ActionStepState.FAILED, ended_at=workflow.now(), error=str(cause))
            raise
        if self._state(step_id) == ActionStepState.RUNNING:
            await self.update(step_id, state=ActionStepState.PASSED, ended_at=workflow.now())

    async def done(self, step_id: str, result: str, url: str | None = None) -> None:
        """Mark the step `step_id` passed, with what it did and where to see it."""
        await self.update(step_id, state=ActionStepState.PASSED, ended_at=workflow.now(), result=result, url=url)

    async def skip(self, step_id: str, reason: str) -> None:
        """Mark the step `step_id` skipped, not needed, saying why (no spec change: no PR to open)."""
        await self.update(step_id, state=ActionStepState.SKIPPED, ended_at=workflow.now(), result=reason)

    async def update(self, step_id: str, **fields: object) -> None:
        """Change the step `step_id` (its `result` while it runs: what it waits on); unchanged, nothing is recorded."""
        current = self.current
        if current is None:
            return
        steps = [s.model_copy(update=fields) if s.step_id == step_id else s for s in current.steps]
        self.current = current.model_copy(update={"steps": steps})
        await self._record()

    async def add_prs(self, prs: Sequence[PRRef]) -> None:
        """Note the PRs the action opened, so a webhook about one wakes the run."""
        if self.current is None:
            return
        known = {(pr.repo, pr.number) for pr in self.current.prs}
        added = [pr for pr in prs if (pr.repo, pr.number) not in known]
        self.current = self.current.model_copy(update={"prs": [*self.current.prs, *added]})
        await self._record()

    def _state(self, step_id: str) -> ActionStepState | None:
        found = [s.state for s in self.current.steps if s.step_id == step_id] if self.current is not None else []
        return found[0] if found else None

    async def _record(self) -> None:
        action = self.current
        if action is None:
            return
        url = action.prs[0].url if action.prs else None
        output = RunOutput(output_type=OutputType.ACTION, key=ACTION_KEY, url=url, data=action.model_dump(mode="json"))
        await self.run.lifecycle.record_output(output)
