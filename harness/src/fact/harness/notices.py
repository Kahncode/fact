"""
What every harness does with a native line it does not translate yet: one `unknown` notice per native type a session.

The notice names the native type in the transcript, and a `harness_unknown_message` warning names it in the step's
log, so what the transcript does not cover yet shows, and coverage grows from it (`docs/spec/09-runners-and-harnesses.md`,
Events). Each harness keeps its own set of native types it drops as noise and never passes those here.
"""

from fact.core.harness_protocol import NoticeEvent, ProgressEvent
from pydantic import BaseModel

UNKNOWN_WARNING = "harness_unknown_message"  # the word the step's log warning starts with


class UnknownTypes:
    """Turns a native type the harness does not translate into its notice and log warning, the first time only."""

    def __init__(self, harness: str) -> None:
        self._harness = harness
        self._seen: set[str] = set()

    def events(self, native_type: str) -> list[BaseModel]:
        """Return the `unknown` notice and the log warning for `native_type`; nothing once it was reported."""
        if native_type in self._seen:
            return []
        self._seen.add(native_type)
        return [
            NoticeEvent(
                notice_type="unknown",
                severity="info",
                text=f"Not understood yet: {native_type}",
                native_type=native_type,
            ),
            ProgressEvent(
                text=f"warning {UNKNOWN_WARNING}: {self._harness} sent {native_type}, which fact does not translate yet"
            ),
        ]
