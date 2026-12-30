"""What a run's chat reads need in a test: a Temporal whose sessions answer, and a message showing a page."""

from datetime import UTC, datetime

from fact.core.chat_files import chat_file_key
from fact.core.conversation_models import TaskMessage
from fact.core.gates import SessionState, SessionStatus, WorkflowStatus
from fastapi import FastAPI


class _Handle:
    async def query(self, *_args: object, **_kwargs: object) -> WorkflowStatus:
        session = SessionStatus(stage_id="implement", state=SessionState.WAITING)  # a chat's session, for its reads
        return WorkflowStatus(stage="implement", attempt=1, session=session)


class _Client:
    def get_workflow_handle(self, _workflow_id: str) -> _Handle:
        return _Handle()


class ChatTemporal:
    """A Temporal whose every workflow answers the status query: the run page's live view and a chat's session."""

    async def client(self, namespace: str | None = None) -> _Client:  # noqa: ARG002 - every namespace alike
        return _Client()


def shown_page(app: FastAPI, run_id: str, project_id: int, task_key: str) -> TaskMessage:
    """Store a page and return the run's message `k`, whose file `a1` it is."""
    app.state.artifacts.put_bytes(chat_file_key(run_id, "a1", "page.html"), b"<h1>Page</h1>")
    file = {"id": "a1", "name": "page.html", "media_type": "text/html", "size": 13}
    who = {"author_type": "agent", "author": "Plan", "source": "session"}
    at = datetime.now(UTC)
    row = {"run_id": run_id, "project_id": project_id, "task_key": task_key, "key": "k", "body": "Look.", "at": at}
    return TaskMessage(**row, **who, files=[file])
