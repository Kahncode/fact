"""
The step's answer schema as Codex's `--output-schema` needs it, and Codex's answer back as the step's.

Codex sends the schema to the model in strict mode, which takes an object only when it lists every property as
required and allows no others. So every object's properties become required, the ones that were optional also
accept null, and no others are allowed; in the answer a null that stands for an optional property left out is
dropped again. The runner validates the answer against the step's own schema.
"""

import json
from typing import Any

_NULL = {"type": "null"}


def strict_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Return `schema` in strict form: every property required, optional ones nullable, no other properties."""
    return _strict(schema)


def _strict(node: Any) -> Any:  # noqa: ANN401 - any JSON Schema node
    if isinstance(node, list):
        return [_strict(n) for n in node]
    if not isinstance(node, dict):
        return node
    out = {k: _strict(v) for k, v in node.items() if k != "properties"}
    props = node.get("properties")
    if isinstance(props, dict):
        required = set(node.get("required") or [])
        out["properties"] = {
            name: _strict(sub) if name in required else {"anyOf": [_strict(sub), _NULL]} for name, sub in props.items()
        }
        out["required"] = list(props)
        out["additionalProperties"] = False
    return out


def answer_from(text: str, schema: dict[str, Any] | None) -> dict[str, Any] | None:
    """Return the answer the agent's final message holds, its optional nulls dropped; None when it holds none."""
    try:
        answer = json.loads(text)
    except ValueError:
        return None
    if not isinstance(answer, dict):
        return None
    return _drop_nulls(answer, schema or {}, schema or {})


def _resolve(node: dict[str, Any], root: dict[str, Any]) -> dict[str, Any]:
    ref = node.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/"):
        found: Any = root
        for part in ref[2:].split("/"):
            found = found.get(part) if isinstance(found, dict) else None
        return found if isinstance(found, dict) else node
    return node


def _drop_nulls(value: Any, node: dict[str, Any], root: dict[str, Any]) -> Any:  # noqa: ANN401 - any JSON value
    node = _resolve(node, root)
    if isinstance(value, dict):
        declared = node.get("properties")
        props = declared if isinstance(declared, dict) else {}
        required = set(node.get("required") or [])
        return {
            k: _drop_nulls(v, props.get(k) or {}, root)
            for k, v in value.items()
            if not (v is None and k in props and k not in required)
        }
    if isinstance(value, list) and isinstance(items := node.get("items"), dict):
        return [_drop_nulls(v, items, root) for v in value]
    return value
