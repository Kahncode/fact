"""The PR of a chat's `.fact/` change, as its agent words it (`docs/spec/planning-sessions.md`, A plan with a `.fact/` change)."""

from pydantic import BaseModel, ConfigDict, Field


class FactPR(BaseModel):
    """The title and description of the PR that holds the chat's `.fact/` change; both are there, or the whole is not."""

    model_config = ConfigDict(frozen=True)

    title: str = Field(
        pattern=r"^\S[^\r\n]*$", max_length=256, description="The PR's title: one line, a conventional commit subject."
    )
    body: str = Field(
        pattern=r"\S",
        description="The PR's description, in markdown: what changed in `.fact/` and why, for its reviewer.",
    )
