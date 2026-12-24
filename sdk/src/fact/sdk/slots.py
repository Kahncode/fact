"""
The run's slot in its runner pool, a component of the run: given back for a long wait, asked for again after it.

A slot covers compute, not the whole run (`docs/spec/scheduling.md`, Run queue). A run holds one from its start until a
long wait (a gate, a question, a review), which gives it back first (`release`, through the
`record_run_slot` control activity, so the pool's next task may start). The next step that needs compute (an activity
of the run's runner, or preparing its workspace) asks for one (`acquire`): its run row is marked `wants_slot`, and the
run waits for the `slot_granted` signal, which `start_next` sends to the oldest such run before it starts any new
task. Waiting for CI is not a long wait, and work that needs no compute (a merge) never asks. A run with a light
workspace (`FactWorkflow.light_workspace`: planning, onboarding) has a person waiting on it, so it asks `past_cap`:
the API gives it a slot at once, past the cap, as its start did.

Each grant names its pool (`GrantedPool`, `docs/spec/runner-pools.md`, The pool is chosen at every grant): `pool` is
the one the run's next workspace is prepared on, its start's until another is granted. It changes only as a slot is
taken, when the run has no workspace, so a workspace's machine never does.

Both the request and the grant survive a worker restart: the request is on the run row, the grant in the workflow's
history. A release or a request the API refuses is logged and the run goes on, as with any bookkeeping: the run's work
matters more than the cap.

A restart (`RunInput.starts_without_slot`) starts holding none: its start asked for one, which its first compute claims.
A grant sent before it asks, even before its first workflow task, is remembered: the row may not say so yet.

`SlotSteps` uses the run's `input`, `activity`, `human` (its `waiting` note), `interactive` (a turn's phase) and
`stop_requested`.
"""

from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import PREPARE_WORKSPACE, RECORD_RUN_SLOT, SAVE_SESSION, TEARDOWN_WORKSPACE
    from fact.core.activity_inputs import RunSlotInput
    from fact.core.activity_specs import spec_for
    from fact.core.gates import SessionPhase
    from fact.core.slot_grants import GrantedPool, RunSlotAnswer
    from fact.sdk.component import Component

if TYPE_CHECKING:
    from fact.sdk.run import Run

WAITING_FOR_SLOT = "waiting for a free slot of its runner pool"


def needs_slot(name: str) -> bool:
    """
    Whether activity `name` is compute: it runs in the run's runner, or prepares it.

    Leaving the runner is not: the teardown, and saving a session before a long wait's teardown (`fact.sdk.long_waits`).
    """
    if name in {TEARDOWN_WORKSPACE, SAVE_SESSION}:
        return False
    return name == PREPARE_WORKSPACE or spec_for(name).zone == "workspace"


class SlotSteps(Component):
    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self.holding = True  # a run starts holding the slot its start took
        self.unclaimed = False  # its start asked for one, which it has not claimed yet (a restart)
        # the pool `slot_granted` named for the request the run waits on, or has yet to claim
        self._granted: GrantedPool | None = None
        self._pool: GrantedPool | None = None  # the pool of the last slot granted, None: its start's

    def start_without(self) -> None:
        """Start holding no slot: the run's start asked for one, granted or not by its first compute."""
        self.holding, self.unclaimed = False, True

    @property
    def pool(self) -> GrantedPool:
        """The pool of the slot the run holds, or held last: its workspaces are prepared there."""
        if self._pool is not None:
            return self._pool
        start = self.run.input
        return GrantedPool(
            pool=start.runner_pool, runner_workflow=start.runner_workflow, job_deadline_margin=start.job_deadline_margin
        )

    async def _take(self, granted: GrantedPool | None) -> None:
        """Hold the slot of the pool `granted`; on another pool than before, a `github` one's job is left first."""
        self.holding, self.unclaimed = True, False
        if granted is None or granted == self.pool:
            return
        workflow.logger.info("the run goes on in pool %s, after %s", granted.pool, self.pool.pool)
        await self.run.github_runner.leave()
        self._pool = granted

    async def release(self) -> None:
        """Give the run's slot back before a long wait, so another task may start; nothing when it has none."""
        if not self.holding and not self.unclaimed:
            return
        # asking again finds out if the API never took it back: it still holds it then
        self.holding = self.unclaimed = False
        spec = RunSlotInput(run_id=self.run.input.run_id, ask=False)
        try:
            await self.run.activity(RECORD_RUN_SLOT, spec, RunSlotAnswer)
        except ActivityError as exc:
            workflow.logger.warning("giving the slot back failed: %s", exc.cause or exc)

    async def acquire(self, waiting: str = WAITING_FOR_SLOT, *, past_cap: bool | None = None) -> None:
        """
        Ask for a slot and wait until `start_next` grants one; nothing when the run holds one, or is stopping.

        `waiting` is what the run's status says it waits on meanwhile (a paused pool's hold, `fact.sdk.pool_holds`).
        `past_cap` None: a light workspace's request goes past the pool's cap and its pause.
        """
        if self.holding or self.run.stopping or self.run.stop_requested():
            return
        if not self.unclaimed:  # an unclaimed slot's grant may have come already, and is not sent again
            self._granted = None
        try:
            past_cap = type(self.run.workflow).light_workspace if past_cap is None else past_cap
            spec = RunSlotInput(run_id=self.run.input.run_id, ask=True, past_cap=past_cap)
            answer = await self.run.activity(RECORD_RUN_SLOT, spec, RunSlotAnswer)
        except ActivityError as exc:
            workflow.logger.warning("asking for a slot failed, going on without one: %s", exc.cause or exc)
            answer = RunSlotAnswer(holds_slot=True)
        granted = answer.granted
        if not answer.holds_slot:
            workflow.logger.info("the run waits for a slot")
            self.run.human.note_waiting(waiting)
            self.run.interactive.note_phase(SessionPhase.WAITING_FOR_SLOT)  # a turn waits on it
            since = workflow.now()
            try:
                await workflow.wait_condition(lambda: self._granted is not None)
            finally:
                self.run.human.note_waiting(None)
                self.run.interactive.note_slot_wait(since)
            granted = self._granted
        await self._take(granted)

    def granted(self, pool: GrantedPool) -> None:
        """Take the `slot_granted` signal; a repeated one, the run asking for none, is dropped by its next request."""
        self._granted = pool
