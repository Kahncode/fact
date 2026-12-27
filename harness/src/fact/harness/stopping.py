"""
The runner's signal to stop (SIGTERM, on Windows Ctrl-Break): the harness stops its agent and writes its result.

fact sends it at the step's time limit, a short grace before it kills the harness's tree. What runs the agent registers
how to stop it (`on_stop`: `fact.harness.process.Child`, a live session's turn); the adapter then reads the agent's
output to its end as ever, and its result, `interrupted` unless the agent answered (`stopped_result`), carries the
session id, its files and its usage, so the session can be resumed.
"""

import asyncio
import contextlib
import signal
import sys
from collections.abc import Callable, Generator

from fact.core.harness_protocol import HarnessResult

STOPPED = "fact asked the session to stop"


class _Stop:
    """The process's one stop: a harness process runs one session."""

    def __init__(self) -> None:
        self.requested = False
        self.callbacks: list[Callable[[], None]] = []


_stop = _Stop()


def request_stop() -> None:
    """Stop what runs the agent now; what starts later is stopped as it registers. Asked again, it changes nothing."""
    if _stop.requested:
        return
    _stop.requested = True
    for callback in list(_stop.callbacks):
        callback()


def on_stop(callback: Callable[[], None]) -> Callable[[], None]:
    """Call `callback` once a stop is asked (at once if it was); return what unregisters it."""
    _stop.callbacks.append(callback)
    if _stop.requested:
        callback()

    def forget() -> None:
        with contextlib.suppress(ValueError):
            _stop.callbacks.remove(callback)

    return forget


@contextlib.contextmanager
def listening() -> Generator[None]:
    """Take the runner's signal while the session runs, in the running event loop; read its result inside."""
    loop = asyncio.get_running_loop()
    if sys.platform == "win32":
        before = signal.signal(signal.SIGBREAK, lambda *_: loop.call_soon_threadsafe(request_stop))
    else:
        loop.add_signal_handler(signal.SIGTERM, request_stop)
    try:
        yield
    finally:
        if sys.platform == "win32":
            signal.signal(signal.SIGBREAK, before)
        else:
            loop.remove_signal_handler(signal.SIGTERM)
        _stop.requested = False


def stopped_result(result: HarnessResult) -> HarnessResult:
    """Return the session's result, `interrupted` when a stop cut it short: an answer, or another cause, stands."""
    if not _stop.requested or result.turn_limit_reached or result.end not in {"error", "no_answer"}:
        return result
    detail = f"{STOPPED}; {result.detail}" if result.detail else STOPPED
    return result.model_copy(update={"end": "interrupted", "final_message": STOPPED, "detail": detail})
