"""The harness contract: run a coding agent headless on a prompt in a folder and report what it did."""

from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from fact.core.claude_usage import ClaudeUsage
from fact.core.types import Usage, WorkspaceHandle
from pydantic import BaseModel, ConfigDict, Field

OnMessage = Callable[[dict[str, Any]], None]


class HarnessError(RuntimeError):
    """The harness could not start the agent at all (missing binary, bad request)."""


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True)


class HarnessRequest(_Model):
    prompt: str
    handle: WorkspaceHandle  # the agent runs at its root, through the runner that made it
    model: str | None = None  # harness default when None
    # The session's tools and what each may do (Claude Code's rules, such as `Bash(git:*)`): it has these and nothing
    # else, whatever the permission mode. Empty: every tool, the harness's own permission rules and mode apply.
    allowed_tools: list[str] = Field(default_factory=list)
    max_turns: int | None = None
    permission_mode: str | None = None  # harness-specific, such as "auto" for Claude Code; None: the pool's default
    output_schema: dict[str, Any] | None = None  # JSON Schema the agent's final answer must match
    resume_session_id: str | None = None
    env: dict[str, str] = Field(default_factory=dict)  # added to the command's environment, overriding it


class PermissionDenial(_Model):
    """A tool call the harness refused because it would have needed a person's approval."""

    tool_name: str
    tool_input: dict[str, Any] = Field(default_factory=dict)


class SessionPart(_Model):
    """
    One part of a session, as its `result` message reported it.

    Claude Code wakes a stopped session when a background task it started finishes; each wake ends with its own
    `result`. `cost_usd` is what that `result` reported: Claude Code's running total for the whole session so far.
    """

    stop_reason: str
    num_turns: int
    cost_usd: float | None = None


class HarnessResult(_Model):
    session_id: str | None
    final_message: str
    is_error: bool
    exit_code: int
    stop_reason: str  # harness-specific, such as "success" or "error_max_turns" for Claude Code
    num_turns: int = 0  # over the whole session: every part's turns
    parts: list[SessionPart] = Field(default_factory=list)  # one per `result` message, in order
    usage: Usage = Field(default_factory=Usage)
    structured_output: dict[str, Any] | None = None  # the final answer matching `output_schema`, when one was asked
    permission_denials: list[PermissionDenial] = Field(default_factory=list)
    usage_windows: ClaudeUsage = Field(default_factory=ClaudeUsage)  # subscription windows the run reported
    rate_limited: bool = False  # the subscription's usage limit refused the run: wait for the reset, then resume


class Harness(Protocol):
    name: str

    async def run(
        self,
        request: HarnessRequest,
        transcript_path: Path,
        on_message: OnMessage | None = None,
    ) -> HarnessResult:
        """
        Run the agent to completion, writing every raw message to `transcript_path`.

        `on_message` is called with each parsed message for progress. Cancelling the call kills the agent's whole
        process tree.
        """
        ...

    async def read_session(self, handle: WorkspaceHandle, session_id: str) -> bytes | None:
        """Return the file `--resume` reads session `session_id` from in `handle`, or None when there is none."""
        ...

    async def write_session(self, handle: WorkspaceHandle, session_id: str, data: bytes) -> None:
        """Put a session's file back in a fresh workspace at the same root, so the session resumes there."""
        ...
