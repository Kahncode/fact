"""
Claude Code's commands in an interactive turn (`docs/spec/harnesses.md`, Commands): listed, reported, refused.

`claude` lists its commands in its answer to the stream-json control request `initialize`, which comes before any
message and calls no model: a short `claude -p --input-format stream-json` in the session's folder, with its config,
answers it and exits once its stdin closes. Each command has a `name`, a `description` (its `descriptionEnding`, such
as ` (project)`, left out), an `argumentHint` and, for Claude Code's own, `builtin: true`.

The harness reports the commands that are not built in (the skills the session loaded) and, of the built-in ones,
only `/compact`; never those of an MCP server (`mcp__...`). A message starting with another built-in (`/clear`, by its
name or an alias) is refused before it reaches `claude`: it acts on a terminal fact does not show, or on what fact
decides. A name `claude` does not list is an ordinary message.
"""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from fact.core.harness_commands import AgentCommand, command_name
from fact.harness.claude_code.collector import parse_line
from fact.harness.process import ask_once

INITIALIZE = {"type": "control_request", "request_id": "1", "request": {"subtype": "initialize"}}
SESSION_COMMANDS = frozenset({"compact"})  # Claude Code's own commands that work in a chat
MCP_PREFIX = "mcp__"
LIST_TIMEOUT_S = 30.0  # for `claude` to start and answer `initialize`


def list_argv(binary: Sequence[str], arguments: Sequence[str]) -> list[str]:
    """Return the command line that answers `initialize`: the step's own arguments, which may change what loads."""
    return [
        *binary,
        "-p",
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--verbose",
        *arguments,
    ]


def initialize_answer(message: dict[str, Any] | None) -> list[dict[str, Any]] | None:
    """Return the commands of `claude`'s answer to `initialize`; None for any other line."""
    if message is None or message.get("type") != "control_response":
        return None
    response = message.get("response")
    if not isinstance(response, dict) or response.get("request_id") != INITIALIZE["request_id"]:
        return None
    inner = response.get("response")
    commands = inner.get("commands") if isinstance(inner, dict) else None
    return [c for c in commands if isinstance(c, dict)] if isinstance(commands, list) else []


async def list_commands(argv: Sequence[str], cwd: Path, env: Mapping[str, str]) -> list[dict[str, Any]] | None:
    """Ask `claude` (`list_argv`) for its commands; None when it could not answer (it did not start, or timed out)."""
    question = (json.dumps(INITIALIZE) + "\n").encode("utf-8")
    return await ask_once(
        argv, cwd, env, question, lambda line: initialize_answer(parse_line(line)), within_s=LIST_TIMEOUT_S
    )


def _built_in(command: dict[str, Any]) -> bool:
    return command.get("builtin") is True


def _text(command: dict[str, Any], key: str) -> str:
    value = command.get(key)
    return value if isinstance(value, str) else ""


def reported(commands: Sequence[dict[str, Any]]) -> list[AgentCommand]:
    """Return what a person can start a message with: the skills, then `/compact`; never MCP's or other built-ins."""
    skills: list[AgentCommand] = []
    session: list[AgentCommand] = []
    for command in commands:
        name = _text(command, "name")
        if not name or name.startswith(MCP_PREFIX) or (_built_in(command) and name not in SESSION_COMMANDS):
            continue
        description, ending = _text(command, "description"), _text(command, "descriptionEnding")
        if ending and description.endswith(ending):
            description = description.removesuffix(ending)
        listed = AgentCommand(
            name=name,
            description=description.strip(),
            argument_hint=_text(command, "argumentHint").strip(),
            origin="session" if _built_in(command) else "skill",
        )
        (session if _built_in(command) else skills).append(listed)
    return [*skills, *session]


def refusal(prompt: str, commands: Sequence[dict[str, Any]]) -> str | None:
    """Say why a message starting with a built-in command other than `/compact` is not run; None for any other."""
    name = command_name(prompt)
    if name is None:
        return None
    for command in commands:
        aliases = command.get("aliases")
        names = (
            {_text(command, "name"), *(a for a in aliases if isinstance(a, str))}
            if isinstance(aliases, list)
            else set()
        )
        names.add(_text(command, "name"))
        if name in names and _built_in(command) and _text(command, "name") not in SESSION_COMMANDS:
            return f"/{name} is not available in a chat: only the repository's skills and /compact are."
    return None
