"""The interactive step's helpers: a turn's schema, an Apply's text, the `proposal` output, edit and commit refusals."""

from typing import Any

from fact.core.enums import OutputType
from fact.core.proposal import ApplyResult, Proposal, subject_refusal
from fact.core.types import RunOutput
from pydantic import BaseModel, ValidationError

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


PROPOSAL_KEY = "proposal"  # a planning session's run output: its current proposal


def proposal_output(output: BaseModel) -> RunOutput:
    """Return a planning session's current proposal as the run's `proposal` output."""
    return RunOutput(output_type=OutputType.PROPOSAL, key=PROPOSAL_KEY, data=output.model_dump(mode="json"))


def commit_refusal(output: BaseModel | None, *, plan_complete: bool, task_key: str) -> str | None:
    """Say why Commit plan cannot run now: no output, a plan its agent did not call complete, a subject left an idea."""
    if output is None:
        return "there is no proposal to commit yet"
    if not plan_complete:
        return "the planner has not said the plan is complete: ask it to finish the plan first"
    if isinstance(output, Proposal):
        return subject_refusal(output, task_key)
    return None


def edit_refusal(model: type[BaseModel] | None, step_id: str, output: dict[str, Any] | None) -> str | None:
    """Say why an edit cannot replace the step's output: no output model, none given, or one that does not match."""
    if model is None:
        return f"{step_id} has no output to edit"
    if output is None:
        return "the edit holds no output"
    try:
        model.model_validate(output)
    except ValidationError as exc:
        return f"the edited output does not match {model.__name__}: {exc}"
    return None
