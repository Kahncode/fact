"""
The search of Chats' History (`docs/spec/chat-history.md`, Search): each word in a chat's title or its messages.

A chat matches when each word, in any case and order, is in its title, in the first message of a session task (its body)
or in a message said in one of its session runs. A word under `MESSAGE_WORD` letters is looked for in titles alone: the
messages' trigram index (`ix_task_messages_body_trgm`) finds nothing shorter. On Postgres `ILIKE` reads that index, in a
subquery that names no outer row, so the planner runs it once; on SQLite it is a plain match over the messages.

`passages` then gives, for the rows of one page, the words around the match, cut in SQL so that no whole message is read.
"""

from collections import defaultdict
from dataclasses import dataclass

from fact.core.chat_files import with_captions
from fact.core.conversation_models import TaskMessage
from fact.core.enums import RunTrigger
from fact.core.models import MirroredTask, Run
from fact.core.tasks import SESSION_TASK_KEY, is_session_task
from sqlalchemy import ColumnElement, SQLColumnExpression, and_, case, func, literal, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

MESSAGE_WORD = 3  # letters: a trigram's
LEAD = 30  # characters a passage shows before its word, few enough that a narrow row still shows the word
PASSAGE_CHARS = 200

ChatKey = tuple[int, str]  # a chat's project and task key, in lower case


@dataclass(frozen=True)
class Titled:
    """A chat of the page whose match is looked for."""

    project_id: int
    task_key: str
    title: str

    @property
    def key(self) -> ChatKey:
        return self.project_id, self.task_key.lower()


def words_of(text: str) -> list[str]:
    """Return the words searched, each once."""
    return list(dict.fromkeys(text.lower().split()))


def _holds(column: SQLColumnExpression[str] | SQLColumnExpression[str | None], word: str) -> ColumnElement[bool]:
    """Match `word` anywhere in the column, in any case (`ILIKE`, which the trigram index serves)."""
    escaped = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return column.ilike(f"%{escaped}%", escape="\\")


def matches(title: ColumnElement[str], words: list[str]) -> ColumnElement[bool]:
    """Match the chats of `Run` joined to its `MirroredTask`, titled `title`, that hold every word."""
    return and_(*(_has_word(title, word) for word in words))


def _has_word(title: ColumnElement[str], word: str) -> ColumnElement[bool]:
    if len(word) < MESSAGE_WORD:
        return _holds(title, word)
    said = aliased(Run)
    found = (
        select(said.project_id, func.lower(said.task_key))
        .join(TaskMessage, TaskMessage.run_id == said.id)
        .where(said.trigger == RunTrigger.PLAN, _holds(TaskMessage.body, word))
    )
    return or_(
        _holds(title, word),
        and_(Run.task_key.regexp_match(SESSION_TASK_KEY.pattern), _holds(MirroredTask.body, word)),
        tuple_(Run.project_id, func.lower(Run.task_key)).in_(found),
    )


async def passages(session: AsyncSession, chats: list[Titled], words: list[str]) -> dict[ChatKey, str]:
    """Return, for each chat not found by its title alone, the passage around its first word the title lacks."""
    by_word: dict[str, list[Titled]] = defaultdict(list)
    for chat in chats:
        word = next((w for w in words if len(w) >= MESSAGE_WORD and w not in chat.title.lower()), None)
        if word is not None:
            by_word[word].append(chat)
    found: dict[ChatKey, str] = {}
    for word, those in by_word.items():
        found |= await _said(session, those, word)
        first = [chat for chat in those if chat.key not in found and is_session_task(chat.task_key)]
        found |= await _first_said(session, first, word)
    return found


async def _said(session: AsyncSession, chats: list[Titled], word: str) -> dict[ChatKey, str]:
    """Return the passage of each chat's newest message that holds the word."""
    task = func.lower(Run.task_key)
    rank = func.row_number().over(
        partition_by=(Run.project_id, task), order_by=(TaskMessage.at.desc(), TaskMessage.id.desc())
    )
    ranked = (
        select(TaskMessage.id.label("id"), Run.project_id.label("project_id"), task.label("task"), rank.label("rank"))
        .join(Run, Run.id == TaskMessage.run_id)
        .where(Run.trigger == RunTrigger.PLAN, task.in_({chat.key[1] for chat in chats}))
        .where(Run.project_id.in_({chat.project_id for chat in chats}), _holds(TaskMessage.body, word))
        .subquery()
    )
    query = (
        select(ranked.c.project_id, ranked.c.task, *_around(session, TaskMessage.body, word))
        .join(TaskMessage, TaskMessage.id == ranked.c.id)
        .where(ranked.c.rank == 1)
    )
    return {(project, key): _shown(text, at) for project, key, text, at in await session.execute(query)}


async def _first_said(session: AsyncSession, chats: list[Titled], word: str) -> dict[ChatKey, str]:
    """Return the passage of each session task's first message, its body, that holds the word."""
    if not chats:
        return {}
    task = func.lower(MirroredTask.key)
    query = select(task, *_around(session, MirroredTask.body, word)).where(
        task.in_({chat.key[1] for chat in chats}), _holds(MirroredTask.body, word)
    )
    said = {key: _shown(text, at) for key, text, at in await session.execute(query)}
    return {chat.key: said[chat.key[1]] for chat in chats if chat.key[1] in said}


def _around(
    session: AsyncSession, column: SQLColumnExpression[str] | SQLColumnExpression[str | None], word: str
) -> tuple[ColumnElement[str], ColumnElement[int]]:
    """Return the text around the word in the column, and where that text starts (1: the column's start)."""
    position = func.strpos if session.get_bind().dialect.name == "postgresql" else func.instr
    at = position(func.lower(column), func.lower(literal(word)))
    start = case((at > LEAD, at - LEAD), else_=1)
    return func.substr(column, start, PASSAGE_CHARS), start


def _shown(text: str, start: int) -> str:
    """Return the passage on one line, cut between words, with an ellipsis where it leaves text out."""
    before, after = start > 1, len(text) == PASSAGE_CHARS
    text = with_captions(text)
    if before:  # cut before the spaces collapse: after a long indent, the line's first word is the one searched
        gap = next((at for at, char in enumerate(text[:LEAD]) if char.isspace()), 0)
        text = text[gap:]
    line = " ".join(text.split())
    if after and " " in line[LEAD * 2 :]:
        line = line[: line.rindex(" ")]
    return f"{'…' if before else ''}{line}{'…' if after else ''}"
