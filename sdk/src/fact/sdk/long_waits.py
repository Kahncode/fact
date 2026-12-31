"""
Long waits, a component of the run: a run waiting on a person holds no slot and no workspace.

A long wait (a gate, an agent's question, a review) may last weeks, so before it the run gives its slot back
(`fact.sdk.slots`), saves what its workspace holds, and tears its sandbox and workspace down (`enter`;
`docs/spec/runs.md`, Long waits). Saving is a checkpoint (`before_wait`): it commits what each clone holds uncommitted as
a `wip:` commit (`wait_message`) and pushes it, a step limited to paths first undoing what it changed outside them, a
read-only one everything it changed (`CheckpointInput.before_wait`). When the wait is inside an agent session (a
question), the session's file then goes to the artifact store (`save_session`). The next step that needs a workspace
prepares a fresh one from the remote task branch and runs setup again (`Run.workspace`), and the sessions saved are put
back in it (`restore`), so `--resume` keeps the agent's context and finds its edits. Waiting for CI is not a long wait:
it keeps both.

A push or a save that fails is retried on workflow timers, with delays doubling from `FIRST_RETRY` up to
`LONGEST_RETRY`, for `SAVE_FOR`; the run keeps its workspace meanwhile and its status says what it retries
(`waiting`). A worker restart loses nothing: the timers and what was saved are in Temporal's history. Still failing,
the run ends `failed`, its summary (and so its handoff note) saying what was not saved. Uncommitted work the
checkpoint could not commit (a merge in progress, a clone off its task branch) ends it at once: a retry would not
change it. A foreign push or a secret refused still ends it `needs_human`, and
a file over GitHub's size limit `failed`, at once (`fact.sdk.checkpoints`). A stop during the
wait needs no workspace: the handoff note names the commits pushed.

`LongWaitSteps` uses the run's `input`, `handle`, `slots.release`, `checkpoints`, `github_runner`, `human`, `attempts`,
`activity` and `teardown`.
"""

from datetime import timedelta
from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import CHECKPOINT, RESTORE_SESSION, SAVE_SESSION
    from fact.core.artifacts import session_key
    from fact.core.enums import RunOutcome
    from fact.core.session_inputs import SessionFileInput
    from fact.core.types import RunResult, WorkspaceHandle
    from fact.sdk.component import Component
    from fact.sdk.outcomes import RunEnded

if TYPE_CHECKING:
    from fact.sdk.run import Run

SAVE_FOR = timedelta(hours=1)  # how long a push or a session save before a long wait is retried
FIRST_RETRY = timedelta(minutes=1)
LONGEST_RETRY = timedelta(minutes=15)


def wait_message(stage_id: str | None, attempt: int | None) -> str:
    """Return the message of the WIP commit a long wait's checkpoint makes, if a clone holds uncommitted work."""
    if stage_id is None:
        return "wip: before a wait, uncommitted work"
    return f"wip: {stage_id} #{attempt} before a wait, uncommitted work"


def _failed(problems: list[str], *, retried: bool) -> RunEnded:
    """Return the run's `failed` end, naming what a long wait could not save."""
    tried = f" after retrying for {SAVE_FOR}" if retried else ""
    summary = (
        f"Before waiting on a person, the run could not save its work{tried}, so it ended with its workspace as it is: "
        + "; ".join(problems)
    )
    return RunEnded(RunResult(outcome=RunOutcome.FAILED, summary=summary))


class LongWaitSteps(Component):
    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self.saved: dict[str, str] = {}  # session id -> the stage that ran it: saved, not yet put back in a workspace

    async def enter(self, stage_id: str | None = None, session: str | None = None) -> None:
        """
        Before a long wait: give the slot back, push, save `session` (run by `stage_id`), tear the workspace down.

        Nothing but the slot without a workspace. A push or a save that keeps failing ends the run (`_save_all`).
        """
        run = self.run
        await run.slots.release()
        if run.handle is None:
            return
        await self._save_all(stage_id, session)
        await run.teardown()
        run.forget_workspace()

    async def _save_all(self, stage_id: str | None, session: str | None) -> None:
        """Push the run's work and save `session`, retrying what fails for `SAVE_FOR`; else end the run `failed`."""
        run = self.run
        deadline = workflow.now() + SAVE_FOR
        delay = FIRST_RETRY
        pushed = False
        saved = not (stage_id and session)
        while True:
            problems: list[str] = []
            if not pushed:
                pushed = await self._push(stage_id, problems)
            if pushed and not saved and stage_id and session:
                saved = await self._save(stage_id, session, problems)
            if (pushed and saved) or deadline <= workflow.now():
                if delay > FIRST_RETRY:  # it said what it retried: no longer
                    run.human.note_waiting(None)
                if pushed and saved:
                    return
                raise _failed(problems, retried=True)
            left = deadline - workflow.now()
            pause = min(delay, left)
            retrying = f"retrying in {pause} before the wait: {'; '.join(problems)}"
            run.human.note_waiting(retrying)
            workflow.logger.warning("run %s: %s", run.input.run_id, retrying)
            await workflow.sleep(pause)
            delay = min(delay * 2, LONGEST_RETRY)

    async def _push(self, stage_id: str | None, problems: list[str]) -> bool:
        """
        Commit what the clones hold as a WIP commit and push it; whether everything is pushed.

        What a retry cannot change (uncommitted work left, a planning run's merge conflict or file over GitHub's size limit, a GitHub runner job past its
        limit) ends the run at once.
        """
        run = self.run
        run.github_runner.refuse_past_limit(CHECKPOINT)
        if stage_id is None:
            stage_id, attempt = run.human.position()
        else:
            attempt = run.attempts(stage_id)
        checkpoints = run.checkpoints
        if (
            await checkpoints.checkpoint(wip=wait_message(stage_id, attempt), before_wait=True)
            and not checkpoints.dirty
        ):
            return True
        if checkpoints.dirty:
            left = f"uncommitted work in {', '.join(checkpoints.dirty)} could not be committed"
            raise _failed([f"{left} (a merge in progress, or a clone off its task branch)"], retried=False)
        if (final := checkpoints.conflict or checkpoints.refused or checkpoints.too_large) is not None:
            raise _failed([final], retried=False)
        problems.append(f"commits not pushed: {checkpoints.problem or 'the checkpoint did not push them'}")
        return False

    async def _save(self, stage_id: str, session: str, problems: list[str]) -> bool:
        """Save the session's file; False when it failed, saying why in `problems`."""
        handle = self.run.handle
        if handle is None:
            return True
        try:
            saved = await self.run.activity(SAVE_SESSION, self._spec(handle, stage_id, session), bool)
        except ActivityError as exc:
            problems.append(f"agent session {session} not saved: {exc.cause or exc}")
            return False
        if saved:
            self.saved[session] = stage_id
        return True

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
        )
