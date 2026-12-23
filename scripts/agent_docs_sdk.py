"""
The SDK reference page of the docs for agents (`scripts/agent_docs.py`): `fact.sdk` as a project's workflows see it.

Every public name (`fact.sdk.__all__`) with its signature as the SDK snapshot writes it (`fact.sdk.api_snapshot`),
its docstring, and a class's public members with the first paragraph of theirs (a pydantic model's own members only,
never `BaseModel`'s); then the JSON schemas of `.fact/project.yaml` and of a scheduled task with their descriptions,
the step protocol of `Script` steps and the sandbox contract.
"""

import inspect
import json
from typing import Any

import fact.sdk
from fact.core import sandbox_contract, step_protocol
from fact.core.project_config import ProjectConfig
from fact.core.schedule_config import ScheduleConfig
from fact.sdk.api_snapshot import sdk_api
from pydantic import BaseModel

_BASE_MODEL = frozenset(dir(BaseModel))

INTRO = """\
# The SDK reference

Every public name of `fact.sdk` at fact {version}: the only names a workflow, a hook or a scorer may import from fact
(`from fact.sdk import Agent, Workflow, workflow`). A signature is the one fact's SDK snapshot records; a class lists
its public members. The schemas of `.fact/project.yaml` and of a scheduled task follow the names.
"""


def _doc(obj: object) -> str:
    return inspect.getdoc(obj) or ""


def _first_paragraph(obj: object) -> str:
    return _doc(obj).split("\n\n", 1)[0].replace("\n", " ")


def _members(cls: type, members: dict[str, str]) -> list[str]:
    """One line per public member: its name, its signature or type, the first paragraph of its docstring."""
    lines: list[str] = []
    for name, signature in members.items():
        if issubclass(cls, BaseModel) and name in _BASE_MODEL:
            continue
        summary = _first_paragraph(getattr(cls, name, None)) if callable(getattr(cls, name, None)) else ""
        lines.append(f"- `{name}`: `{signature}`" + (f". {summary}" if summary else ""))
    return lines


def _entry(name: str, described: dict[str, Any]) -> str:
    obj = getattr(fact.sdk, name)
    parts = [f"## `{name}`"]
    entry_type = described["entry_type"]
    if entry_type == "enum":
        parts.append("An enum: " + ", ".join(f"`{key}` (`{value!r}`)" for key, value in described["values"].items()))
    else:
        keyword = "class" if entry_type == "class" else "def"
        parts.append(f"```python\n{keyword} {name}{described['signature']}\n```")
    if doc := _doc(obj):
        parts.append(doc)
    if entry_type == "class" and (lines := _members(obj, described["members"])):
        parts.append("Members:\n\n" + "\n".join(lines))
    return "\n\n".join(parts)


def _schema(title: str, text: str, schema: object) -> str:
    return f"## {title}\n\n{text}\n\n```json\n{json.dumps(schema, indent=2, sort_keys=True)}\n```"


def render(version: str) -> str:
    """Return the SDK reference page of fact `version`, the one this checkout runs."""
    described = sdk_api()
    parts = [INTRO.format(version=version).rstrip()]
    parts += [_entry(name, described[name]) for name in described]
    parts += [
        _schema(
            "`.fact/project.yaml`",
            "The JSON schema `project.yaml` is read against; a key it does not name is refused.",
            ProjectConfig.model_json_schema(),
        ),
        _schema(
            "`.fact/schedules/<name>.yaml`",
            "The JSON schema of a scheduled task: a 5-field cron, a workflow and exactly one of `prompt` and `body`.",
            ScheduleConfig.model_json_schema(),
        ),
        _schema(
            "The step protocol of `Script` steps",
            "What a `Script` step's command is given and may return: its input file and result file, by environment.",
            step_protocol.contract(),
        ),
        _schema(
            "The sandbox contract",
            "The build arguments a sandbox's `Dockerfile` gets, and what its image must have.",
            sandbox_contract.contract(),
        ),
    ]
    return "\n\n".join(parts) + "\n"
