"""
What a step attempt received, recorded at its start on the step's row (`steps.inputs`) for the UI's Inputs tab.

The row holds small structured data, one source of truth per field: an agent step's context values (each clipped to
`VALUE_MAX_CHARS`, the clipped ones named in `truncated`), harness, model, prompt and resume flag, with its rendered
prompt (the template filled in, or the text a resumed session was woken with) kept as the artifact `prompt.md`, named
by `prompt_artifact`; a Script step's `FACT_INPUT` data and argv, the data moved to the artifact `input.json`
(`input_artifact`) only when over `INPUT_MAX_BYTES`. Best effort, like every report: a failed one leaves the step
without inputs, never fails it.
"""

import asyncio
import json
from typing import Any

from fact.core.activity_contract import AgentStepInput, ScriptStepInput
from fact.core.types import Route
from fact.worker.prompts import prompt_file
from fact.worker.reporting import StepContext

PROMPT_NAME = "prompt.md"
INPUT_NAME = "input.json"
VALUE_MAX_CHARS = 2000  # a context value longer than this is clipped on the row; the prompt artifact has it whole
INPUT_MAX_BYTES = 64 * 1024  # a Script input over this goes to an artifact instead of the row


async def attach_text(step: StepContext, name: str, text: str) -> str:
    """Write `text` next to the step's log and upload it as the step's artifact `name`; return its key."""
    path = step.log_path.with_name(name)
    await asyncio.to_thread(path.write_text, text, encoding="utf-8", newline="\n")
    return await step.attach(name, path)


def clip(values: dict[str, str]) -> dict[str, Any]:
    """`values` with each string over `VALUE_MAX_CHARS` cut to it, and `truncated` naming those cut."""
    cut = sorted(k for k, v in values.items() if len(v) > VALUE_MAX_CHARS)
    clipped: dict[str, Any] = {k: v[:VALUE_MAX_CHARS] for k, v in values.items()}
    return {"values": clipped, "truncated": cut} if cut else {"values": clipped}


async def record_agent(
    step: StepContext, spec: AgentStepInput, route: Route, values: dict[str, str], prompt: str
) -> None:
    """Store the rendered prompt as `prompt.md` and record the agent step's inputs on its row."""
    key = await attach_text(step, PROMPT_NAME, prompt)
    context = clip(values)
    inputs: dict[str, Any] = {
        "harness": route.harness,
        "model": route.model,
        "prompt": spec.prompt_name,
        "template": prompt_file(spec.prompt_name),
        "context": context["values"],
        "prompt_artifact": key,
    }
    if "truncated" in context:
        inputs["truncated"] = context["truncated"]
    if spec.resume_session_id:
        inputs["resume_session_id"] = spec.resume_session_id
    await step.record_inputs(inputs)


async def record_script(step: StepContext, spec: ScriptStepInput) -> None:
    """Record a Script step's argv and input on its row; an input over `INPUT_MAX_BYTES` goes to `input.json`."""
    text = json.dumps(spec.input, indent=2, ensure_ascii=False)
    inputs: dict[str, Any] = {"argv": spec.argv, "repo": spec.repo}
    if len(text.encode("utf-8")) > INPUT_MAX_BYTES:
        inputs["input_artifact"] = await attach_text(step, INPUT_NAME, text)
    else:
        inputs["input"] = spec.input
    await step.record_inputs(inputs)
