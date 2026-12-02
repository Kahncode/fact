"""What an interactive turn's answer adds to its prompt's schema, and how an Apply is said in the conversation."""

from typing import Any

from fact.core.proposal import ApplyResult
from pydantic import BaseModel

REPLY_PROPERTY = {
    "type": "string",
    "description": "Your reply to the person, in markdown: what you found, did or propose, and your questions.",
}
OUTPUT_DESCRIPTION = "The current structured output, whole, when you have one; leave it out to keep the last one."


def turn_schema(output: type[BaseModel] | None) -> dict[str, Any]:
    """Return what a turn's answer adds to the prompt's schema: `reply`, and `output` as the step's model."""
    properties: dict[str, Any] = {"reply": REPLY_PROPERTY}
    extra: dict[str, Any] = {"properties": properties, "required": ["reply"]}
    if output is not None:
        schema = output.model_json_schema()
        if defs := schema.pop("$defs", None):
            extra["$defs"] = defs
        properties["output"] = {**schema, "description": OUTPUT_DESCRIPTION}
    return extra


def applied_text(result: object) -> str:
    """Say what an Apply did, for the conversation: its text, its model as JSON, or that it is done."""
    if result is None:
        return "Applied."
    if isinstance(result, BaseModel):
        return result.model_dump_json(indent=2)
    return str(result)


def applied_problem(result: object) -> str | None:
    """Say what an Apply did not write, for the conversation: a proposal's dropped labels; None when nothing."""
    return result.dropped_text() if isinstance(result, ApplyResult) else None
