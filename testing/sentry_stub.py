"""
A Sentry transport that keeps what it is given instead of sending it, for every test of fact's error reports.

`reporting(**options)` starts Sentry through `fact.core.error_reports.init_error_reports` with a stub DSN and this
transport, and stops it after the block: what the process would have sent is in `events` and `spans`.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import sentry_sdk
from fact.core.error_reports import close_error_reports, init_error_reports
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import Transport

DSN = "https://public@sentry.invalid/1"


class StubTransport(Transport):
    def __init__(self) -> None:
        super().__init__()
        self.envelopes: list[Envelope] = []

    def capture_envelope(self, envelope: Envelope) -> None:
        self.envelopes.append(envelope)

    @property
    def events(self) -> list[dict[str, Any]]:
        return [event for e in self.envelopes if (event := e.get_event()) is not None]

    @property
    def spans(self) -> list[dict[str, Any]]:
        """The spans of the traces kept, sent in batches; one with `is_segment` starts its trace."""
        batches = [item.payload.json for e in self.envelopes for item in e if item.type == "span"]
        return [span for batch in batches for span in batch["items"]]


@contextmanager
def reporting(**options: Any) -> Iterator[StubTransport]:  # noqa: ANN401 - `init_error_reports`' options
    """Report to a stub within the block; `options` override `init_error_reports`' (`held`, `keep`, ...)."""
    stub = StubTransport()
    kwargs: dict[str, Any] = {"environment": "test", "held": dict} | options
    init_error_reports(DSN, transport=stub, **kwargs)
    try:
        yield stub
    finally:
        _end_span_sender()
        sentry_sdk.flush()
        close_error_reports()


def _end_span_sender() -> None:
    """
    End the SDK's thread that sends spans, and wait for it.

    It takes a trace out of the buffer before it hands it to the transport: in between, a flush finds nothing to send
    and closing the client drops the trace.
    """
    batcher = sentry_sdk.get_client().span_batcher
    sender = batcher._flusher if batcher is not None else None  # noqa: SLF001 - the SDK has no call that waits for it
    if batcher is None or sender is None:
        return
    batcher.kill()
    sender.join(timeout=5)
    assert not sender.is_alive()
