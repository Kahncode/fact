"""
A paused pool's hold, a component of the run: a run going on stops at its next step that needs the runner.

Before such a step (an agent session, the checks, a script; `before_step`), a run holding its slot asks the API whether
its pool's pause holds it (`read_pool_hold`; `docs/spec/runner-pools.md`, What a pause holds). Held, it enters a long
wait (`fact.sdk.long_waits`: its slot given back, its work pushed, the session it resumes saved, its workspace torn
down) and asks for a slot again (`fact.sdk.slots`), which `start_next` grants in the next of the project's pools that
can take the run, before any new task, else once the pause ends.
The next step then prepares a fresh workspace and puts the session back, so the agent keeps its context. A step that
is running is never interrupted, and work that needs no runner (waiting for CI, a review, a merge) never asks. A run
that holds no slot (after a long wait) needs no check: its request is the API's to hold. A restart, which starts with
none, checks before its first step so its status says what holds it. A run with a light workspace
(planning, onboarding) has a person waiting on it and is never held, nor is a run a person started during the pause
(the API's rule, `fact.api.run_holds`). A check that fails is logged and the run goes on.

A session the account's usage limit refused (`outputs.session_end` `rate_limited`; the runner paused its pools until
the reset, `fact.worker.usage_watch`) enters a long wait too (`wait_for_reset`): it is saved, the run asks for a slot,
and the caller resumes the same session, on another pool's account when one takes it. Granted one in the pool that
refused it before the reset the step gave (`LIMIT_WAIT` when it gave none), the run gives it back and waits until then
on a durable timer: no pause holds it (a light one, or one whose pause could not be written), and it would resume into
the same refusal at once. It is no failure: it counts toward no retry and sends no notification.

A runner configuration error (`fact.sdk.runner_configuration`: a secret the machine lacks, a credential refused, a
workflow's own) pauses the pool until a person resumes it (the `pause_misconfigured_pool` control activity), and the run
leaves it the same way (`wait_until_configured`), whoever started it: it goes on in the next pool that can take it. A pause that cannot be written is tried again after
`UNPAUSED_WAIT`, so the run never meets the same error in a tight loop.

An error of the workflow's code (`fact.sdk.workflow_errors`) pauses the pool the same way (`pause_for_code_error`), but the
run then ends instead of waiting.

Everything lives in Temporal's history (the activity's answer, the timer, the grant), so a worker restart loses nothing.

`PoolHoldSteps` uses the run's `input`, `workflow`, `stopping`, `stop_requested`, `slots`, `long_waits`, `human` and
`activity`.
"""

from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import PAUSE_MISCONFIGURED_POOL, READ_POOL_HOLD, machine_of
    from fact.core.activity_inputs import MisconfiguredPoolInput, PoolHoldInput
    from fact.core.harness_protocol import LIMIT_RESETS_OUTPUT, SESSION_END_OUTPUT
    from fact.core.payload_text import cut_text
    from fact.core.pool_pause import PoolHoldAnswer
    from fact.core.types import StepResult
    from fact.core.usage_reserve import RESET_MARGIN
    from fact.sdk.component import Component
    from fact.sdk.runner_configuration import RunnerConfigurationError

if TYPE_CHECKING:
    from fact.sdk.workflow_errors import CodeError

LIMIT_WAIT = timedelta(hours=1)  # how long a refused session waits when its harness gave no reset
UNPAUSED_WAIT = timedelta(minutes=10)  # before pausing a misconfigured pool is tried again
REASON_MAX_BYTES = 1500  # of a runner configuration error, as the pause's reason (the API refuses over 2000 characters)
CONFIGURED_RESUMED = (
    "the machine was not set up for this session; it is fixed, or this is another machine: go on where you were."
)
LIMIT_RESUMED = "the account's usage limit stopped the session, and it has reset since: go on where you were."


def limit_refused(result: StepResult) -> bool:
    """Whether the account's usage limit refused the session: the run waits for the reset, then resumes it."""
    return result.outputs.get(SESSION_END_OUTPUT) == "rate_limited"


def _utc(at: datetime) -> str:
    return f"{at:%Y-%m-%d %H:%M} UTC"


