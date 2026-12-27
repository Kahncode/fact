"""Render a project's prompt template, `.fact/prompts/<name>.md`, for one task."""

import json
import re
from pathlib import Path
from string import Template
from typing import Any

from fact.core.chat_questions import OPTIONS_MAX, ChatQuestionOption
from fact.core.enums import HumanNeed
from fact.core.shared_prompts import shared_file, shared_placeholders
from fact.core.types import Task
from fact.sdk.api_snapshot import dump, live_snapshot

PROMPTS_DIR = ".fact/prompts"
# `$sdk_api`: fact's SDK API snapshot (`sdk/api-snapshot.json`, every public `fact.sdk` name with its signature and
# the `project.yaml` and schedule schemas), filled only in a prompt that names it, such as the factory's `.fact/` repair
SDK_API = "sdk_api"
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


class PromptError(ValueError):
    """The prompt is missing, its name is unsafe, it uses an unknown `$placeholder`, or its schema is invalid."""


# Every agent step ends with this JSON object; `.fact/prompts/<name>.schema.json` may add properties to it. A
# `nothing_to_do` answer without a `reason` fails its step (`fact.worker.activities.agent_outcome`): JSON Schema's
# `if`/`then` would say it, but not every harness's model takes it (Codex's strict mode).
BASE_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "status": {
            "type": "string",
            "enum": ["done", "nothing_to_do", "blocked"],
            "description": (
                "done: the work is finished and committed. nothing_to_do: nothing in the repositories needs changing"
                " (the work is already there); say why in `reason`. blocked: you could not finish it. Answer only once"
                " every background command and subagent you started has finished and you have read its result: this"
                " answer ends the session."
            ),
        },
        "summary": {"type": "string", "description": "A few lines of markdown: what you did and why."},
        "reason": {
            "type": "string",
            "description": (
                "Required with nothing_to_do: why nothing in the repositories needs changing and what you checked to"
                " know it, written for the comment that closes the task. Leave out otherwise."
            ),
        },
        "blocker": {
            "type": "string",
            "description": (
                "When blocked: what stopped you and what would unblock it, self-contained. Without a `human_need`,"
                " fact asks a person this as it stands."
            ),
        },
        "human_need": {
            "type": "string",
            "enum": [HumanNeed.ACTION.value, HumanNeed.INSTRUCTION.value],
            "description": (
                "When blocked on a person: action when only a person can do the work (accounts, secrets, their own"
                " machine), with the steps in `action`; instruction when you need a decision or information, with the"
                " `question`. fact asks it on the task and resumes you once the person answered."
            ),
        },
        "action": {
            "type": "string",
            "description": (
                "With human_need action: the steps the person must take, self-contained, as you would write them on"
                " the issue. Once they answer Done (with optional instructions), you are resumed to check what you can"
                " and carry on. Leave out otherwise."
            ),
        },
        "question": {
            "type": "string",
            "description": (
                "With human_need instruction: the information or decision you need from a person, asked"
                " self-contained, as on the issue. fact asks it on the task and resumes you with the answer. Leave out"
                " otherwise."
            ),
        },
        "options": {
            "type": "array",
            "items": ChatQuestionOption.model_json_schema(),
            "maxItems": OPTIONS_MAX,
            "description": (
                "With human_need instruction, when the choice is between a few known answers: 2 to 4 options, each"
                " with its own label, at most one recommended. One click or its number answers `question` with it. Leave"
                " out for an open question."
            ),
        },
        "retryable": {
            "type": "boolean",
            "description": (
                "When blocked: true only if the cause was temporary and outside your control (network, rate limit, a"
                " flaky service) and a later attempt with nothing changed by a person would likely succeed."
            ),
        },
    },
    "required": ["status", "summary"],
}


def prompt_file(name: str) -> str:
    """Return the prompt's path in its repository, `.fact/prompts/<name>.md` (posix); `PromptError` if unsafe."""
    if not _NAME.fullmatch(name):
        msg = f"prompt name {name!r} must be letters, digits, '-' or '_'"
        raise PromptError(msg)
    return f"{PROMPTS_DIR}/{name}.md"


def schema_file(name: str) -> str:
    """Return the path of the prompt's own output schema, `.fact/prompts/<name>.schema.json` (posix)."""
    return prompt_file(name).removesuffix(".md") + ".schema.json"


def shared_path(placeholder: str) -> str:
    """Return the path of the shared text `$shared_<name>` names, `.fact/prompts/shared/<name>.md` (posix)."""
    return f"{PROMPTS_DIR}/{shared_file(placeholder)}"


def missing_shared(placeholder: str, where: object) -> PromptError:
    return PromptError(f"${placeholder} names a shared text not found at {shared_path(placeholder)} in {where}")


def prompt_path(repo_root: Path, name: str) -> Path:
    return repo_root / prompt_file(name)


# The task's own placeholders before the task block replaced them: a prompt still naming one is told what to change.
TASK_PLACEHOLDERS = frozenset({"task_id", "task_title", "task_body", "acceptance_criteria", "task_labels", "handoff"})


def task_block(task: Task, handoff: str = "") -> str:
    """
    Return the task block every agent session's first prompt starts with, ahead of the step's own prompt.

    The task's key and title, its labels (a hint the agent weighs against the text), its body, its acceptance criteria
    and, after a stopped run of the task, its handoff note. Of the tracker, only the task's own text and its labels go
    in: never its comments (untrusted input), parent or dependencies.
    """
    labels = "\n".join(f"- {label}" for label in task.labels) or "(none)"
    criteria = "\n".join(f"- {c}" for c in task.acceptance_criteria) or "(none listed)"
    parts = [
        f"# Task {task.key}: {task.title}",
        f"## Labels\n\n{labels}",
        f"## Description\n\n{task.body.strip() or '(no description)'}",
        f"## Acceptance criteria\n\n{criteria}",
    ]
    if handoff.strip():
        parts.append(handoff.strip())
    return "\n\n".join(parts) + "\n\n---\n\n"


