"""
What a workflow's own notification (`step_notice`) may carry beside its text: an icon, and a chat to start from it.

`docs/spec/workflow-sdk.md`, A workflow tells a person. Plain data only, so workflow code can import it.
"""

from typing import Literal

from fact.core.conversation import MESSAGE_MAX_CHARS
from pydantic import BaseModel, ConfigDict, Field

CHAT_LABEL_MAX_CHARS = 40

NoticeSeverity = Literal["info", "warning", "error"]  # `NotificationSeverity`'s values, as workflow code writes them
# the design system's icons a notification may show, by name: a name means the same in every project
NotificationIcon = Literal[
    "info",
    "warning",
    "error",
    "done",
    "pull_request",
    "tasks",
    "idea",
    "experiment",
    "cost",
    "time",
    "checks",
    "secret",
]


class NotificationChat(BaseModel):
    """
    A chat a notification offers to start: its button's name, and the first message, sent with the click.

    The message is sent as the person's own: write in it keys and fixed words, never text an agent wrote.
    """

    model_config = ConfigDict(frozen=True)

    label: str = Field(min_length=1, max_length=CHAT_LABEL_MAX_CHARS)
    message: str = Field(min_length=1, max_length=MESSAGE_MAX_CHARS)
