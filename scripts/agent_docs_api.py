"""
The routes of the docs for agents' API page (`scripts/agent_docs.py`), read from the API's two committed snapshots.

`api/route-policies.json` says which routes a person's API token calls about their projects and runs, and with which
right; `api/openapi.json` says what each does. A route of a factory admin, of a browser session (the tokens, the
sign-in) or of a machine is left out.
"""

import json
import re
from pathlib import Path
from typing import Any

_PROJECT = re.compile(r"project\((?P<action>read|write|admin), (?P<rest>.+)\)$")
LISTED = "listed"  # a list across the person's projects


def _right(method: str, policy: str) -> str | None:
    """Return the right a token needs for a route, None for a route the page leaves out."""
    if policy == LISTED:
        return "read" if method == "GET" else "write"  # a Read token is refused on every other method
    match = _PROJECT.match(policy)
    if match is None or match["rest"].endswith(", session"):  # a person's own session, never a token
        return None
    return match["action"]


def _summary(operation: dict[str, Any]) -> str:
    text = operation.get("description") or operation["summary"]
    return text.split("\n\n", 1)[0].replace("\n", " ").replace("|", "\\|")


def routes(api: Path) -> str:
    """Return the table of the routes, sorted by path then method, from the snapshots in the folder `api`."""
    paths = json.loads((api / "openapi.json").read_text(encoding="utf-8"))["paths"]
    lines = ["| Route | Right | Does |", "| --- | --- | --- |"]
    for entry in json.loads((api / "route-policies.json").read_text(encoding="utf-8")):
        method, path = entry["method"], entry["path"]
        right = _right(method, entry["policy"])
        operation = paths.get(path, {}).get(method.lower())
        if right is not None and operation is not None:
            lines.append(f"| `{method} {path}` | {right} | {_summary(operation)} |")
    return "\n".join(lines)
