"""
The input of `save_session` and `restore_session`: an agent session's file, kept in the artifact store over a long wait.

A run in a long wait tears its workspace down (`10-observability.md`, Run queue); when the wait is inside an agent
session (a question), the session's file goes to the artifact store first and is put back in the
fresh workspace, so the session resumes with its context.
"""

from fact.core.types import DEFAULT_ROUTE, Route, StageSettings, WorkspaceHandle
from pydantic import BaseModel, ConfigDict, Field


class SessionFileInput(BaseModel):
    """
    Session `session_id`, run by stage `stage_id` in `handle`, and its artifact key `key` (`artifacts.session_key`).

    `defaults` and `stages` route the stage to its harness as its agent step did, which knows where its sessions live.
    `fallback`: the caller has another way on when the file is missing (Resume planning opens a new session), so a
    restore that finds none fails at once instead of being retried.
    """

    model_config = ConfigDict(frozen=True)

    run_id: str
    handle: WorkspaceHandle
    stage_id: str
    session_id: str
    key: str
    defaults: Route = DEFAULT_ROUTE
    stages: dict[str, StageSettings] = Field(default_factory=dict)
    fallback: bool = False
