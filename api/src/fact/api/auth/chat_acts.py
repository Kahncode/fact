"""
What a chat's agent may do on a write route, declared beside its policy (`docs/spec/chat-access.md`, When it asks).

`chat_act(level, words)` is a dependency that carries data and does nothing: the policy reads it (`act_of`) when the
caller is a chat's token (`fact.api.auth.chat_gate`). A route that declares none has consequences, and one whose policy
needs `admin` always asks, whatever it declares. `NEVER` is refused to a chat. `api/route-policies.json` lists every
write route with its level (`level_of`), so a new one shows in review.

`own=True`: refused on what the chat itself is, its run, its task or the gate it is about, which are its page's own
buttons. `starts_run=True`: it counts toward the runs a chat starts before each further one asks again.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from fact.api.auth.access import Action
from fact.core.enums import ChatRequestLevel
from fact.core.models import Project
from fastapi import Depends, Request
from fastapi.dependencies.models import Dependant
from fastapi.params import Depends as DependsParam
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession


class ChatLevel(StrEnum):
    """What a write route declares: easy to undo, with consequences, or never a chat's."""

    EASY = "easy"
    CONSEQUENCES = "consequences"
    NEVER = "never"


class Thing(BaseModel):
    """What an action is about, as fact names it: a task's number, a project's name, linked to its page."""

    text: str
    url: str | None = None


class Words(BaseModel):
    """fact's words for one action; `{}` in `ask` and `done` is where its object goes. Never the agent's."""

    ask: str  # what will happen, in the imperative, with no question mark: "Stop the run of {}"
    done: str  # once it did: "Stopped the run of {}"
    detail: str = ""  # what the person weighs, under it
    object: Thing | None = None


@dataclass(frozen=True)
class Asked:
    """A call as its words read it: the project it is about, and its body, valid JSON or None."""

    request: Request
    session: AsyncSession
    project: Project
    body: Any = None


@dataclass(frozen=True)
class Said:
    """The words of one call; `consequences`: this very call has some, though its route is easy to undo."""

    words: Words
    consequences: bool = False


Wording = Callable[[Asked], Awaitable[Said]]


@dataclass(frozen=True)
class ChatAct:
    """A write route's declaration for a chat, as data."""

    level: ChatLevel = ChatLevel.CONSEQUENCES
    wording: Wording | None = None  # None: the route's description and its object
    own: bool = False
    starts_run: bool = False

    async def __call__(self) -> None:
        """Do nothing: the policy enforces it."""


UNDECLARED = ChatAct()


def chat_act(
    level: ChatLevel, wording: Wording | None = None, *, own: bool = False, starts_run: bool = False
) -> DependsParam:
    return Depends(ChatAct(level, wording, own=own, starts_run=starts_run))


def act_of(dependant: Dependant) -> ChatAct:
    """Return what the route declares for a chat, `UNDECLARED` for nothing."""
    found = [each.call for each in dependant.dependencies if isinstance(each.call, ChatAct)]
    return found[0] if found else UNDECLARED


def level_of(act: ChatAct, action: Action | None, *, reachable: bool) -> ChatRequestLevel | None:
    """
    Return the level a chat's call of the route has, None for never.

    `action`: what its policy needs on a project; `reachable`: the policy is one a chat's token passes.
    """
    if not reachable or act.level is ChatLevel.NEVER:
        return None
    if action is Action.ADMIN:
        return ChatRequestLevel.ADMIN
    return ChatRequestLevel(act.level.value)
