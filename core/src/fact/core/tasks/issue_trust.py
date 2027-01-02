"""
Whether an issue's text may reach an agent (`docs/spec/security.md`, Security strategy, layer 1).

An issue is trusted when its author, whoever applied its latest `fact:ready`, and everyone who renamed its title or
edited its body after that label event are trusted actors: a maintainer of the task repository
(`fact.core.github.permissions`) or the App's own bot user. Any other bot is not. Otherwise the issue is untrusted,
and `Distrust` says by whom and how (`author`, `label` or `edit`); a `fact:ready` label event or an edit history fact
could not read whole counts as untrusted, naming nobody.

An issue nobody ever marked ready, which a person may start all the same (Run on a task), has no maintainer's label
standing behind its text: its author and everyone who ever renamed or edited it are to be trusted. Whether a start needs
the label is the start's rule (`fact.api.run_now_rule`), not this one's.

A permission lookup that fails decides nothing: `decide` raises, and the caller neither runs nor holds the issue. So
does an issue labeled `fact:ready` whose history shows no `fact:ready` label event yet (`LabelEventMissingError`): GitHub
fills an issue's timeline after the issue itself, so one created with the label can be read before its event exists,
and the next read decides.

`HISTORY_FIELDS` is what a GraphQL `Issue` selection adds to carry it, read by `IssueHistory.parse`: the author, the
label and rename events (the latest 100), and the body's edits (100, with their count).
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

import httpx
from fact.core.github.client import GitHubError
from fact.core.github.permissions import MAINTAINERS
from fact.core.holds import NEEDS_HUMAN
from fact.core.tasks.github_fields import READY_LABEL

EVENTS = 100
EDITS = 100
_ACTOR = "{ __typename login }"
HISTORY_FIELDS = f"""author {_ACTOR}
    timelineItems(last: {EVENTS}, itemTypes: [LABELED_EVENT, RENAMED_TITLE_EVENT]) {{
      pageInfo {{ hasPreviousPage }} nodes {{
      __typename
      ... on LabeledEvent {{ createdAt actor {_ACTOR} label {{ name }} }}
      ... on RenamedTitleEvent {{ createdAt actor {_ACTOR} }}
    }} }}
    userContentEdits(first: {EDITS}) {{ totalCount nodes {{ editedAt editor {_ACTOR} }} }}"""

How = Literal["author", "label", "edit"]
BOT_SUFFIX = "[bot]"


@dataclass(frozen=True)
class Actor:
    login: str  # a bot's without `[bot]`
    bot: bool = False


@dataclass(frozen=True)
class Act:
    actor: Actor | None  # None: a deleted account (GitHub's ghost)
    at: datetime


@dataclass(frozen=True)
class Distrust:
    """Who made the issue untrusted (None: fact could not tell) and how."""

    how: How
    login: str | None


def _actor(node: dict[str, Any] | None) -> Actor | None:
    if not node or not node.get("login"):
        return None
    login, bot = str(node["login"]), node.get("__typename") == "Bot"
    return Actor(login.removesuffix(BOT_SUFFIX), bot=bot or login.endswith(BOT_SUFFIX))


def _time(value: object) -> datetime:
    return datetime.fromisoformat(str(value))


@dataclass(frozen=True)
class IssueHistory:
    author: Actor | None
    readied: Act | None  # the latest `fact:ready` label event; None when none was read
    changes: tuple[Act, ...]  # title renames and body edits
    edits_complete: bool = True  # False: the issue has more body edits than were read
    events_complete: bool = True  # False: the issue has older label and rename events than were read

    @classmethod
    def parse(cls, node: dict[str, Any]) -> IssueHistory:
        """Read the history of an `Issue` node selected with `HISTORY_FIELDS`."""
        timeline = node.get("timelineItems") or {}
        events = [e for e in timeline.get("nodes") or [] if e]
        ready = [
            Act(_actor(e.get("actor")), _time(e["createdAt"]))
            for e in events
            if e.get("__typename") == "LabeledEvent"
            and str((e.get("label") or {}).get("name") or "").lower() == READY_LABEL
        ]
        renames = [
            Act(_actor(e.get("actor")), _time(e["createdAt"]))
            for e in events
            if e.get("__typename") == "RenamedTitleEvent"
        ]
        edits_node = node.get("userContentEdits") or {}
        edits = [Act(_actor(e.get("editor")), _time(e["editedAt"])) for e in edits_node.get("nodes") or [] if e]
        return cls(
            author=_actor(node.get("author")),
            readied=max(ready, key=lambda a: a.at, default=None),
            changes=tuple(sorted([*renames, *edits], key=lambda a: a.at)),
            edits_complete=int(edits_node.get("totalCount") or 0) <= len(edits),
            events_complete=not (timeline.get("pageInfo") or {}).get("hasPreviousPage"),
        )


Trusts = Callable[[Actor], Awaitable[bool]]


class LabelEventMissingError(GitHubError):
    """The issue carries `fact:ready` but its history read shows no `fact:ready` label event yet: nothing is decided."""

    def __init__(self) -> None:
        super().__init__(f"the issue carries `{READY_LABEL}` but GitHub shows no event applying it yet")


async def decide(history: IssueHistory, trusts: Trusts, *, ready: bool) -> Distrust | None:
    """
    Return why the issue is untrusted, None when it is trusted; a failed lookup in `trusts` raises.

    `ready`: the issue carries `fact:ready` now, so a history without its label event is one GitHub has not filled yet
    (`LabelEventMissingError`, raised), not one nobody marked ready, whose every change counts.
    """

    async def ok(actor: Actor | None) -> bool:
        return actor is not None and await trusts(actor)

    if not await ok(history.author):
        return Distrust("author", history.author.login if history.author else None)
    readied = history.readied
    if readied is None and ready:
        raise LabelEventMissingError
    if readied is None and not history.events_complete:
        return Distrust("label", None)  # an older event may be the label's, or a stranger's rename
    if readied is not None and not await ok(readied.actor):
        return Distrust("label", readied.actor.login if readied.actor else None)
    for change in history.changes:
        if (readied is None or change.at > readied.at) and not await ok(change.actor):
            return Distrust("edit", change.actor.login if change.actor else None)
    if not history.edits_complete:
        return Distrust("edit", None)
    return None


def trusted_actors(client: httpx.AsyncClient, repo: str, bot: str) -> Trusts:
    """Trust the App's bot user (`bot`, its slug) and the maintainers of `repo`, looked up with `client`."""

    async def trusts(actor: Actor) -> bool:
        if actor.bot:
            return actor.login.lower() == bot.lower()
        return await MAINTAINERS.check(client, repo, actor.login)

    return trusts


def describe(distrust: Distrust) -> str:
    """Say who made the issue untrusted and how, for a person."""
    who = f"@{distrust.login}" if distrust.login else "someone fact cannot name"
    match distrust.how:
        case "author":
            return f"it was opened by {who}, who is not a maintainer of this repository"
        case "label":
            if distrust.login is None:
                return f"fact cannot find who applied its latest `{READY_LABEL}`"
            return f"its latest `{READY_LABEL}` was applied by {who}, who is not a maintainer of this repository"
        case _:
            if distrust.login is None:
                return "fact cannot read who made every edit to the title or body"
            return (
                f"the title or body was edited by {who}, who is not a maintainer, and no maintainer has applied "
                f"`{READY_LABEL}` since"
            )


def untrusted_text(key: str, distrust: Distrust) -> str:
    """Write the comment that holds an untrusted ready issue: who made it untrusted, how a maintainer releases it."""
    return (
        f"fact will not run {key}: {describe(distrust)}. Only text that maintainers wrote, edited and marked ready "
        f"reaches an agent.\n\n"
        f"To release it, a maintainer reads the title and body, then applies `{READY_LABEL}` again (remove it and add "
        f"it back) or edits the text, which makes the text theirs, and removes `{NEEDS_HUMAN}`."
    )
