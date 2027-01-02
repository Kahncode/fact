"""
How every chat's run starts (`docs/spec/planning-sessions.md`, Starting): on a new task, or on one it goes on with.

A chat's run is one of the project's chat workflow (`workflows.chat`), a person's start (`start_task` with `plan`). What
it is about only decides its task and its first context (`RunInput.opening_context`):

- nothing, or the thing of the project's a page showed (`fact.api.chat_about`): a session task,
  `fact:<project>/plan-<n>`, its body the first message, which keeps the thing (`start_new`). Each run of it opens on the
  thing as it is then (`fact.api.chat_about_context`);
- a task: that task, whose text says it all;
- a gate: the gate's chat task, made at its first message (`fact.api.gate_chats`), and the gate, its run and its task
  (`fact.api.gate_chat_context`). 409 once the gate is closed, which ends its chat;
- a comparison, an experiment or a benchmark task: a task of the subject's, one chat open at a time
  (`fact.api.results_chats`), and its results (`fact.api.results_chat_context`).

A chat whose `.fact/` PR is open starts a session on that PR's branch, with its conversation and the PR's reviews
(`fact.api.chat_reviews`). A message to a chat that ended starts the next one: a session task's as
`fact.api.routers.planning` says, a results chat's as its subject's next, and any other task's on that task, with the
conversation when End chat ended it, or on a session task about it while that task can take no chat
(`fact.api.chat_follow_ups`).
"""

from collections.abc import Sequence
from dataclasses import dataclass

from fact.api import chat_reviews, prepared_sessions
from fact.api.authors import author_of
from fact.api.chat_about import chat_about
from fact.api.chat_about_context import about_context
from fact.api.chat_about_schemas import AboutSubject, ChatAbout, ChatAboutIn, kept_about
from fact.api.chat_continuation import conversation
from fact.api.chat_follow_ups import followed_apart
from fact.api.counted_runs import last_open_or_started
from fact.api.gate_chat_context import gate_context
from fact.api.gate_chats import chat_task, gate_of_key
from fact.api.lookups import project_or_404
from fact.api.mirror.store import find
from fact.api.planning_schemas import PlanningStarted
from fact.api.planning_sessions import (
    DROPPED,
    chat_ended,
    continuation_body,
    create_session_task,
    reopen_session_task,
    session_committed,
    session_not_started,
)
from fact.api.question_answers import refuse_blank
from fact.api.results_chat_context import chat_context
from fact.api.results_chats import create_chat, find_chat, open_chat, subject_title
from fact.api.start_pools import Prepared
from fact.api.start_task import RunStart, RunStarted, start_task
from fact.core.chat_files import ChatFile
from fact.core.chat_questions import QuestionAnswer
from fact.core.logging import get_logger
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import ResultsSubject, gate_of_chat, is_session_task, results_chat_of
from fastapi import HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


@dataclass(frozen=True)
class Said:
    """The person's message: its text, what it answers, its files and the composer's pick."""

    text: str = ""
    answers: Sequence[QuestionAnswer] = ()
    files: Sequence[ChatFile] = ()
    choice: str | None = None


