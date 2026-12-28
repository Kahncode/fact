"""The machines a run is on, for tests of a harness chosen from what its machine has (`can_use_harness`)."""

from fact.core.activity_contract import AGENT_STEP, CAN_USE_HARNESS
from fact.core.step_inputs import CanUseHarnessInput
from standard_fakes import FakeActivities
from temporalio import activity

CLAUDE, CODEX_ALONE, BOTH = {"claude-code"}, {"codex"}, {"claude-code", "codex"}


class Machines:
    """`can_use_harness` of a machine that can use the harnesses `usable`; from the run's second session on, `then`."""

    def __init__(self, usable: set[str], then: set[str] | None = None, fakes: FakeActivities | None = None) -> None:
        self.usable, self._then, self._fakes = usable, then, fakes

    @activity.defn(name=CAN_USE_HARNESS)
    async def can_use_harness(self, spec: CanUseHarnessInput) -> bool:
        if self._then is not None and self._fakes is not None and self._fakes.of(AGENT_STEP):
            return spec.harness.name in self._then
        return spec.harness.name in self.usable
