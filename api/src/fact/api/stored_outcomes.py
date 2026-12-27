"""Outcomes older rows hold that fact no longer has, read as what fact would record today."""

from typing import Annotated

from fact.core.enums import StepOutcome
from pydantic import BeforeValidator

# 26 Nov to 2 Dec 2026: a step the account's usage limit refused, which ends `failed_error` since
_RETIRED_STEP_OUTCOMES = {"rate_limited": StepOutcome.FAILED_ERROR}


def _current_step_outcome(stored: str | None) -> str | None:
    return stored if stored is None else _RETIRED_STEP_OUTCOMES.get(stored, stored)


# for answers alone: a request keeps `StepOutcome`, which refuses a retired value
StoredStepOutcome = Annotated[StepOutcome, BeforeValidator(_current_step_outcome)]
