"""
fact's Pi extension: the tool a session gives its structured answer with, after Pi's `structured-output` example.

Pi has no flag for an answer schema, so the harness writes this extension into the session's folder and loads it with
`-e` (every other extension off, `-ne`). It registers `submit_answer`, whose parameters are the step's JSON Schema: Pi
validates a call's arguments against it and the model sees what is wrong, so only a matching answer gets through.
The call returns `terminate: true`, so the session ends on it without another model call; the harness reads the
answer from the call's `tool_execution_end` (its `details`).
"""

import json
from typing import Any

from fact.core.version import VERSION

SUBMIT_TOOL = "submit_answer"
EXTENSION_FILE = "fact-answer.ts"
ANY_OBJECT: dict[str, Any] = {"type": "object", "additionalProperties": True}  # a request without a schema
DESCRIPTION = (
    "Give your final answer and end the session. Call it once, as your last action, when the work is finished or you "
    "cannot go on; its parameters are the answer the task asks for."
)
GUIDELINES = (
    f"End every session by calling {SUBMIT_TOOL} with your final answer; a reply in plain text is not an answer.",
    f"Call {SUBMIT_TOOL} alone, after every other tool call has finished, and write nothing after it.",
)
RECORDED = "Answer recorded. The session ends here."

_TEMPLATE = """\
// fact's answer tool for one Pi session, written by `fact-harness pi` (fact {version}); do not edit.
const SCHEMA = {schema};

export default function (pi: any) {{
  pi.registerTool({{
    name: {name},
    label: "Submit answer",
    description: {description},
    promptSnippet: "Give the final structured answer and end the session",
    promptGuidelines: {guidelines},
    parameters: SCHEMA,
    async execute(_toolCallId: string, params: unknown) {{
      return {{ content: [{{ type: "text", text: {recorded} }}], details: params, terminate: true }};
    }},
  }});
}}
"""


def render(schema: dict[str, Any] | None) -> str:
    """Return the extension's TypeScript source for an answer matching `schema` (any object when None)."""
    return _TEMPLATE.format(
        version=VERSION,
        schema=json.dumps(schema if schema is not None else ANY_OBJECT, indent=2),
        name=json.dumps(SUBMIT_TOOL),
        description=json.dumps(DESCRIPTION),
        guidelines=json.dumps(list(GUIDELINES)),
        recorded=json.dumps(RECORDED),
    )
