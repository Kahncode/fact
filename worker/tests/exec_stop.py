"""Reach a command's time limit when the command itself is ready for it, whatever the machine's load."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable

import pytest
from fact.worker.runners import ExecExit, ExecLine, process
from fact.worker.runners.base import ExecOutput


async def collect_stopping_after(
    monkeypatch: pytest.MonkeyPatch, line: str, stream: AsyncIterator[ExecOutput]
) -> tuple[list[str], ExecExit]:
    """Collect the output of a command run with a grace; its limit is reached once it wrote `line`, never before."""
    ready = asyncio.Event()

    async def stop_at(_timeout: float, stop: Callable[[], Awaitable[None]]) -> None:
        await ready.wait()
        await stop()

    monkeypatch.setattr(process, "_stop_at", stop_at)
    lines: list[str] = []
    end: ExecExit | None = None
    async for item in stream:
        if isinstance(item, ExecLine):
            lines.append(item.text)
            if item.text == line:
                ready.set()
        else:
            end = item
    assert end is not None
    return lines, end