def variables(context: str, workspace: str, stage_id: str = "") -> dict[str, str]:
    """Return the step's own placeholders; the task itself is the task block above the prompt (`task_block`)."""
    return {"context": context, "workspace": workspace, "stage_id": stage_id}


def sdk_api_text() -> str:
    """Return the SDK API snapshot of the fact version this worker runs, as `sdk/api-snapshot.json` holds it."""
    return dump(live_snapshot())


def render(template: str, values: dict[str, str]) -> str:
    """`string.Template` substitution; `$$` is a literal `$`, an unknown `$name` raises `PromptError`."""
    try:
        return Template(template).substitute(values)
    except KeyError as exc:
        name = exc.args[0]
        if name in TASK_PLACEHOLDERS:
            msg = (
                f"placeholder ${name} was removed: fact puts the task (key, title, labels, body, acceptance criteria"
                " and handoff note) above every prompt; delete it and refer to the task above"
            )
        else:
            msg = f"unknown placeholder ${name}; known: {', '.join(sorted(values))}"
        raise PromptError(msg) from exc
    except ValueError as exc:  # a lone `$` not followed by a name
        msg = f"invalid placeholder: {exc}; write $$ for a literal $"
        raise PromptError(msg) from exc


def first_prompt(template: str, values: dict[str, str], task: Task, handoff: str = "") -> str:
    """Render a new session's first prompt: the task block, then the step's template rendered with `values`."""
    return task_block(task, handoff) + render(template, values)


def render_prompt(  # noqa: PLR0913, PLR0917
    repo_root: Path, name: str, task: Task, context: str, workspace: str, stage_id: str = "", handoff: str = ""
) -> str:
    """Render `.fact/prompts/<name>.md` of a repository on this machine (`render_template` for the text itself)."""
    path = prompt_path(repo_root, name)
    try:
        template = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        msg = f"prompt {name!r} not found at {path}"
        raise PromptError(msg) from exc
    except (OSError, UnicodeDecodeError) as exc:
        msg = f"cannot read prompt {name!r} at {path}: {exc}"
        raise PromptError(msg) from exc
    texts: dict[str, str] = {}
    for placeholder in shared_placeholders(template):
        shared = repo_root / shared_path(placeholder)
        if not shared.is_file():
            raise missing_shared(placeholder, repo_root)
        texts[placeholder] = shared.read_text(encoding="utf-8").strip()
    return first_prompt(template, {**variables(context, workspace, stage_id), **texts}, task, handoff)


def render_template(  # noqa: PLR0913, PLR0917
    template: str, task: Task, context: str, workspace: str, stage_id: str = "", handoff: str = ""
) -> str:
    """Render a new session's first prompt from a template's text (`first_prompt`)."""
    return first_prompt(template, variables(context, workspace, stage_id), task, handoff)


def output_schema(repo_root: Path, name: str) -> dict[str, Any]:
    """`merge_schema` of the prompt's `.schema.json` in a repository on this machine."""
    path = repo_root / schema_file(name)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return BASE_OUTPUT_SCHEMA
    except OSError as exc:
        msg = f"cannot read output schema {path}: {exc}"
        raise PromptError(msg) from exc
    return merge_schema(text, str(path))


def merge_schema(text: str | None, source: str) -> dict[str, Any]:
    """
    Return the JSON Schema the step's final answer must match: `BASE_OUTPUT_SCHEMA` plus the prompt's own schema.

    `text` is `.fact/prompts/<name>.schema.json` (`source` names it in errors), None when there is none: an object
    with `properties` and optionally `required`, added to the base, which keeps its own fields.
    """
    if text is None:
        return BASE_OUTPUT_SCHEMA
    try:
        extra = json.loads(text)
    except ValueError as exc:
        msg = f"cannot read output schema {source}: {exc}"
        raise PromptError(msg) from exc
    return extend_schema(BASE_OUTPUT_SCHEMA, extra, source)


def extend_schema(schema: dict[str, Any], extra: object, source: str) -> dict[str, Any]:
    """
    Add `extra`'s `properties`, `required` and `$defs` to `schema`, whose own properties win; `PromptError` if invalid.
    """
    props = extra.get("properties") if isinstance(extra, dict) else None
    required = extra.get("required", []) if isinstance(extra, dict) else None
    defs = extra.get("$defs", {}) if isinstance(extra, dict) else None
    if not isinstance(props, dict) or not isinstance(required, list) or not isinstance(defs, dict):
        msg = f"{source} must be an object with a `properties` object and an optional `required` list"
        raise PromptError(msg)
    base_required = schema["required"]
    merged = {
        **schema,
        "properties": {**props, **schema["properties"]},
        "required": base_required + [r for r in required if r not in base_required],
    }
    if defs:
        merged["$defs"] = {**schema.get("$defs", {}), **defs}
    return merged


RESUME_TEMPLATE = """Your previous session on this task stopped before it finished: $context

The workspace is as you left it. Check its state first (`git status` and `git log` in each repository you touched),
then continue the task from where you stopped. End with the structured answer, as before."""


def render_resume(reason: str) -> str:
    """Render the prompt that resumes an agent session, saying why it stopped."""
    return Template(RESUME_TEMPLATE).substitute(context=reason)