class PoolHoldSteps(Component):
    async def before_step(self, stage_id: str | None = None, session: str | None = None) -> None:
        """
        Before a step that needs the runner: leave the pool while its pause holds the run; else nothing.

        `session`, run by `stage_id`, is the session the step resumes: it is saved for the wait.
        """
        run = self.run
        if type(run.workflow).light_workspace or run.stopping or run.stop_requested():
            return
        if not run.slots.holding and not run.slots.unclaimed:
            return
        try:
            answer = await run.activity(READ_POOL_HOLD, PoolHoldInput(run_id=run.input.run_id), PoolHoldAnswer)
        except ActivityError as exc:
            workflow.logger.warning("reading the pool's hold failed, going on: %s", exc.cause or exc)
            return
        if answer.hold is None:
            return
        workflow.logger.info("the run is held: %s", answer.hold.detail)
        await run.long_waits.enter(stage_id if session else None, session)
        await run.slots.acquire(f"held: {answer.hold.detail}")

    async def wait_for_reset(self, stage_id: str, result: StepResult, session: str | None) -> None:
        """
        Leave the pool whose account's usage limit refused a session, saving `session` (run by `stage_id`).

        The run goes on in another pool as soon as one takes it, else in the same one once the limit reset.

        The caller then resumes the session (`LIMIT_RESUMED`), or starts it over without one.
        """
        run = self.run
        until, refused_by = self._reset(result), run.slots.pool.pool
        waiting = f"the account's usage limit refused the {stage_id} session: waiting until {_utc(until)}"
        workflow.logger.info(waiting)
        await run.long_waits.enter(stage_id if session else None, session)
        await run.slots.acquire(waiting)
        if run.slots.pool.pool != refused_by or until <= workflow.now():
            return
        await run.slots.release()
        run.human.note_waiting(waiting)
        try:
            if (left := until - workflow.now()) > timedelta(0):
                await workflow.sleep(left)
        finally:
            run.human.note_waiting(None)
        await run.slots.acquire(waiting)

    async def wait_until_configured(
        self, error: RunnerConfigurationError, stage_id: str | None = None, session: str | None = None
    ) -> bool:
        """
        Pause the run's pool for `error`, raised at `stage_id`, and wait for a slot, `session` saved.

        The slot is of the next pool that can take the run, else of this one once a person resumed it. The caller then
        runs again what raised it. False for a chat, which only pauses the pool: a pause never holds one,
        and its person is told at once.
        """
        run = self.run
        spec = self._pause_input(str(error) or type(error).__name__, stage_id)
        workflow.logger.warning("the runner is not set up for %s: %s", stage_id, spec.reason)
        paused = await self._pause(spec)
        if run.chat:
            return False
        await run.long_waits.enter(stage_id if session else None, session)
        waiting = f"held: {spec.reason}"
        if not paused:
            await self._pause_later(spec, waiting)
        await run.slots.acquire(waiting, past_cap=False)  # never past the pause, a light workspace's run either
        return True

    async def pause_for_code_error(self, error: CodeError, stage_id: str | None) -> None:
        """
        Pause the run's pool for an error its workflow's code raised at `stage_id`; the caller then ends the run.

        It returns once the pool is paused (a chat's, once tried): the run counts toward no failure cap, so its task
        would otherwise start again at once, for ever.
        """
        spec = self._pause_input(str(error), stage_id)
        spec = spec.model_copy(update={"file": error.file, "line": error.line})
        if await self._pause(spec) or self.run.chat:
            return
        await self.run.slots.release()
        await self._pause_later(spec, f"pausing the pool: {spec.reason}")

    def _pause_input(self, reason: str, stage_id: str | None) -> MisconfiguredPoolInput:
        run = self.run
        return MisconfiguredPoolInput(
            run_id=run.input.run_id,
            stage_id=stage_id,
            machine=machine_of(run.handle.task_queue if run.handle else None, run.slots.pool.pool),
            reason=cut_text(reason, REASON_MAX_BYTES),
        )

    async def _pause_later(self, spec: MisconfiguredPoolInput, waiting: str) -> None:
        """Try the pause that could not be written again every `UNPAUSED_WAIT`, until it is."""
        paused = False
        while not paused:
            self.run.human.note_waiting(waiting)
            try:
                await workflow.sleep(UNPAUSED_WAIT)
            finally:
                self.run.human.note_waiting(None)
            paused = await self._pause(spec)

    async def _pause(self, spec: MisconfiguredPoolInput) -> bool:
        try:
            await self.run.activity(PAUSE_MISCONFIGURED_POOL, spec, type(None))
        except ActivityError as exc:
            workflow.logger.warning("pausing the misconfigured pool failed: %s", exc.cause or exc)
            return False
        return True

    @staticmethod
    def _reset(result: StepResult) -> datetime:
        """When the refused session may go on: the limit's reset with its margin, else `LIMIT_WAIT` from now."""
        resets = result.outputs.get(LIMIT_RESETS_OUTPUT)
        if isinstance(resets, str):
            try:
                return datetime.fromisoformat(resets) + RESET_MARGIN
            except ValueError:
                workflow.logger.warning("the limit's reset %r is no time: waiting %s", resets, LIMIT_WAIT)
        return workflow.now() + LIMIT_WAIT
