"""The agent session a chat's run leaves for the next (`docs/spec/planning-sessions.md`, Drafts)."""

from fact.core.chat_files import AttachedFile
from pydantic import BaseModel, ConfigDict, Field


class SavedSession(BaseModel):
    """
    An agent session a run saved to the artifact store when it ended: its id, the stage that ran it, and its run.

    A planning run records it as its `session` output when it stops (`fact.sdk.interactive`), and Resume planning hands
    it to the next run (`RunInput.resumed_session`), which restores the file (`artifacts.session_key(run_id,
    session_id)`) and resumes the session.
    """

    model_config = ConfigDict(frozen=True)

    run_id: str
    stage_id: str
    session_id: str
    choice: str | None = None  # the step's choice it ran on (`Interactive(choices=...)`): the resumed draft's pick
    harness: str | None = None  # the harness that ran it (`Harness.name`), which alone can resume it
    # the files its conversation's messages have, from the API as the next run starts: its fresh workspace gets them
    files: list[AttachedFile] = Field(default_factory=list)
