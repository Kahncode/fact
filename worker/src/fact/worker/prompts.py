"""Render a project's prompt template, `.fact/prompts/<name>.md`, for one task."""

import json
import re
from pathlib import Path
from string import Template
from typing import Any

from fact.core.types import Task
from fact.sdk.api_snapshot import dump, live_snapshot

PROMPTS_DIR = ".fact/prompts"
# `$sdk_api`: fact's SDK API snapshot (`sdk/api-snapshot.json`, every public `fact.sdk` name with its signature and
# the `project.yaml` and schedule schemas), filled only in a prompt that names it, such as the factory's `.fact/` repair
SDK_API = "sdk_api"
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


class PromptError(ValueError):
    """The prompt is missing, its name is unsafe, it uses an unknown `$placeholder`, or its schema is invalid."""


# Every agent step ends with this JSON object; `.fact/prompts/<name>.schema.json` may add properties to it.
BASE_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "status": {
            "type": "string",
            "enum": ["done", "blocked"],
            "description": (
                "done: the work is finished and committed. blocked: you could not finish it. Answer only once every"
                " background command and subagent you started has finished and you have read its result: this answer"
                " ends the session."
            ),
        },
        "summary": {"type": "string", "description": "A few lines of markdown: what you did and why."},
        "blocker": {
            "type": "string",
            "description": (
                "When blocked: what stopped you and what would unblock it, self-contained. Without a `question`, fact"
                " asks a person this as it stands."
            ),
        },
        "question": {
            "type": "string",
            "description": (
                "When blocked because you need information or a decision only a person can give: the question to ask"
                " them on the task, self-contained. fact asks it and resumes you with the answer. Leave out otherwise."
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


def prompt_path(repo_root: Path, name: str) -> Path:
    return repo_root / prompt_file(name)


def variables(task: Task, context: str, workspace: str, stage_id: str = "", handoff: str = "") -> dict[str, str]:
    """
    Return the prompt's placeholders.

    Of the tracker, only the task's own text and its labels (`$task_labels`, a hint the agent weighs against the text)
    go in: never its comments (untrusted input), parent or dependencies.
    """
    criteria = "\n".join(f"- {c}" for c in task.acceptance_criteria)
    labels = "\n".join(f"- {label}" for label in task.labels)
    return {
        "task_id": task.id,
        "task_title": task.title,
        "task_body": task.body,
        "acceptance_criteria": criteria or "(none listed)",
        "task_labels": labels or "(none)",
        "context": context,
        "workspace": workspace,
        "stage_id": stage_id,
        "handoff": handoff,
    }


def sdk_api_text() -> str:
    """Return the SDK API snapshot of the fact version this worker runs, as `sdk/api-snapshot.json` holds it."""
    return dump(live_snapshot())


def render(template: str, values: dict[str, str]) -> str:
    """`string.Template` substitution; `$$` is a literal `$`, an unknown `$name` raises `PromptError`."""
    try:
        return Template(template).substitute(values)
    except KeyError as exc:
        msg = f"unknown placeholder ${exc.args[0]}; known: {', '.join(sorted(values))}"
        raise PromptError(msg) from exc
    except ValueError as exc:  # a lone `$` not followed by a name
        msg = f"invalid placeholder: {exc}; write $$ for a literal $"
        raise PromptError(msg) from exc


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
    return render_template(template, task, context, workspace, stage_id, handoff)


def render_template(  # noqa: PLR0913, PLR0917
    template: str, task: Task, context: str, workspace: str, stage_id: str = "", handoff: str = ""
) -> str:
    return render(template, variables(task, context, workspace, stage_id, handoff))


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
