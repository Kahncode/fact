"""
The names of the docs for agents' SDK page (`scripts/agent_docs.py`): `fact.sdk` as a project's workflows see it.

Every public name (`fact.sdk.__all__`) with its signature as the SDK snapshot writes it (`fact.sdk.api_snapshot`),
its docstring, and a class's public members with the first paragraph of theirs (a pydantic model's own members only,
never `BaseModel`'s).
"""

import inspect
import json
from typing import Any

import fact.sdk
from fact.sdk.api_snapshot import sdk_api
from pydantic import BaseModel

_BASE_MODEL = frozenset(dir(BaseModel))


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


def json_block(value: object) -> str:
    """Return a schema or a contract as a fenced JSON block."""
    return f"```json\n{json.dumps(value, indent=2, sort_keys=True)}\n```"


def names() -> str:
    """Return every public name of the `fact.sdk` this checkout runs, one section each."""
    return "\n\n".join(_entry(name, described) for name, described in sdk_api().items())
