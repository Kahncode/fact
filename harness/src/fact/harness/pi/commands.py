"""
Pi's commands in an interactive turn (`docs/spec/harnesses.md`, Commands): what `pi --mode rpc` lists.

Pi answers the RPC command `get_commands` without calling a model: the skills it loaded (`skill:<name>`, run by
`/skill:<name> args`) and its prompt templates (`/<name> args`), each with its description, and the commands of its
extensions (none here: every extension is off but fact's own). A skill is reported by its bare name, as every harness
names it, and a prompt starting with `/<skill>` is turned into Pi's `/skill:<skill>` before Pi runs it
(`PiCommands.prompt`). Pi's own commands (`/compact` among them) work only in its terminal and are not listed: a
message starting with one goes to the model as text, so there is nothing to refuse.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fact.core.harness_commands import AgentCommand, command_name
from fact.harness.pi.stream import parse_line
from fact.harness.process import ask_once

GET_COMMANDS = {"type": "get_commands"}
LISTED_SOURCES = frozenset({"skill", "prompt"})  # a skill's command, a prompt template's
LIST_TIMEOUT_S = 30.0  # for `pi` to start and answer
SKILL_PREFIX = "skill:"  # Pi's name of a skill's command


@dataclass(frozen=True)
class PiCommands:
    """What `pi` listed: the commands to report, and which of their names are skills."""

    commands: list[AgentCommand]
    skills: frozenset[str]

    def prompt(self, text: str) -> str:
        """Return `text` as Pi runs it: `/<skill> args` becomes `/skill:<skill> args`, any other text is unchanged."""
        name = command_name(text)
        if name is None or name not in self.skills:
            return text
        return f"/{SKILL_PREFIX}{text[1:]}"


def list_argv(binary: Sequence[str], arguments: Sequence[str], *, in_clone: bool) -> list[str]:
    """Return the command line that answers `get_commands`: no session, no extension, the project's skills approved."""
    return [*binary, "--mode", "rpc", "-ne", "--no-session", *(["--approve"] if in_clone else []), *arguments]


async def list_commands(argv: Sequence[str], cwd: Path, env: Mapping[str, str]) -> PiCommands | None:
    """Ask `pi` (`list_argv`) for its commands; None when it could not answer (it did not start, or timed out)."""
    question = (json.dumps(GET_COMMANDS) + "\n").encode("utf-8")
    return await ask_once(argv, cwd, env, question, lambda line: answer(parse_line(line)), within_s=LIST_TIMEOUT_S)


def answer(message: dict[str, Any] | None) -> PiCommands | None:
    """Return the skills and prompt templates of `pi`'s answer to `get_commands`; None for any other line."""
    if message is None or message.get("type") != "response" or message.get("command") != "get_commands":
        return None
    data = message.get("data")
    commands = data.get("commands") if isinstance(data, dict) else None
    listed, skills = [], set()
    for command in commands if isinstance(commands, list) else []:
        if not isinstance(command, dict) or command.get("source") not in LISTED_SOURCES:
            continue
        name, description = command.get("name"), command.get("description")
        if not isinstance(name, str) or not name:
            continue
        if command.get("source") == "skill":
            name = name.removeprefix(SKILL_PREFIX)
            skills.add(name)
        text = description.strip() if isinstance(description, str) else ""
        listed.append(AgentCommand(name=name, description=text, origin="skill"))
    return PiCommands(commands=listed, skills=frozenset(skills))
