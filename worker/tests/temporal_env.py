"""
One time-skipping Temporal test server per test module: starting one costs about half a second.

A test that pytest-timeout fails never unwinds its `async with`: its task stays suspended on the session's event loop,
its workers still registered on the process's Temporal runtime, and the next test cannot register its own on the same
task queue ("overlapping worker task types"). So a test's task marks itself while it holds workers (`holding_workers`),
and `conftest.py` cancels any task still holding them once the test ended (`unwind_abandoned`): the timed-out test
fails alone.
"""

import asyncio
import contextlib
from collections.abc import AsyncIterator

import temporal_server
from standard_env import IDENTITY
from temporalio.client import WorkflowHandle
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.service import RPCError
from temporalio.testing import WorkflowEnvironment

_env: WorkflowEnvironment | None = None
_holders: set[asyncio.Task[object]] = set()  # the tasks inside `holding_workers`
UNWIND_S = 10.0  # how long an abandoned test's task has to shut its workers down once canceled


async def time_skipping_env() -> WorkflowEnvironment:
    """Start the shared server on first use; `conftest.py` shuts it down at the end of the module."""
    global _env  # noqa: PLW0603 - a per-process singleton, like the server it holds
    if _env is None:
        _env = await temporal_server.start_time_skipping(data_converter=pydantic_data_converter, identity=IDENTITY)
    return _env


async def shutdown() -> None:
    global _env  # noqa: PLW0603
    if _env is not None:
        await _env.shutdown()
        _env = None


async def terminate_if_running(handle: WorkflowHandle) -> None:
    """End a workflow a test left running, so its timers cannot move the shared clock for the next test."""
    with contextlib.suppress(RPCError):  # already closed
        await handle.terminate(reason="test ended")


@contextlib.asynccontextmanager
async def holding_workers() -> AsyncIterator[None]:
    """Mark the current task as holding workers on the shared server for the block (`unwind_abandoned`)."""
    task = asyncio.current_task()
    if task is None:  # not in a task: nothing could cancel it
        yield
        return
    _holders.add(task)
    try:
        yield
    finally:
        _holders.discard(task)


async def unwind_abandoned() -> bool:
    """
    Cancel the tasks still holding workers after their test ended, and wait for them to unwind; return whether any did.

    Canceled, such a task leaves its `async with` blocks as an exception would: it terminates its run and shuts down
    its workers. The caller then drops the server too, whose clock the abandoned run may hold.
    """
    abandoned = [t for t in _holders if not t.done()]
    for task in abandoned:
        task.cancel()
    if abandoned:
        done, _ = await asyncio.wait(abandoned, timeout=UNWIND_S)
        for task in done:  # retrieved, so asyncio does not log it: the test already failed on its timeout
            if not task.cancelled():
                task.exception()
    return bool(abandoned)
