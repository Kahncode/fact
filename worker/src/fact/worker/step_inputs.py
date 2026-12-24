"""
What a step attempt received, recorded at its start on the step's row (`steps.inputs`) for the UI's Inputs tab.

The row holds structured data, one source of truth per field: an agent step's context values, whole (never cut: they
are what the step was given), harness, model, prompt and resume flag, with its rendered prompt (the template filled
in, or the text a resumed session was woken with) kept as the artifact `prompt.md`, named by `prompt_artifact`; a
Script step's `FACT_INPUT` data, argv and `env` (a secret by its name), the data moved to the artifact `input.json` (`input_artifact`) only when
over `INPUT_MAX_BYTES`. A value fact cut before the agent got it (`fact.core.payload_text.cut_text`, such as a fix session's
failure context over 32 KB) carries the cut's notice, and the step records a warning for it in its log and in
`warnings`. Best effort, like every report: a failed one leaves the step without inputs, never fails it.

An agent step also records, in a field of its own (`steps.instructions`), each instruction a person gave that its
session got in its context (`AgentStepInput.instructions`): never read back from the prompt. Those delivered while it
ran are added by the workflow once it ended (`record_step_instructions`). A step that got none records none.
"""

import asyncio
import json
from typing import Any

from fact.core.builtin_workflows import BUILTIN_DIR
from fact.core.payload_text import CUT_MARKER
from fact.core.step_inputs import AgentStepInput, ScriptStepInput
from fact.worker.prompts import prompt_file
from fact.worker.reporting import StepContext

PROMPT_NAME = "prompt.md"
# `prompt.md` of a session given instructions: they come first, then its prompt (the person's message)
INSTRUCTIONS_HEADING = "# Instructions, in the agent's system prompt"
PROMPT_HEADING = "# Prompt"
INPUT_NAME = "input.json"
INPUT_MAX_BYTES = 64 * 1024  # a Script input over this goes to an artifact instead of the row


async def attach_text(step: StepContext, name: str, text: str) -> str:
    """Write `text` next to the step's log and upload it as the step's artifact `name`; return its key."""
    path = step.log_path.with_name(name)
    await asyncio.to_thread(path.write_text, text, encoding="utf-8", newline="\n")
    return await step.attach(name, path)


def cut_warnings(values: dict[str, str]) -> list[str]:
    """One warning per value fact cut before the agent got it (`fact.core.payload_text.cut_text`'s notice)."""
    return [
        f"`{name}` was cut before the agent got it: " + value[value.index(CUT_MARKER) :].split("]", 1)[0] + "]"
        for name, value in values.items()
        if CUT_MARKER in value
    ]


async def record_agent(
    step: StepContext, spec: AgentStepInput, values: dict[str, str], prompt: str, instructions: str | None = None
) -> None:
    """
    Store the rendered prompt as `prompt.md` and record the agent step's inputs on its row.

    A session given instructions (in its system prompt) has them in `prompt.md` too, whole, before its prompt.
    """
    shown = (
        prompt if instructions is None else f"{INSTRUCTIONS_HEADING}\n\n{instructions}\n\n{PROMPT_HEADING}\n\n{prompt}"
    )
    key = await attach_text(step, PROMPT_NAME, shown)
    template = prompt_file(spec.prompt_name)
    inputs: dict[str, Any] = {
        "harness": spec.harness.name,
        "model": spec.harness.model,
        "prompt": spec.prompt_name,
        "template": f"{BUILTIN_DIR}/{template}" if spec.factory_prompts else template,
        "context": values,
        "prompt_artifact": key,
    }
    if spec.resume_session_id:
        inputs["resume_session_id"] = spec.resume_session_id
    if warnings := cut_warnings(values):
        inputs["warnings"] = warnings
        for warning in warnings:
            step.log(f"warning: {warning}")
    instructions = [each.model_dump(mode="json") for each in spec.instructions]
    await step.record_inputs(inputs, instructions)


async def record_script(step: StepContext, spec: ScriptStepInput) -> None:
    """Record a Script step's argv and input on its row; an input over `INPUT_MAX_BYTES` goes to `input.json`."""
    text = json.dumps(spec.input, indent=2, ensure_ascii=False)
    inputs: dict[str, Any] = {"argv": spec.argv, "repo": spec.repo}
    if spec.env:
        inputs["env"] = spec.model_dump(mode="json", include={"env"})["env"]  # names: the worker fills no value here
    if len(text.encode("utf-8")) > INPUT_MAX_BYTES:
        inputs["input_artifact"] = await attach_text(step, INPUT_NAME, text)
    else:
        inputs["input"] = spec.input
    await step.record_inputs(inputs)
