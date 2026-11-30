"""
What a step attempt received, kept beside its log as artifacts of the step for the UI's Inputs tab.

An agent step stores the prompt it sent (`prompt.md`: the rendered template, or the text a resumed session was woken
with), a Script step its input (`input.json`, the `FACT_INPUT` it read). Best effort, like every upload: a failed one
leaves the step without inputs, never fails it.
"""

import asyncio
import json
from typing import Any

from fact.worker.reporting import StepContext

PROMPT_NAME = "prompt.md"
INPUT_NAME = "input.json"


async def attach_text(step: StepContext, name: str, text: str) -> str:
    """Write `text` next to the step's log and upload it as the step's artifact `name`; return its key."""
    path = step.log_path.with_name(name)
    await asyncio.to_thread(path.write_text, text, encoding="utf-8", newline="\n")
    return await step.attach(name, path)


async def attach_prompt(step: StepContext, prompt: str) -> str:
    return await attach_text(step, PROMPT_NAME, prompt)


async def attach_input(step: StepContext, data: Any) -> str:  # noqa: ANN401 (the step's JSON input, as sent)
    return await attach_text(step, INPUT_NAME, json.dumps(data, indent=2, ensure_ascii=False))
