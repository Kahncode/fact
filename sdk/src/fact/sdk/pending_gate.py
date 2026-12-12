"""
A gate opened beside the run's other stages (`HumanSteps.open_beside`, `fact.sdk.human`).
"""

import asyncio
from typing import TYPE_CHECKING

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import RECORD_GATE_OPENED
    from fact.core.gates import GateAnswer, OpenGate

if TYPE_CHECKING:
    from fact.sdk.human import HumanSteps


class PendingGate:
    """
    A gate opened beside the run's other stages (`HumanSteps.open_beside`, `FactWorkflow.open_gate`).

    Its answer is recorded as soon as it comes, so its step ends then, while the run goes on. `wait` returns the
    answer, and when it has not come yet waits for it as `gate` does: the run `waiting`, its slot and workspace given
    back (a long wait).
    """

    def __init__(self, human: HumanSteps, gate: OpenGate, step_id: str | None) -> None:
        self.gate = gate
        self._human = human
        self._step_id = step_id
        self._waits = False  # the run waits on it (`wait`): its answer marks the run `running` again
        self._marking = False  # `wait` is marking the step and the run waiting: the answer is recorded after
        self._closed = asyncio.ensure_future(self._close_once_answered())

    @property
    def answered(self) -> bool:
        """Whether a person (or the API on their behalf) answered it."""
        return self._human.gate_answered(self.gate.gate_id)

    async def wait(self) -> GateAnswer:
        """Return the gate's answer, waiting for it (a long wait, the run `waiting`) if it has not come yet."""
        if not self.answered:
            self._waits, self._marking = True, True
            try:
                await self._human.record_gate(RECORD_GATE_OPENED, self._human.opened_input(self.gate), str)
            finally:
                self._marking = False
            await self._human.run.long_waits.enter()
        return await self._closed

    async def _close_once_answered(self) -> GateAnswer:
        await workflow.wait_condition(lambda: self.answered and not self._marking)
        return await self._human.close_gate(self.gate, self._step_id, waits=self._waits)
