"""
The workflow's part of an interactive turn's timings (`fact.core.turn_timings`): the phases it runs, in workflow time.

`InteractiveTurnSteps` starts one clock per turn at the person's message (the opening turn's at the run's start, the
request that started it) and the run reports what the turn waited on while it runs (`Run.activity`, `SlotSteps`): the
last turn's background save, the slot it waited for, the fresh workspace's preparation and setup (its container's
start, from the prepared workspace), the saved session restored, then the rest up to the agent step's call. Once the
agent step returned, the reply is recorded, when the person has the turn back (the total); the checkpoint and check
that follow, in the background, are counted apart. The clock then completes the agent step's own timings
(`fact.worker.turn_timing`) with these.
"""

from datetime import datetime, timedelta

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import AGENT_STEP, PREPARE_WORKSPACE, RESTORE_SESSION, SHELL_STEP
    from fact.core.turn_timings import TurnTimings

_SAVE = "save_wait_ms"
_SLOT = "slot_wait_ms"
_WORKSPACE = "workspace_ms"
_RESTORE = "restore_ms"
_CONTAINER = "container_start_ms"
_TURN_START = "turn_start_ms"
_REPLY = "reply_ms"
_CHECKPOINT = "checkpoint_ms"
# the activities a turn waits on before its agent starts, by the phase they count in
_PHASES = {PREPARE_WORKSPACE: _WORKSPACE, SHELL_STEP: _WORKSPACE, RESTORE_SESSION: _RESTORE}
_BEFORE_AGENT = (_SAVE, _SLOT, _WORKSPACE, _RESTORE)  # the waits before the agent step that have their own phase


class TurnClock:
    """The phases one turn ran in the workflow, from `message_at`: each summed in milliseconds."""

    def __init__(self, message_at: datetime) -> None:
        self.message_at = message_at
        self.agent_done = False  # the agent step returned: activities from here on are the reply's and checkpoint's
        self._returned_at: datetime | None = None
        self._replied_at: datetime | None = None
        self._ms: dict[str, int] = {}

    def waited_for_save(self, since: datetime) -> None:
        self._add(_SAVE, workflow.now() - since)

    def waited_for_slot(self, since: datetime) -> None:
        self._add(_SLOT, workflow.now() - since)

    def ran(self, activity: str, since: datetime) -> None:
        """Count activity `activity`, run from `since` to now, in its phase; nothing once the agent step returned."""
        if (phase := _PHASES.get(activity)) is not None and not self.agent_done:
            self._add(phase, workflow.now() - since)

    def calls(self, activity: str) -> None:
        """Note that activity `activity` is called now: the agent step's first call ends the turn's start."""
        if activity != AGENT_STEP or self.agent_done or _TURN_START in self._ms:
            return
        waited = sum(self._ms.get(phase, 0) for phase in _BEFORE_AGENT)
        self._ms[_TURN_START] = max(0, _ms(workflow.now() - self.message_at) - waited)

    def container_started(self, ms: int | None) -> None:
        if ms is not None and not self.agent_done:
            self._add(_CONTAINER, timedelta(milliseconds=ms))

    def returned(self) -> None:
        """Note that the agent step returned, now: what follows is the reply's, then the checkpoint's."""
        self.agent_done = True
        self._returned_at = workflow.now()

    def replied(self) -> None:
        """Note that the reply is recorded, now: the person has the turn back, which ends its total."""
        self._replied_at = workflow.now()
        if self._returned_at is not None:
            self._add(_REPLY, self._replied_at - self._returned_at)

    def checkpointed(self, since: datetime) -> None:
        self._add(_CHECKPOINT, workflow.now() - since)

    def timings(self, agent: TurnTimings) -> TurnTimings:
        """Return the turn's timings: the agent step's `agent`, with the workflow's phases and the total."""
        total = _ms((self._replied_at or workflow.now()) - self.message_at)
        return agent.model_copy(update={**self._ms, "total_ms": total})

    def _add(self, phase: str, took: timedelta) -> None:
        self._ms[phase] = self._ms.get(phase, 0) + _ms(took)


def _ms(took: timedelta) -> int:
    return max(0, round(took.total_seconds() * 1000))
