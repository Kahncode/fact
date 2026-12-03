"""
Long waits, a component of the run: a run waiting on a person holds no slot and no workspace.

A long wait (a gate, an agent's question, a review) may last weeks, so before it the run gives its slot
back (`fact.sdk.slots`), then checkpoints its branch and tears its sandbox and workspace down (`enter`;
`10-observability.md`, Run queue). When the wait is inside an agent session (a question), the session's
file goes to the artifact store first (`save_session`). The next step that needs a workspace prepares a fresh one from
the remote task branch and runs setup again (`Run.workspace`), and the sessions saved are put back in it (`restore`),
so `--resume` keeps the agent's context. Waiting for CI is not a long wait: it keeps both.

Nothing is lost to the teardown: a workspace whose commits a checkpoint could not push, whose clones hold changes no
commit has (a session that asked before committing), or whose session could not be saved, is
kept through the wait (a warning in the workflow's log), so the session resumes on the files it left. A stop during the wait
needs no workspace: the handoff note names the commits pushed.

`LongWaitSteps` uses the run's `input`, `handle`, `slots.release`, `checkpoints.checkpoint`, `activity` and
`teardown`.
"""

from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import RESTORE_SESSION, SAVE_SESSION, SessionFileInput
    from fact.core.artifacts import session_key
    from fact.core.types import WorkspaceHandle
    from fact.sdk.component import Component

if TYPE_CHECKING:
    from fact.sdk.run import Run


class LongWaitSteps(Component):
    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self.saved: dict[str, str] = {}  # session id -> the stage that ran it: saved, not yet put back in a workspace

    async def enter(self, stage_id: str | None = None, session: str | None = None) -> None:
        """
        Before a long wait: give the slot back, checkpoint, save `session` (run by `stage_id`), tear the workspace down.

        Nothing but the slot without a workspace. A checkpoint that fails, uncommitted changes or a save that fails
        keep the workspace.
        """
        run = self.run
        await run.slots.release()
        if run.handle is None:
            return
        if not await run.checkpoints.checkpoint():
            workflow.logger.warning("keeping the workspace through the wait: a checkpoint did not push every commit")
            return
        dirty = run.checkpoints.dirty
        if dirty is None or dirty:
            workflow.logger.warning("keeping the workspace through the wait: uncommitted changes in %s", dirty)
            return
        if stage_id and session and not await self._save(run.handle, stage_id, session):
            workflow.logger.warning("keeping the workspace through the wait: session %s was not saved", session)
            return
        await run.teardown()
        run.forget_workspace()

    async def keep(self, stage_id: str, session: str | None) -> bool:
        """
        Checkpoint and save `session` (run by `stage_id`) for a later run, as `enter` does; whether its file is saved.

        A planning run that stops keeps its draft so (`fact.sdk.interactive`): the next run restores the file
        (`restore_from`). Nothing to save without a workspace or a session; a failure is logged.
        """
        run = self.run
        if run.handle is None or session is None:
            return False
        if not await run.checkpoints.checkpoint():
            workflow.logger.warning("stopping with a checkpoint that did not push every commit")
        try:
            return await self.run.activity(SAVE_SESSION, self._spec(run.handle, stage_id, session), bool)
        except ActivityError as exc:
            workflow.logger.warning("saving session %s failed: %s", session, exc.cause or exc)
            return False

    async def restore_from(self, run_id: str, stage_id: str, session: str) -> bool:
        """
        Put back in the run's workspace the session `session` another run saved (`keep`); whether it is there now.

        Prepares the workspace if the run has none yet. A missing file fails at once (`SessionFileInput.fallback`).
        """
        handle = await self.run.workspace()
        spec = self._spec(handle, stage_id, session).model_copy(
            update={"key": session_key(run_id, session), "fallback": True}
        )
        try:
            await self.run.activity(RESTORE_SESSION, spec, type(None))
        except ActivityError as exc:
            workflow.logger.warning("restoring session %s of run %s failed: %s", session, run_id, exc.cause or exc)
            return False
        return True

    async def _save(self, handle: WorkspaceHandle, stage_id: str, session: str) -> bool:
        """Save the session's file; False when it failed. A workspace without it has nothing to resume either."""
        try:
            saved = await self.run.activity(SAVE_SESSION, self._spec(handle, stage_id, session), bool)
        except ActivityError as exc:
            workflow.logger.warning("saving session %s failed: %s", session, exc.cause or exc)
            return False
        if saved:
            self.saved[session] = stage_id
        return True

    async def restore(self) -> None:
        """Put every saved session back in the run's fresh workspace; one that fails is logged (its resume fails)."""
        handle = self.run.handle
        if handle is None:
            return
        for session, stage_id in list(self.saved.items()):
            try:
                await self.run.activity(RESTORE_SESSION, self._spec(handle, stage_id, session), type(None))
            except ActivityError as exc:
                workflow.logger.warning("restoring session %s failed: %s", session, exc.cause or exc)
            del self.saved[session]

    def _spec(self, handle: WorkspaceHandle, stage_id: str, session: str) -> SessionFileInput:
        run = self.run.input
        return SessionFileInput(
            run_id=run.run_id,
            handle=handle,
            stage_id=stage_id,
            session_id=session,
            key=session_key(run.run_id, session),
            defaults=run.defaults,
            stages=run.stages,
        )
