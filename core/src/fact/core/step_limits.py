"""
A step that reached its limit: its time limit, or an agent session's turn limit (`docs/spec/observability.md`, Monitors).

The worker stops the step at its limit itself and says so in the step's outputs (`LIMIT_OUTPUT`): the workflow resumes
the session or not as it says (`fact.sdk.session_limits`), and the run graph shows its `note` on the stage's node.
"""

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict

LIMIT_OUTPUT = "limit"  # a step's output, a `LimitReached`, when a limit stopped it
SECONDS_PER_MINUTE = 60


class LimitReached(BaseModel):
    model_config = ConfigDict(frozen=True)

    value: str  # the limit, such as "60 min" or "300 turns"
    resumes: bool = False  # the step resumes its agent session past it; False: the step ended there
    note: str  # what the stage's node says: that it resumed, or why it did not


def minutes(seconds: float) -> str:
    """Return a time limit as people read it: "60 min"."""
    return f"{seconds / SECONDS_PER_MINUTE:g} min"


def limit_of(outputs: Mapping[str, Any]) -> LimitReached | None:
    """Return the limit that stopped the step these outputs are of, or None."""
    found = outputs.get(LIMIT_OUTPUT)
    return LimitReached.model_validate(found) if isinstance(found, dict) else None