@dataclass(frozen=True)
class ChatStart:
    """A chat to start in `project`, by the person who made `request`."""

    request: Request
    session: AsyncSession
    project: str

    async def _prepared(self, key: str | None) -> Prepared | None:
        """Take the session prepared while the person typed (`key` None: a new chat's)."""
        viewer = self.request.state.viewer.user_id
        return await prepared_sessions.take(self.session, self.project, viewer, key)

    async def _run(self, key: str, said: Said, context: str = "", prepared: Prepared | None = None) -> RunStarted:
        """Start the run of the chat on task `key`."""
        author = await author_of(self.request, self.session) if said.text or said.files else ""
        return await start_task(
            self.request.app.state,
            RunStart(task_key=key, project=self.project, override_deps=True),  # a chat waits on nothing
            self.session,
            plan=True,
            user=self.request.state.viewer.user_id,
            author=author,
            opening_context=context,
            message=said.text,
            answers=said.answers,
            files=said.files,
            choice=said.choice,
            prepared=prepared,
        )

    async def _run_or_undo(
        self,
        key: str,
        said: Said,
        context: str = "",
        prepared: Prepared | None = None,
        *,
        closed: str = DROPPED,
    ) -> PlanningStarted:
        """Start the run of a task made or reopened for it; refused, the task goes, or closes again (`closed`)."""
        try:
            run = await self._run(key, said, context, prepared)
        except Exception:  # a refusal, Temporal down or anything else
            await self.session.rollback()
            await session_not_started(self.session, key, closed)
            raise
        log.info("chat_started", task_key=key, run_id=run.run_id)
        return PlanningStarted(key=key, run=run)

    async def _about(self, about: ChatAbout | None) -> str:
        """Return what a run is told of the thing its chat was opened on, as it is now; "" for nothing."""
        if about is None:
            return ""
        project = await project_or_404(self.session, self.project)
        return await about_context(self.request.app.state.settings, self.session, project, about)

    async def start_new(
        self, body: str, said: Said, *, title: str | None = None, about: ChatAbout | None = None
    ) -> PlanningStarted:
        """Start a chat on a session task of its own, `body` its text (`said`: its run's first prompt; `about`: a thing)."""
        context = await self._about(about)
        prepared = await self._prepared(None)
        key = (await create_session_task(self.session, self.project, body, title, about)).key
        return await self._run_or_undo(key, said, context, prepared)

    async def start_on_results(
        self, subject: ResultsSubject, name: str, said: Said, *, before: str = ""
    ) -> PlanningStarted:
        """Start the subject's next chat (`before`: the conversation it goes on from); 409 while it has one open."""
        settings, session = self.request.app.state.settings, self.session
        refuse_blank(said.text, [each.id for each in said.files])
        row = await project_or_404(session, self.project)
        title = await subject_title(settings, session, row, subject, name)
        if (going := await open_chat(session, self.project, subject, name)) is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, f"{name} has a chat open: {going.key}")
        key = (await create_chat(session, self.project, subject, name, title)).key
        await session.refresh(row)  # another start of the chat won: the rollback expired the row
        context = await chat_context(settings, session, row, key, before)
        return await self._run_or_undo(key, said, context)

    async def go_on(self, key: str, said: Said) -> PlanningStarted:
        """Start the next session of the chat on task `key` (its first, for a task or a gate), as the module docstring says."""
        if gate_of_chat(key) is not None:
            return await self._on_gate(key, said)
        if results_chat_of(key) is not None:
            return await self._on_results(key, said)
        row = await find(self.session, key) if is_session_task(key) else None
        if row is not None and row.project == self.project and row.state == "closed":
            return await self._on_closed(row, said)
        if (said.text or said.files) and (apart := await self._apart(key, said)) is not None:
            return apart
        prepared = await self._prepared(key)
        about = await self._about(await kept_about(self.session, key))
        context = "\n\n".join(filter(None, [about, await self._review(key) or await self._ended(key)]))
        return PlanningStarted(key=key, run=await self._run(key, said, context, prepared))

    async def _review(self, key: str) -> str:
        return await chat_reviews.review_context(self.request.app.state.settings, self.session, self.project, key)

    async def _ended(self, key: str) -> str:
        """Return the conversation of the chat on task `key` when End chat ended it, else ""."""
        project = await project_or_404(self.session, self.project)
        if not await chat_ended(self.session, project.id, key):
            return ""
        return "\n".join(
            ["Continues this chat, which ended with nothing to write.", "", *await conversation(self.session, key)]
        )

    async def _on_closed(self, row: MirroredTask, said: Said) -> PlanningStarted:
        """Continue a closed session: an uncommitted one opens again, a committed one goes on in a new session task."""
        about = await kept_about(self.session, row.key)
        if await session_committed(self.session, row):
            body = await continuation_body(self.session, row)
            return await self.start_new(body, said, title=row.title, about=about)
        key, closed = row.key, row.close_reason or DROPPED
        context = await self._about(about)
        await reopen_session_task(self.session, row)
        await self.session.commit()
        return await self._run_or_undo(key, said, context, closed=closed)

    async def _apart(self, key: str, said: Said) -> PlanningStarted | None:
        """Go on with the ended chat of task `key` in a session task about it, when the task takes no chat now."""
        project = await project_or_404(self.session, self.project)
        if (row := await followed_apart(self.session, project, key)) is None:
            return None
        asked = ChatAboutIn(subject=AboutSubject.TASK, ref=row.key)
        about = await chat_about(self.request.app.state.settings, self.session, project, asked)
        body = await continuation_body(self.session, row)
        return await self.start_new(body, said, title=row.title, about=about)

    async def _on_gate(self, key: str, said: Said) -> PlanningStarted:
        session = self.session
        refuse_blank(said.text, [each.id for each in said.files])
        gate = await gate_of_key(session, self.project, key)
        if not gate.is_open:
            raise HTTPException(status.HTTP_409_CONFLICT, "The gate is closed: it has no chat now")
        task = await chat_task(session, gate)
        key = task.key  # read now: a refusal's rollback expires the row
        if task.state != "open":  # a start that failed closed it: the gate is still open
            await reopen_session_task(session, task)
            await session.commit()
        prepared = await self._prepared(key)
        context = await gate_context(session, gate, key, await self._review(key))
        return await self._run_or_undo(key, said, context, prepared)

    async def _on_results(self, key: str, said: Said) -> PlanningStarted:
        session = self.session
        refuse_blank(said.text, [each.id for each in said.files])
        task = await find_chat(session, self.project, key)
        if task.state != "open":
            chat = results_chat_of(task.key)
            if chat is None:  # `find_chat` read it so
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"{key} is no chat on results")
            before = await continuation_body(session, task) if await session_committed(session, task) else ""
            return await self.start_on_results(chat.subject, chat.name, said, before=before)
        key, row = task.key, await project_or_404(session, self.project)
        prepared = await self._prepared(key)
        before = await self._review(key) or await chat_reviews.said_before(session, key)
        context = await chat_context(self.request.app.state.settings, session, row, key, before)
        if await last_open_or_started(session, key, project_id=row.id) is None:
            return await self._run_or_undo(key, said, context, prepared)
        # its draft or its PR in review: a start refused leaves the chat as it was, for the next try
        return PlanningStarted(key=key, run=await self._run(key, said, context, prepared))
