"""The classifier side of the `Standard` test fakes: whether the machine holds its key, and what its script answers."""

from dataclasses import dataclass
from typing import Any

from fact.core.activity_contract import HAS_SECRET, SCRIPT_STEP
from fact.core.enums import StepOutcome
from fact.core.step_inputs import HasSecretInput, ScriptStepInput
from fact.core.types import StepResult
from temporalio import activity

RATED_HIGH = {  # disagrees with the session's `LOW_RISK` on every question
    "model": "acme/decider",
    "risk": "high",
    "risk_confidence": 0.9,
    "door": "one_way",
    "door_confidence": 0.8,
    "security_concern": True,
    "security_confidence": 0.7,
}


def scripted(result: dict[str, Any]) -> StepResult:
    """Return a passed `Script` step whose script wrote `result`."""
    return StepResult(outcome=StepOutcome.PASSED, outputs={"result": result})


@dataclass
class FakeClassifierSteps:
    """`classifier` is how `ship`'s classifier script ends; None: the machine lacks its key."""

    classifier: StepResult | Exception | None = None

    @activity.defn(name=HAS_SECRET)
    async def has_secret(self, spec: HasSecretInput) -> bool:
        self._call(HAS_SECRET, spec)
        return self.classifier is not None

    @activity.defn(name=SCRIPT_STEP)
    async def script_step(self, spec: ScriptStepInput) -> StepResult:
        self._call(SCRIPT_STEP, spec)
        if self.classifier is None:
            msg = "the script started without its key"
            raise AssertionError(msg)
        if isinstance(self.classifier, Exception):
            raise self.classifier
        return self.classifier
