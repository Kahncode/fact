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

Everything lives in Temporal's history (the activity's answer, the timer, the grant), so a worker restart loses nothing.

`PoolHoldSteps` uses the run's `input`, `workflow`, `stopping`, `stop_requested`, `slots`, `long_waits`, `human` and
`activity`.
"""

from datetime import datetime, timedelta

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import READ_POOL_HOLD
    from fact.core.activity_inputs import PoolHoldInput
    from fact.core.harness_protocol import LIMIT_RESETS_OUTPUT, SESSION_END_OUTPUT
    from fact.core.pool_pause import PoolHoldAnswer
    from fact.core.types import StepResult
    from fact.core.usage_reserve import RESET_MARGIN
    from fact.sdk.component import Component

LIMIT_WAIT = timedelta(hours=1)  # how long a refused session waits when its harness gave no reset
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
