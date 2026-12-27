"""
What a `notice` event (`fact.core.harness_protocol.NoticeEvent`) tells of (`docs/spec/harnesses.md`, Events).

A notice's type and severity, and the fields of a `background_task` notice, which a program reads instead of its text.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict

# What a `notice` tells of: the session's context compacted, a usage or rate limit, a request the harness retries, a
# background task started or finished, or a native line the harness does not translate yet (`unknown`)
NoticeType = Literal["compaction", "rate_limit", "api_retry", "background_task", "unknown"]
NOTICE_TYPES: tuple[NoticeType, ...] = ("compaction", "rate_limit", "api_retry", "background_task", "unknown")
NoticeSeverity = Literal["info", "warning", "error"]
BackgroundTaskType = Literal["command", "agent", "monitor", "other"]
BackgroundTaskStatus = Literal["started", "completed", "failed", "stopped"]


class BackgroundTask(BaseModel):
    """Work a session started in the background and does not wait for, as its start or its end left it."""

    model_config = ConfigDict(frozen=True)

    task_id: str
    task_type: BackgroundTaskType
    task_status: BackgroundTaskStatus
    description: str = ""
    tool_call_id: str | None = None  # the call that started it; None: the harness was not told
