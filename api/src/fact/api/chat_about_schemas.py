"""What a chat opened over a page is about, as the API takes it, keeps it on its session task and gives it."""

from enum import StrEnum

from fact.api.mirror.store import find_bare
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession


class AboutSubject(StrEnum):
    """What a chat opened over a page is about; the value of its `ref` in each case."""

    TASK = "task"  # its key
    RUN = "run"  # its id
    STEP = "step"  # its id, an attempt's
    COMPARISON = "comparison"  # its id
    EXPERIMENT = "experiment"  # its name
    BENCHMARK = "benchmark"  # its task's key


class ChatAboutIn(BaseModel):
    subject: AboutSubject
    ref: str = Field(min_length=1, max_length=300)


class ChatAbout(ChatAboutIn):
    name: str  # what the chat's page calls it, after "About": `the failed run of #224`
    run_id: str | None = None  # a step's run, whose page shows it


async def kept_about(session: AsyncSession, key: str) -> ChatAbout | None:
    """Return what the chat of session task `key` was opened on, as its first message set it; None for nothing."""
    row = await find_bare(session, key)
    return ChatAbout.model_validate(row.chat_about) if row is not None and row.chat_about else None
