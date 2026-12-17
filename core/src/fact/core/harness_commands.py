"""
The commands a person can start an interactive message with (`docs/spec/harnesses.md`, Commands).

A harness asks its agent which commands its session has and reports them in a `commands` event
(`fact.core.harness_protocol`): the skills the session loaded (`skill`) and, of the agent's own commands, only those
that work in a chat (`session`, Claude Code's `/compact`). fact never looks for skills itself. The worker keeps the
last list per repository and harness (`fact.core.command_models.ReportedCommands`), which the composer's menu shows.

`command_name` reads the command a message starts with, as the agent would: `/<name>` at its very start.
"""

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

CommandOrigin = Literal["skill", "session"]  # a skill the session loaded, or the agent's own command
COMMAND_ORIGINS: tuple[CommandOrigin, ...] = ("skill", "session")
_COMMAND = re.compile(r"/([A-Za-z0-9][\w:.-]*)(?=\s|$)")  # `/compact`, `/fact-diagnose`, Pi's `/skill:hello`


class AgentCommand(BaseModel):
    """One command: `/<name>` and its arguments, with what it does and the arguments it takes (a hint)."""

    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=1, max_length=200)  # without its `/`
    description: str = ""
    argument_hint: str = ""  # such as `<run or task link>`; "" when it takes none or the agent says nothing
    origin: CommandOrigin = "skill"


class CommandsEvent(BaseModel):
    """The commands a person can start a message with in this session, as the agent listed them: the whole list."""

    model_config = ConfigDict(frozen=True)

    at: datetime | None = None  # when the harness saw it
    event: Literal["commands"] = "commands"
    commands: list[AgentCommand] = Field(default_factory=list)


def command_name(message: str) -> str | None:
    """Return the name of the command `message` starts with (`/<name>`, then a space or its end); None for none."""
    found = _COMMAND.match(message)
    return found.group(1) if found else None
